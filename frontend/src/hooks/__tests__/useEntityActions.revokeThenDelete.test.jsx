/** « Revoke, then delete »: the deletion goes with the one revocation it was asked with, never with a later one. */
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('react-i18next', async () => {
  const { enI18n } = await import('../../test/enT')
  return { useTranslation: () => enI18n, Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init: () => {} } }
})
const says = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn(), showPrompt: vi.fn() }))
vi.mock('../../contexts', () => ({ useNotification: () => says, useMobile: () => ({ isMobile: false, isTablet: false }) }))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ permissions: ['*'] }) }))
vi.mock('../../components/CertificateLintModal', () => ({ CertificateLintModal: () => null }))

import { ActionsHarness } from '../../test/ActionsHarness'
import { casService, certificatesService } from '../../services'

const CERT = {
  id: 21, common_name: 'app.example.com', subject: 'CN=app.example.com', serial_number: '42', caref: null, status: 'valid', revoked: false,
  valid_to: '2030-01-01T00:00:00Z', key_algorithm: 'EC-P256', key_type: 'EC-P256', signature_algorithm: 'ecdsa-with-SHA256',
}
const ALLOW = { canWrite: () => true, canDelete: () => true, hasPermission: () => true }
const dialog = () => screen.findByTestId('revoke-dialog')
const confirm = async () => { await dialog(); fireEvent.click(document.querySelector('[data-confirm-revoke]')) }
const askBoth = async () => { fireEvent.click(screen.getByText('Delete')); return dialog() }

beforeEach(() => {
  vi.clearAllMocks()
  says.showConfirm.mockResolvedValue(true)
  casService.getAll = vi.fn().mockResolvedValue({ data: [] })
  certificatesService.revoke = vi.fn().mockResolvedValue({ data: {} })
  certificatesService.delete = vi.fn().mockResolvedValue({})
  certificatesService.getById = vi.fn().mockResolvedValue({ data: CERT })
  render(<ActionsHarness entity={CERT} permissions={ALLOW} afterMutation="refresh" />)
})

describe('what a revocation says beside its certificate', () => {
  it('names the previous versions revoked with it, and keeps on screen what stays valid', async () => {
    certificatesService.revoke.mockResolvedValue({ data: { previous_revoked: [{ id: 22, serial_number: '26' }],
      previous_not_revoked: [{ id: 23, serial_number: '27', retried: false }] } })
    fireEvent.click(screen.getByText('Revoke'))
    await confirm()
    await waitFor(() => expect(says.showSuccess).toHaveBeenCalledWith(expect.stringMatching(/Previous versions revoked with it: 1A$/)))
    expect(says.showWarning).toHaveBeenCalledWith('Previous versions still valid, not revoked: 1B. Revoke them by hand.', 0)
  })

  it('says it all in one message when clients cannot learn of the revocation yet', async () => {
    certificatesService.revoke.mockResolvedValue({ data: { revocation_publication: { status: 'pending', cause: 'ca_offline' },
      previous_revoked: [{ id: 22, serial_number: '26' }], previous_not_revoked: [{ id: 23, serial_number: '27', retried: false }] } })
    fireEvent.click(screen.getByText('Revoke'))
    await confirm()
    await waitFor(() => expect(says.showWarning).toHaveBeenCalled())
    expect(says.showWarning).toHaveBeenCalledTimes(1)
    const [text, duration] = says.showWarning.mock.calls[0]
    expect(duration).toBe(0)
    const lines = text.split('\n')
    expect(lines[0]).toBe('Previous versions still valid, not revoked: 1B. Revoke them by hand.')
    expect(lines[1]).toMatch(/offline/)
    expect(lines[2]).toBe('Previous versions revoked with it: 1A')
    expect(says.showSuccess).not.toHaveBeenCalled()
  })
})

describe('revoke, then delete', () => {
  it('deletes once the revocation is through', async () => {
    await askBoth()
    await confirm()
    await waitFor(() => expect(certificatesService.delete).toHaveBeenCalledWith(21))
  })

  it('offers no hold with a deletion: nothing would be left to lift it from', async () => {
    const reasons = () => [...screen.getByTestId('revoke-reason').options].map((o) => o.value)
    await askBoth()
    expect(reasons()).not.toContain('certificateHold')
    fireEvent.click(document.querySelector('[data-action="close-modal"]'))
    fireEvent.click(screen.getByText('Revoke'))
    await dialog()
    expect(reasons()).toContain('certificateHold')
  })

  it('forgets the deletion when the revocation is refused: the next revocation only revokes', async () => {
    certificatesService.revoke.mockRejectedValueOnce(Object.assign(new Error('refused'), { status: 409 }))
    await askBoth()
    await confirm()
    await waitFor(() => expect(says.showError).toHaveBeenCalled())
    expect(certificatesService.delete).not.toHaveBeenCalled()
    fireEvent.click(screen.getByText('Revoke'))
    await confirm()
    await waitFor(() => expect(says.showSuccess).toHaveBeenCalledWith(expect.stringMatching(/revoked/i)))
    await waitFor(() => expect(certificatesService.getById).toHaveBeenCalled())
    expect(certificatesService.delete).not.toHaveBeenCalled()
  })

  it('forgets it too when the dialog is closed', async () => {
    await askBoth()
    fireEvent.click(document.querySelector('[data-action="close-modal"]'))
    fireEvent.click(screen.getByText('Revoke'))
    await confirm()
    await waitFor(() => expect(certificatesService.getById).toHaveBeenCalled())
    expect(certificatesService.delete).not.toHaveBeenCalled()
  })
})
