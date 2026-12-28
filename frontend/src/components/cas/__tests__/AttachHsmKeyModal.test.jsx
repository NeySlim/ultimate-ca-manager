import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render as rtlRender, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const mocks = vi.hoisted(() => ({
  getProviders: vi.fn(), testProvider: vi.fn(), listMatchingHsmKeys: vi.fn(), attachHsmKey: vi.fn(),
  showSuccess: vi.fn(), showError: vi.fn(), perms: { hsmWrite: true },
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, o) => (o && o.error !== undefined ? `${key}:${o.error}` : key) }),
  Trans: ({ i18nKey, components }) => <span data-i18n={i18nKey}>{i18nKey}{components?.link}</span>,
}))
vi.mock('../../../hooks', () => ({
  usePermission: () => ({ hasPermission: (p) => p !== 'write:hsm' || mocks.perms.hsmWrite }),
}))

vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showSuccess: mocks.showSuccess, showError: mocks.showError }),
}))
vi.mock('../../../services', () => ({
  hsmService: { getProviders: mocks.getProviders, testProvider: mocks.testProvider },
  casService: { listMatchingHsmKeys: mocks.listMatchingHsmKeys, attachHsmKey: mocks.attachHsmKey },
}))

import { AttachHsmKeyModal } from '../AttachHsmKeyModal'

const render = (ui) => rtlRender(<MemoryRouter>{ui}</MemoryRouter>)

const t = (key, vars) => (vars ? `${key} ${JSON.stringify(vars)}` : key)
const CA = { id: 12, descr: 'Imported Root' }
const KEYS = [
  { key_identifier: 'a1', label: 'root-key', algorithm: 'EC-P384', held_by: null, refusal: null },
  { key_identifier: 'b2', label: 'twin', algorithm: 'EC-P384', held_by: "X.509 CA 'Other'", refusal: null },
]

const openOn = async () => {
  mocks.getProviders.mockResolvedValue({ data: [{ id: 3, name: 'Token', provider_type: 'pkcs11', enabled: true }] })
  mocks.listMatchingHsmKeys.mockResolvedValue({ data: { keys: KEYS } })
  const onSuccess = vi.fn()
  const onClose = vi.fn()
  render(<AttachHsmKeyModal open ca={CA} onClose={onClose} onSuccess={onSuccess} t={t} />)
  const select = await screen.findByLabelText('cas.attachHsmKey.provider')
  fireEvent.change(select, { target: { value: '3' } })
  await screen.findByText('root-key')
  return { onSuccess, onClose }
}

describe('AttachHsmKeyModal', () => {
  beforeEach(() => { vi.clearAllMocks(); mocks.perms.hsmWrite = true })

  it('lists the matching keys of the chosen provider and attaches the confirmed one', async () => {
    const { onSuccess, onClose } = await openOn()
    expect(mocks.listMatchingHsmKeys).toHaveBeenCalledWith(12, '3')
    expect(screen.getByText('table.filterChip {"label":"cas.attachHsmKey.keyId","value":"a1 · EC-P384"}')).toBeInTheDocument()
    const radios = screen.getAllByRole('radio')
    expect(radios[1]).toBeDisabled()
    expect(screen.getByText(/cas.attachHsmKey.heldBy/)).toHaveTextContent("X.509 CA 'Other'")
    fireEvent.click(radios[0])
    fireEvent.click(screen.getByText('common.continue'))
    expect(screen.getByText(/cas.attachHsmKey.confirmText/)).toHaveTextContent('"id":"a1"')
    expect(mocks.attachHsmKey).not.toHaveBeenCalled()
    mocks.attachHsmKey.mockResolvedValue({ data: { id: 12, uses_hsm: true } })
    fireEvent.click(screen.getByText('cas.attachHsmKey.confirm'))
    await waitFor(() => expect(mocks.attachHsmKey).toHaveBeenCalledWith(12, 3, 'a1'))
    expect(onSuccess).toHaveBeenCalledWith({ id: 12, uses_hsm: true })
    expect(onClose).toHaveBeenCalled()
  })

  it('says what the server answered, even when the CA still cannot sign', async () => {
    await openOn()
    fireEvent.click(screen.getAllByRole('radio')[0])
    fireEvent.click(screen.getByText('common.continue'))
    const message = 'HSM key attached; the CA still cannot sign: CA is revoked'
    mocks.attachHsmKey.mockResolvedValue({ data: { id: 12 }, message })
    fireEvent.click(screen.getByText('cas.attachHsmKey.confirm'))
    await waitFor(() => expect(mocks.showSuccess).toHaveBeenCalledWith(message))
  })

  it('falls back to a neutral text when the server gives no message', async () => {
    await openOn()
    fireEvent.click(screen.getAllByRole('radio')[0])
    fireEvent.click(screen.getByText('common.continue'))
    mocks.attachHsmKey.mockResolvedValue({ data: { id: 12 } })
    fireEvent.click(screen.getByText('cas.attachHsmKey.confirm'))
    await waitFor(() => expect(mocks.showSuccess).toHaveBeenCalledWith('cas.attachHsmKey.attached'))
  })

  it('shows the refusal of the server and stays open', async () => {
    await openOn()
    fireEvent.click(screen.getAllByRole('radio')[0])
    fireEvent.click(screen.getByText('common.continue'))
    mocks.attachHsmKey.mockRejectedValue(new Error('HSM key does not match the CA certificate'))
    fireEvent.click(screen.getByText('cas.attachHsmKey.confirm'))
    await waitFor(() => expect(mocks.showError).toHaveBeenCalledWith('HSM key does not match the CA certificate'))
    expect(screen.getByTestId('attach-hsm-key-dialog')).toBeInTheDocument()
  })

  it('offers every provider with its state; one not connected is tested on the spot before its keys are read', async () => {
    const untested = { id: 4, name: 'Off', provider_type: 'openbao', status: 'unknown', enabled: false, error_message: null }
    mocks.getProviders.mockResolvedValue({ data: [{ id: 3, name: 'Token', provider_type: 'pkcs11', status: 'connected', enabled: true }, untested] })
    mocks.listMatchingHsmKeys.mockResolvedValue({ data: { keys: KEYS } })
    render(<AttachHsmKeyModal open ca={CA} onClose={vi.fn()} t={t} />)
    const select = await screen.findByLabelText('cas.attachHsmKey.provider')
    expect([...select.options].filter((o) => o.value).map((o) => [o.value, o.textContent])).toEqual([
      ['3', 'Token (pkcs11)'],
      ['4', 'cas.create.hsmProviderNotTestedOption {"name":"Off","type":"openbao"}'],
    ])
    fireEvent.change(select, { target: { value: '4' } })
    expect(await screen.findByTestId('hsm-provider-state')).toHaveTextContent('cas.create.hsmProviderUntested')
    expect(mocks.listMatchingHsmKeys).not.toHaveBeenCalled()
    expect(screen.getByText('common.continue')).toBeDisabled()
    // The test connects it: the list read again, then its keys
    mocks.testProvider.mockResolvedValue({ data: { success: true } })
    mocks.getProviders.mockResolvedValue({ data: [{ ...untested, status: 'connected', enabled: true }] })
    const button = screen.getByText('common.testConnection').closest('button')
    button.focus()
    fireEvent.click(button)
    await waitFor(() => expect(mocks.testProvider).toHaveBeenCalledWith(4))
    await screen.findByText('root-key')
    expect(mocks.listMatchingHsmKeys).toHaveBeenCalledWith(12, '4')
    expect(screen.queryByTestId('hsm-provider-state')).toBeNull()
    expect(document.activeElement).toBe(screen.getByLabelText('cas.attachHsmKey.provider'))
  })

  it('a failed provider says its last error, and asks an administrator without write:hsm', async () => {
    mocks.perms.hsmWrite = false
    mocks.getProviders.mockResolvedValue({ data: [
      { id: 5, name: 'broken', provider_type: 'openbao', status: 'error', enabled: false, error_message: 'PIN incorrect' },
    ] })
    render(<AttachHsmKeyModal open ca={CA} onClose={vi.fn()} t={t} />)
    fireEvent.change(await screen.findByLabelText('cas.attachHsmKey.provider'), { target: { value: '5' } })
    const state = await screen.findByTestId('hsm-provider-state')
    expect(state).toHaveTextContent('cas.create.hsmProviderLastTestFailed:PIN incorrect')
    expect(state).toHaveTextContent('cas.create.hsmAskAdmin')
    expect(screen.queryByText('common.testConnection')).toBeNull()
    expect(mocks.listMatchingHsmKeys).not.toHaveBeenCalled()
  })

  it('says where to add a provider when there is none', async () => {
    mocks.getProviders.mockResolvedValue({ data: [] })
    render(<AttachHsmKeyModal open ca={CA} onClose={vi.fn()} t={t} />)
    expect(await screen.findByText('cas.create.hsmNoProviderConfigured')).toBeInTheDocument()
  })

  it('says when the provider cannot be read', async () => {
    mocks.getProviders.mockResolvedValue({ data: [{ id: 3, name: 'Token', provider_type: 'pkcs11', enabled: true }] })
    mocks.listMatchingHsmKeys.mockRejectedValue(new Error('The HSM provider could not be reached'))
    render(<AttachHsmKeyModal open ca={CA} onClose={vi.fn()} t={t} />)
    fireEvent.change(await screen.findByLabelText('cas.attachHsmKey.provider'), { target: { value: '3' } })
    expect(await screen.findByRole('alert')).toHaveTextContent('The HSM provider could not be reached')
    expect(screen.getByText('common.continue')).toBeDisabled()
  })
})
