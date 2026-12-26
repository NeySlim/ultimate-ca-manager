/**
 * The ACME proxy view: its settings saved in one request of their own, the DNS UPDATE port with them, the actions on
 * the account behind it, the command given to the clients, and the assistant while nothing serves it.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showConfirm: vi.fn() }))
const perms = vi.hoisted(() => ({ write: true }))
vi.mock('../../../contexts', () => ({ useNotification: () => notify, useMobile: () => ({ isMobile: false }) }))
vi.mock('../../../hooks', () => ({ useClipboard: () => ({ copy: vi.fn() }), usePermission: () => ({ canWrite: () => perms.write }) }))
const acme = vi.hoisted(() => ({ updateClientSettings: vi.fn(), registerProxy: vi.fn(), unregisterProxy: vi.fn(), testProxyConnection: vi.fn() }))
vi.mock('../../../services', () => ({ acmeService: acme, policiesService: { getEffective: vi.fn().mockResolvedValue({ data: {} }) } }))

import ProxyView from '../client/ProxyView'

const ACCOUNTS = [{ id: 3, label: 'Actalis', email: 'ops@example.com', directory_url: 'https://ca.example/dir', is_registered: false }]
const SET = { proxy_acme_account_id: 3, dns_update_port: 0, acme_proxy_public_base_url: 'https://ucm.example.com/acme/proxy' }
const reload = vi.fn()
const show = ({ settings = SET, accounts = ACCOUNTS, onSetup = vi.fn() } = {}) => render(
  <div className="atl"><ProxyView data={{ settings, accounts, reload }} onSetup={onSetup} /></div>, { wrapper: MemoryRouter })
const save = () => fireEvent.click(document.getElementById('settings-save'))
const button = (name) => screen.queryByRole('button', { name })

beforeEach(() => {
  vi.clearAllMocks()
  perms.write = true
  notify.showConfirm.mockResolvedValue(true)
  for (const call of Object.values(acme)) call.mockResolvedValue({ data: {} })
})

describe('the DNS UPDATE port', () => {
  const port = () => screen.getByRole('spinbutton', { name: 'acme.dnsUpdate.portLabel' })

  it('is saved with the proxy settings, in the one request of the save bar, and says a restart is due', async () => {
    acme.updateClientSettings.mockResolvedValue({ data: { restart_required: true } })
    show()
    fireEvent.change(port(), { target: { value: '8053' } })
    expect(screen.getAllByRole('button', { name: 'common.save' })).toHaveLength(1)
    fireEvent.click(screen.getByRole('checkbox', { name: 'acme.proxyPruneReplacedCertificates' }))
    save()
    await waitFor(() => expect(acme.updateClientSettings).toHaveBeenCalledWith({ proxy_prune_replaced_certificates: true, dns_update_port: 8053 }))
    expect(acme.updateClientSettings).toHaveBeenCalledTimes(1)
    expect(reload).toHaveBeenCalled()
    expect(await screen.findByText('acme.dnsUpdate.portRestartRequired')).toBeInTheDocument()
  })

  it.each(['53', '70000'])('refuses port %s before any request', (value) => {
    show()
    fireEvent.change(port(), { target: { value } })
    save()
    expect(port()).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText('acme.dnsUpdate.portInvalid')).toBeInTheDocument()
    expect(acme.updateClientSettings).not.toHaveBeenCalled()
  })

  it('sends no port set by the environment', async () => {
    show({ settings: { ...SET, dns_update_port: 8053, dns_update_port_env: 5353 } })
    fireEvent.click(screen.getByRole('checkbox', { name: 'acme.proxyPruneReplacedCertificates' }))
    save()
    await waitFor(() => expect(acme.updateClientSettings).toHaveBeenCalledWith({ proxy_prune_replaced_certificates: true }))
  })
})

describe('the account behind the proxy', () => {
  it('is registered with the typed address', async () => {
    show()
    fireEvent.change(screen.getByLabelText('common.emailAddress'), { target: { value: 'me@example.com' } })
    fireEvent.click(button('acme.registerAccount'))
    await waitFor(() => expect(acme.registerProxy).toHaveBeenCalledWith('me@example.com', 3))
  })

  it('is reset or unregistered once registered, after a question; nothing without write', async () => {
    const accounts = [{ ...ACCOUNTS[0], is_registered: true }]
    const { unmount } = show({ accounts })
    notify.showConfirm.mockResolvedValueOnce(false)
    fireEvent.click(button('acme.unregisterProxy'))
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalledWith('acme.confirmUnregisterProxy'))
    expect(acme.unregisterProxy).not.toHaveBeenCalled()
    fireEvent.click(button('acme.resetAccount'))
    await waitFor(() => expect(acme.updateClientSettings).toHaveBeenCalledWith({ reset_proxy_account: true }))
    unmount()
    perms.write = false
    show({ accounts })
    expect(button('acme.resetAccount')).toBeNull()
    expect(screen.getByRole('combobox', { name: 'acme.proxyUpstreamCAAccount' })).toBeDisabled()
  })

  it('is tested with write:acme only, as the API asks', async () => {
    acme.testProxyConnection.mockResolvedValue({ data: { connected: true, ca_name: 'Actalis' } })
    const { unmount } = show()
    fireEvent.click(document.getElementById('acme-proxy-test'))
    expect(await screen.findByText('Actalis')).toBeInTheDocument()
    unmount()
    perms.write = false
    show()
    expect(document.getElementById('acme-proxy-test')).toBeDisabled()
  })
})

describe('the assistant', () => {
  it('comes first while no account serves the proxy, on the default path or its own', () => {
    const onSetup = vi.fn()
    show({ settings: {}, onSetup })
    expect(button('acme.proxyWizard.open')).toHaveClass('primary')
    fireEvent.click(button('acme.proxyWizard.open'))
    expect(onSetup).toHaveBeenCalled()
  })

  it.each([
    ['the default path has one', {}], ['an account has its own path', { settings: {}, accounts: [{ id: 4, label: 'Z', proxy_enabled: true, proxy_slug: 'z' }] }],
  ])('is left out once %s', (_name, props) => {
    show(props)
    expect(button('acme.proxyWizard.open')).toBeNull()
  })

  it('is left out without write', () => {
    perms.write = false
    show({ settings: {} })
    expect(button('acme.proxyWizard.open')).toBeNull()
  })
})

it('shows the certbot command of the proxy', () => {
  show()
  expect(document.querySelector('.acme-proxy pre.code-preview').textContent).toBe(`certbot certonly \\
  --server https://ucm.example.com/acme/proxy/directory \\
  --authenticator manual \\
  --preferred-challenges dns-01 \\
  --manual-auth-hook /bin/true \\
  --manual-cleanup-hook /bin/true \\
  --non-interactive --agree-tos -m you@example.com \\
  -d subdomain.example.com`)
})
