/**
 * What an EST client certificate may request: shown closed by default, saved
 * as chosen, with a warning when any name is allowed.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'

const mocks = vi.hoisted(() => ({ getConfig: vi.fn(), updateConfig: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts?.count !== undefined ? `${key}:${opts.count}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn() }),
}))
vi.mock('../../hooks', () => ({
  usePermission: () => ({ hasPermission: () => true, canWrite: () => true }),
  useClipboard: () => ({ copy: vi.fn() }),
}))
vi.mock('../../services', () => ({
  estService: { getConfig: mocks.getConfig, updateConfig: mocks.updateConfig, getStats: vi.fn().mockResolvedValue({ data: {} }) },
  casService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
}))
vi.mock('../settings/MappingEditor', () => ({ default: () => null }))
// A native select exposes the options and the helper text that the real one hides in a portal.
vi.mock('../../components', async (orig) => ({
  ...(await orig()),
  ResponsiveLayout: ({ children }) => <div>{children}</div>,
  Select: ({ label, options = [], value, onChange, helperText }) => (
    <div data-testid={`field-${label}`}>
      <select aria-label={label} value={value ?? ''} onChange={(e) => onChange(e.target.value)}>
        <option value="">-</option>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      {helperText && <p>{helperText}</p>}
    </div>
  ),
}))

import ESTPage from '../ESTPage'

async function field(config) {
  mocks.getConfig.mockResolvedValue({ data: { enabled: true, ...config } })
  render(<ESTPage />)
  return within(await screen.findByTestId('field-est.certificateNames')).getByRole('combobox')
}

describe('ESTPage names of a client certificate', () => {
  beforeEach(() => { mocks.updateConfig.mockReset().mockResolvedValue({}) })

  it('shows the stored setting, closed when the server gives none', async () => {
    const select = await field({})
    expect(select).toHaveValue('own')
    expect(screen.queryByText('est.namesAnyWarning')).toBeNull()
  })

  it('warns when any name is allowed', async () => {
    const select = await field({ certificate_names: 'any' })
    expect(select).toHaveValue('any')
    expect(screen.getByRole('alert')).toHaveTextContent('est.namesAnyWarning')
  })

  it('saves the choice', async () => {
    fireEvent.change(await field({ certificate_names: 'own' }), { target: { value: 'any' } })
    fireEvent.click(screen.getByRole('button', { name: /common\.save/ }))
    await waitFor(() => expect(mocks.updateConfig).toHaveBeenCalledWith(expect.objectContaining({ certificate_names: 'any' })))
  })
})
