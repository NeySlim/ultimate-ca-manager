/** What the ACME page could not read is said, with Retry, never drawn as off or empty. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true, isAdmin: () => true, permissions: ['*'],
  }),
}))

import './pageRenderingSetup.jsx'
import { acmeService, casService, templatesService } from '../../services'
import ACMEPage from '../ACMEPage'
import { apiContract } from '../../test/apiContract'

const ok = (data = {}) => vi.fn().mockResolvedValue({ data })
const failsOnce = (data) => vi.fn().mockRejectedValueOnce(Object.assign(new Error('unreachable'), { status: 503 })).mockResolvedValue({ data })
const CREDENTIAL = { id: 1, label: 'printers', kid: 'k1', status: 'active', allowed_domains: ['*'] }
beforeEach(() => {
  casService.getAll = ok([{ id: 1, refid: 'r', descr: 'Issuing', common_name: 'Issuing', has_private_key: true }])
  templatesService.getAll = ok([])
  Object.assign(acmeService, {
    getSettings: ok({ ...apiContract('settings_defaults').acme, issuing_ca_id: 1 }), getStats: ok({}), getAccounts: ok([]),
    getEabRequired: ok({ eab_required: true }), listEabCredentials: vi.fn().mockResolvedValue({ data: [CREDENTIAL], meta: { total: 1 } }),
  })
})
const open = async (tab) => { await act(async () => { render(<MemoryRouter initialEntries={[`/acme?tab=${tab}`]}><ACMEPage /></MemoryRouter>) }) }
const failure = (id) => waitFor(() => { const el = document.getElementById(`load-error-${id}`); expect(el).not.toBeNull(); return el })
const retry = async (el) => { await act(async () => { fireEvent.click(el.querySelector('button')) }) }
const required = () => screen.queryByRole('checkbox', { name: 'acme.eab.requiredTitle' })

describe('ACME: what was not read', () => {
  it('whether an EAB is required', async () => {
    acmeService.getEabRequired = failsOnce({ eab_required: true })
    await open('eab')
    const error = await failure('eab-required')
    expect(required()).toBeNull()
    await retry(error)
    await waitFor(() => expect(required()).toBeChecked())
  })

  it('the EAB credentials', async () => {
    acmeService.listEabCredentials = vi.fn().mockRejectedValueOnce(new Error('unreachable')).mockResolvedValue({ data: [CREDENTIAL], meta: { total: 1 } })
    await open('eab')
    const error = await failure('eab')
    expect(document.getElementById('empty-acme-eab')).toBeNull()
    await retry(error)
    expect(await screen.findByText('printers')).toBeInTheDocument()
  })

  it('the authorities the settings name', async () => {
    casService.getAll = failsOnce([{ id: 1, refid: 'r', descr: 'Issuing', common_name: 'Issuing', has_private_key: true }])
    await open('config')
    const error = await failure('acme-lists')
    expect(document.getElementById('set-issuing_ca_id')).toBeNull()
    await retry(error)
    await waitFor(() => expect(document.getElementById('set-issuing_ca_id')).toHaveValue('1'))
  })

  it('the templates of the profiles, the other settings staying editable', async () => {
    templatesService.getAll = failsOnce([{ id: 7, name: 'Web', is_active: true }])
    acmeService.getSettings = ok({ ...apiContract('settings_defaults').acme, issuing_ca_id: 1, profiles: { tls: { template_id: 7, validity_days: 90 } } })
    await open('config')
    const error = await failure('acme-templates')
    expect(document.getElementById('acme-profile-template-0')).toBeNull()
    expect(document.getElementById('set-caa_enforce')).toBeEnabled()
    await retry(error)
    await waitFor(() => expect(document.getElementById('acme-profile-template-0')).toHaveValue('7'))
  })

  it('the templates an account may not read: its profiles are edited all the same, each keeping its template', async () => {
    templatesService.getAll = vi.fn().mockRejectedValue(Object.assign(new Error('Forbidden'), { status: 403 }))
    acmeService.getSettings = ok({ ...apiContract('settings_defaults').acme, issuing_ca_id: 1, profiles: { tls: { template_id: 7, validity_days: 90, digest: 'sha256', description: '' } } })
    acmeService.updateSettings = ok()
    await open('config')
    const name = await waitFor(() => { const el = document.getElementById('acme-profile-name-0'); expect(el).toBeEnabled(); return el })
    expect(document.getElementById('load-error-acme-templates')).toBeNull()
    expect(document.getElementById('acme-templates-denied')).toHaveTextContent('acme.templatesDenied')
    // The template it has is shown, not taken for none
    expect(document.getElementById('acme-profile-template-0')).toHaveValue('7')
    fireEvent.change(name, { target: { value: 'servers' } })
    await act(async () => { fireEvent.submit(document.getElementById('settings-form')) })
    expect(acmeService.updateSettings.mock.calls[0][0].profiles.servers).toMatchObject({ template_id: 7, validity_days: 90 })
  })
})
