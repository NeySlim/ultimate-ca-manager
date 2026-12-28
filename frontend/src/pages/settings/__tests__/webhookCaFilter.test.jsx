/** The CA a webhook is limited to: picked by name in the form, sent as its refid, named in the list. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const { casService, settingsService } = vi.hoisted(() => ({
  casService: { getAll: vi.fn() }, settingsService: { getWebhooks: vi.fn(), updateWebhook: vi.fn(), createWebhook: vi.fn() } }))
vi.mock('../../../services', () => ({ casService, settingsService }))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }) }))
vi.mock('../WebhookDeliveriesModal', () => ({ default: () => null }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, vars) => (vars?.refid ? `${key} ${vars.refid}` : key), i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}))

import WebhooksPanel from '../panels/WebhooksPanel'

const HOOK = { id: 7, name: 'Chat', url: 'https://example.com/h', events: ['*'], enabled: true, auth_type: 'none', ca_filter: 'ref-north' }
const CAS = [{ id: 1, refid: 'ref-north', descr: 'North CA' }, { id: 2, refid: 'ref-south', descr: 'South CA' }]
const picker = () => screen.getByLabelText('webhooks.caFilter')

const open = async (hook = HOOK) => {
  settingsService.getWebhooks.mockResolvedValue({ data: [hook] })
  settingsService.updateWebhook.mockResolvedValue({})
  render(<MemoryRouter><WebhooksPanel hasPermission={() => true} /></MemoryRouter>)
  fireEvent.click((await screen.findAllByRole('button', { name: /Chat/ }))[0])
  await screen.findByLabelText('webhooks.caFilter')
}

beforeEach(() => { vi.clearAllMocks(); casService.getAll.mockResolvedValue({ data: CAS }) })

describe('the CA filter of a webhook', () => {
  it('is picked by name and sent as a refid', async () => {
    await open()
    await waitFor(() => expect(within(picker()).getAllByRole('option').map((o) => o.textContent))
      .toEqual(['webhooks.caFilterAll', 'North CA', 'South CA']))
    expect(picker()).toHaveValue('ref-north')
    fireEvent.change(picker(), { target: { value: 'ref-south' } })
    fireEvent.submit(picker().closest('form'))
    await waitFor(() => expect(settingsService.updateWebhook).toHaveBeenCalledWith(7, expect.objectContaining({ ca_filter: 'ref-south' })))
  })

  it('names the CA in the list, and says when it is gone', async () => {
    settingsService.getWebhooks.mockResolvedValue({ data: [HOOK, { ...HOOK, id: 8, name: 'Old', ca_filter: 'ref-gone' }, { ...HOOK, id: 9, name: 'All', ca_filter: null }] })
    render(<MemoryRouter><WebhooksPanel hasPermission={() => true} /></MemoryRouter>)
    expect(await screen.findByText('North CA')).toBeInTheDocument()
    expect(screen.getByText('webhooks.caFilterUnknown ref-gone')).toBeInTheDocument()
    expect(screen.getByText('webhooks.caFilterAll')).toBeInTheDocument()
  })

  it('keeps the filter, by its refid, when the CAs cannot be read', async () => {
    casService.getAll.mockRejectedValue(new Error('403'))
    await open()
    expect(within(picker()).getAllByRole('option').map((o) => o.textContent)).toEqual(['webhooks.caFilterAll', 'ref-north'])
    expect(picker()).toHaveValue('ref-north')
  })
})
