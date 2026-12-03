import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key }),
}))

const { showError, databaseService } = vi.hoisted(() => ({
  showError: vi.fn(),
  databaseService: {
    getStatus: vi.fn(),
    testConnection: vi.fn(),
    switchBackend: vi.fn(),
    migrateData: vi.fn(),
  },
}))

vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showError, showSuccess: vi.fn(), showWarning: vi.fn() }),
}))

vi.mock('../../../components', () => ({
  Button: ({ children, ...props }) => <button {...props}>{children}</button>,
  Input: ({ label, value, onChange, type, placeholder }) => (
    <label>{label}<input aria-label={label || placeholder} placeholder={placeholder} type={type} value={value} onChange={onChange} /></label>
  ),
  Badge: ({ children }) => <span>{children}</span>,
  DetailSection: ({ title, children }) => <section><h2>{title}</h2>{children}</section>,
  DetailGrid: ({ children }) => <div>{children}</div>,
  DetailField: ({ label }) => <span>{label}</span>,
  FormModal: ({ open, title, children, onSubmit, submitLabel, disabled }) => open ? (
    <form role="dialog" aria-label={title} onSubmit={(e) => { e.preventDefault(); onSubmit() }}>
      {children}
      <button type="submit" disabled={disabled}>{submitLabel}</button>
    </form>
  ) : null,
}))

vi.mock('../../../services', () => ({ databaseService }))

import DatabaseBackendSection from '../DatabaseBackendSection'

const TARGET = 'postgresql://ucm@db.example:5432/ucm'

function refusal(reauth) {
  const error = new Error('refused')
  error.status = 403
  error.data = { details: { reauth } }
  return error
}

async function openDialog(button) {
  render(<DatabaseBackendSection />)
  fireEvent.change(await screen.findByPlaceholderText('postgresql://user:password@host:5432/dbname'),
    { target: { value: TARGET } })
  fireEvent.click(screen.getByText('settings.backend.test'))
  await waitFor(() => expect(screen.getByText(button)).not.toBeDisabled())
  fireEvent.click(screen.getByText(button))
  return screen.getByRole('dialog')
}

describe('DatabaseBackendSection asks the account holder again', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    databaseService.getStatus.mockResolvedValue({ data: { backend: 'sqlite', is_docker: false } })
    databaseService.testConnection.mockResolvedValue({ data: { success: true, message: 'ok' } })
  })

  it('sends the password typed in the switch dialog', async () => {
    databaseService.switchBackend.mockResolvedValue({ message: 'ok' })
    await openDialog('settings.backend.switchOnly')
    const confirm = screen.getByText('settings.backend.confirmSwitchButton')
    expect(confirm).toBeDisabled()
    fireEvent.change(screen.getByLabelText('settings.backend.confirmPassword'), { target: { value: 'pw' } })
    fireEvent.click(confirm)
    await waitFor(() => expect(databaseService.switchBackend).toHaveBeenCalledWith(TARGET, { password: 'pw' }))
  })

  it('sends the password typed in the migrate dialog', async () => {
    databaseService.migrateData.mockResolvedValue({ message: 'ok', data: { stats: {} } })
    await openDialog('settings.backend.migrateData')
    fireEvent.change(screen.getByLabelText('settings.backend.confirmPassword'), { target: { value: 'pw' } })
    fireEvent.click(screen.getByText('settings.backend.confirmMigrateButton'))
    await waitFor(() => expect(databaseService.migrateData).toHaveBeenCalledWith(TARGET, { password: 'pw' }))
  })

  it('asks the authenticator code when the server says the account has no password', async () => {
    databaseService.switchBackend.mockRejectedValueOnce(refusal('code')).mockResolvedValue({ message: 'ok' })
    await openDialog('settings.backend.switchOnly')
    fireEvent.change(screen.getByLabelText('settings.backend.confirmPassword'), { target: { value: 'pw' } })
    fireEvent.click(screen.getByText('settings.backend.confirmSwitchButton'))
    const code = await screen.findByLabelText('settings.backend.confirmCode')
    expect(showError).toHaveBeenCalled()
    fireEvent.change(code, { target: { value: ' 123456 ' } })
    fireEvent.click(screen.getByText('settings.backend.confirmSwitchButton'))
    await waitFor(() => expect(databaseService.switchBackend).toHaveBeenLastCalledWith(TARGET, { code: '123456' }))
  })

  it('says why an account with neither cannot confirm, and offers no confirmation', async () => {
    databaseService.migrateData.mockRejectedValue(refusal('none'))
    await openDialog('settings.backend.migrateData')
    fireEvent.change(screen.getByLabelText('settings.backend.confirmPassword'), { target: { value: 'pw' } })
    fireEvent.click(screen.getByText('settings.backend.confirmMigrateButton'))
    expect(await screen.findByText('settings.backend.confirmNoProof')).toBeInTheDocument()
    expect(screen.queryByLabelText('settings.backend.confirmPassword')).not.toBeInTheDocument()
    expect(screen.getByText('settings.backend.confirmMigrateButton')).toBeDisabled()
  })
})
