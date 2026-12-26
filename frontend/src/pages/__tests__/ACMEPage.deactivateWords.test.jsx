/**
 * Deactivating an ACME account asks the mockup's question ("Désactiver ce compte ACME ?")
 * and confirms with "Désactiver le compte", not a bare "Désactiver".
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { pickPanelAction } from '../../test/moreActions'
import { MemoryRouter } from 'react-router'
import { notificationSpies } from './pageRenderingSetup.jsx'
import { acmeService } from '../../services/acme.service'
// An operator who may deactivate an account at an upstream CA
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({ hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true, isAdmin: () => true }),
}))
import ACMEPage from '../ACMEPage'
import ACMEClientPage from '../ACMEClientPage'
import './protocolViews'

const ok = (data) => vi.fn().mockResolvedValue({ data })
const ACCOUNT = { id: 5, account_id: 'acct-5', contact: ['mailto:ops@example.com'], status: 'valid', created_at: '2026-01-01T00:00:00Z' }

beforeEach(() => {
  vi.clearAllMocks()
  window.localStorage.clear()
  notificationSpies.showConfirm = vi.fn().mockResolvedValue(false)
  Object.assign(acmeService, {
    getSettings: ok({}), getHistory: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }), getClientSettings: ok({}),
    getDnsProviders: ok([]), getDnsProviderTypes: ok([]), getDomains: ok([]), getLocalDomains: ok([]),
    getEabRequired: ok({ eab_required: false }), getCaAccounts: ok([]),
    getClientOrders: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }),
    getAccounts: ok([ACCOUNT]), getAccountById: ok(ACCOUNT), getOrders: ok([]), getChallenges: ok([]),
  })
})

describe('ACME account deactivation', () => {
  it('asks to deactivate this ACME account and confirms with Deactivate account', async () => {
    acmeService.deactivateAccount = vi.fn().mockResolvedValue({})
    render(<MemoryRouter initialEntries={['/acme']}><ACMEPage /></MemoryRouter>)
    fireEvent.click(await screen.findByRole('button', { name: 'acct/acct-5' }))
    await waitFor(() => expect(acmeService.getAccountById).toHaveBeenCalled())
    pickPanelAction(await screen.findByRole('complementary', { name: /atelier.detailOf/ }), 'acme.disableAccount')
    // The mockup's acmeDisableDialog, then no second question
    const dialog = await screen.findByRole('dialog', { name: 'acme.disableTitle' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'acme.disableConfirm' }))
    await waitFor(() => expect(acmeService.deactivateAccount).toHaveBeenCalledWith(5))
    expect(notificationSpies.showConfirm).not.toHaveBeenCalled()
  })

  it('asks the same question for an account at an upstream ACME CA', async () => {
    acmeService.getCaAccounts = ok([{ id: 9, label: 'Upstream', name: 'Upstream', directory_url: 'https://ca.example/directory', is_registered: true, is_default: true }])
    render(<MemoryRouter initialEntries={['/acme-client?tab=accounts']}><ACMEClientPage /></MemoryRouter>)
    fireEvent.click((await screen.findAllByRole('button', { name: /^acme\.openDetail|^Upstream$|atelier.openDetail/ }))[0])
    pickPanelAction(await screen.findByRole('complementary', { name: /atelier.detailOf/ }), 'common.deactivate')
    await waitFor(() => expect(notificationSpies.showConfirm).toHaveBeenCalled())
    expect(notificationSpies.showConfirm.mock.calls[0][1]).toMatchObject({
      title: 'acme.deactivateAccountTitle', confirmText: 'common.deactivateAccount', variant: 'danger',
    })
  })
})
