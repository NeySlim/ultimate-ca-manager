/**
 * An upstream CA account the ACME proxy uses is neither deleted nor deactivated (#524): the
 * server's 409 is shown word for word, and the account stays open in its detail.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { notificationSpies } from './pageRenderingSetup.jsx'
import { acmeService } from '../../services/acme.service'
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({ hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true, isAdmin: () => true }),
}))
import { panelActions, pickPanelAction } from '../../test/moreActions'
import ACMEClientPage from '../ACMEClientPage'
import './protocolViews'

const ok = (data) => vi.fn().mockResolvedValue({ data })
const UPSTREAM = { id: 9, label: 'Upstream', name: 'Upstream', directory_url: 'https://ca.example/directory', is_registered: true, is_default: true }
const REASON = 'the ACME proxy uses it. Choose another upstream CA account, or none, in Public certificates > ACME Proxy first.'

beforeEach(() => {
  vi.clearAllMocks()
  window.localStorage.clear()
  notificationSpies.showConfirm = vi.fn().mockResolvedValue(true)
  Object.assign(acmeService, {
    getSettings: ok({}), getHistory: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }), getClientSettings: ok({}),
    getDnsProviders: ok([]), getDnsProviderTypes: ok([]), getDomains: ok([]), getLocalDomains: ok([]),
    getEabRequired: ok({ eab_required: false }), getCaAccounts: ok([UPSTREAM]),
    getClientOrders: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }),
    getAccounts: ok([]), getOrders: ok([]), getChallenges: ok([]),
  })
})

describe('an upstream CA account the ACME proxy uses', () => {
  it.each([
    ['deleted', 'deleteCaAccount', /^common\.delete$/, 'Cannot delete the ACME account'],
    ['deactivated', 'deactivateCaAccount', /^common\.deactivate$/, 'Cannot deactivate the ACME account'],
  ])('is not %s: the reason of the refusal is shown', async (_what, call, button, refused) => {
    const error = Object.assign(new Error(`${refused}: ${REASON}`), { status: 409 })
    acmeService[call] = vi.fn().mockRejectedValue(error)
    render(<MemoryRouter initialEntries={['/acme-client?tab=accounts&item=9']}><ACMEClientPage /></MemoryRouter>)
    pickPanelAction(await screen.findByRole('complementary', { name: /atelier.detailOf/ }), button)
    await waitFor(() => expect(acmeService[call]).toHaveBeenCalledWith(9))
    await waitFor(() => expect(notificationSpies.showError).toHaveBeenCalledWith(`${refused}: ${REASON}`))
    expect(notificationSpies.showSuccess).not.toHaveBeenCalled()
    expect(panelActions(screen.getByRole('complementary', { name: /atelier.detailOf/ }))).toEqual(expect.arrayContaining(['deactivate', 'delete']))
  })

  it('shows as not registered the account the CA deactivated before the refusal', async () => {
    acmeService.deactivateCaAccount = vi.fn().mockImplementation(async () => {
      acmeService.getCaAccounts = ok([{ ...UPSTREAM, is_registered: false }])
      throw Object.assign(new Error('Account Upstream was deactivated at the CA'), { status: 409 })
    })
    render(<MemoryRouter initialEntries={['/acme-client?tab=accounts&item=9']}><ACMEClientPage /></MemoryRouter>)
    pickPanelAction(await screen.findByRole('complementary', { name: /atelier.detailOf/ }), /^common\.deactivate$/)
    await waitFor(() => expect(notificationSpies.showError).toHaveBeenCalled())
    await waitFor(() => expect(panelActions(screen.getByRole('complementary', { name: /atelier.detailOf/ }))).toEqual(expect.not.arrayContaining(['deactivate'])))
  })
})
