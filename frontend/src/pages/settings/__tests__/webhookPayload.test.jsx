/**
 * The payload template of a webhook (#526): a folded group at the end of the form, open when a template
 * is stored; what is typed is sent as typed, an empty field as null, and a refusal shows under the field.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'

vi.mock('../../../services', () => ({
  casService: { getAll: vi.fn(async () => ({ data: [] })) },
  settingsService: { getWebhooks: vi.fn(), createWebhook: vi.fn(), updateWebhook: vi.fn() },
}))
const notify = { showSuccess: vi.fn(), showError: vi.fn() }
vi.mock('../../../contexts', () => ({ useNotification: () => notify }))
vi.mock('../WebhooksSection', () => ({
  default: ({ webhooks, handleWebhookEdit }) => webhooks.map((w) => <button key={w.id} onClick={() => handleWebhookEdit(w)}>{w.name}</button>),
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, vars) => (vars?.example ? `${key} ${vars.example}` : key), i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}))

import WebhookForm from '../WebhookForm'
import WebhooksPanel from '../panels/WebhooksPanel'
import { settingsService } from '../../../services'

const HOOK = { id: 7, name: 'Chat', url: 'https://example.com/h', events: ['certificate.issued'], enabled: true, auth_type: 'none' }
const TEMPLATE = '{"title": "{{event}}",\n "é": {{data|json}} }'
const field = () => document.getElementById('webhook-payload')
const toggle = () => screen.getByRole('button', { name: 'webhooks.payload.title' })
const sent = (onSave) => onSave.mock.calls[0][0].payload_template

beforeEach(() => vi.clearAllMocks())

describe('the custom payload of a webhook', () => {
  it('is folded without a template, and an empty field is sent as null', async () => {
    const onSave = vi.fn()
    const { container } = render(<WebhookForm webhook={HOOK} onSave={onSave} onCancel={() => {}} />)
    expect(toggle()).toHaveAttribute('aria-expanded', 'false')
    expect(field()).not.toBeVisible()
    fireEvent.click(toggle())
    expect(field()).toBeVisible()
    fireEvent.change(field(), { target: { value: ' \n ' } })
    fireEvent.submit(container.querySelector('form'))
    await waitFor(() => expect(onSave).toHaveBeenCalled())
    expect(sent(onSave)).toBeNull()
  })

  it('is open on the stored template, sent back as it is', async () => {
    const onSave = vi.fn()
    const { container } = render(<WebhookForm webhook={{ ...HOOK, payload_template: TEMPLATE }} onSave={onSave} onCancel={() => {}} />)
    expect(toggle()).toHaveAttribute('aria-expanded', 'true')
    expect(field()).toHaveValue(TEMPLATE)
    expect(screen.queryByText('webhooks.payload.insertExample')).toBeNull()
    fireEvent.submit(container.querySelector('form'))
    await waitFor(() => expect(onSave).toHaveBeenCalled())
    expect(sent(onSave)).toBe(TEMPLATE)
  })

  it('names the variables and inserts an example into an empty field only', () => {
    render(<WebhookForm webhook={null} onSave={() => {}} onCancel={() => {}} />)
    fireEvent.click(toggle())
    const hint = document.getElementById('hint-webhook-payload')
    for (const name of ['{{event}}', '{{timestamp}}', '{{summary}}', '{{data}}', '{{data.certificate.common_name}}', '{{data|json}}']) {
      expect(hint).toHaveTextContent(name)
    }
    fireEvent.click(screen.getByText('webhooks.payload.insertExample'))
    expect(JSON.parse(field().value)).toEqual({ title: 'UCM: {{event}}', message: '{{summary}}', tags: ['UCM'] })
    expect(field()).toHaveFocus()
    expect(screen.queryByText('webhooks.payload.insertExample')).toBeNull()
  })

  const openPanel = async () => {
    settingsService.getWebhooks.mockResolvedValue({ data: [{ ...HOOK, payload_template: TEMPLATE }] })
    render(<WebhooksPanel hasPermission={() => true} />)
    fireEvent.click(await screen.findByText('Chat'))
    return screen.findByRole('dialog')
  }

  it('shows the refusal of the server under the field, its group opened again, until it is corrected', async () => {
    settingsService.updateWebhook.mockRejectedValue(Object.assign(new Error('Unknown template variable: nope'),
      { status: 400, data: { details: { field: 'payload_template' } } }))
    const dialog = await openPanel()
    fireEvent.click(toggle())
    // Twice, the group folded in between: the same refusal opens it again
    for (let n = 0; n < 2; n += 1) {
      if (n) fireEvent.click(toggle())
      expect(field()).not.toBeVisible()
      fireEvent.submit(dialog.querySelector('form'))
      await waitFor(() => expect(field()).toBeVisible())
      expect(within(dialog).getByText('Unknown template variable: nope')).toBeVisible()
      expect(settingsService.updateWebhook).toHaveBeenCalledTimes(n + 1)
      await waitFor(() => expect(dialog.querySelector('button[type="submit"]')).toBeEnabled())
    }
    expect(field()).toHaveAttribute('aria-invalid', 'true')
    expect(field().getAttribute('aria-describedby')).toContain('err-webhook-payload')
    expect(notify.showError).not.toHaveBeenCalled()
    fireEvent.change(field(), { target: { value: '{}' } })
    expect(within(dialog).queryByText('Unknown template variable: nope')).toBeNull()
  })

  it('keeps the refusal of the template when the authentication type changes', async () => {
    const onSave = vi.fn().mockResolvedValue({ payload_template: 'refused: nope' })
    const { container } = render(<WebhookForm webhook={{ ...HOOK, payload_template: TEMPLATE }} onSave={onSave} onCancel={() => {}} />)
    fireEvent.submit(container.querySelector('form'))
    await screen.findByText('refused: nope')
    const type = document.getElementById('webhook-auth-type')
    fireEvent.change(type, { target: { value: 'bearer' } })
    expect(screen.getByText('refused: nope')).toBeInTheDocument()
    fireEvent.submit(container.querySelector('form'))
    expect(await screen.findByText('webhooks.auth.errors.tokenRequired')).toBeInTheDocument()
    fireEvent.change(type, { target: { value: 'none' } })
    fireEvent.change(type, { target: { value: 'bearer' } })
    expect(screen.queryByText('webhooks.auth.errors.tokenRequired')).toBeNull()
  })

  it('leaves another refusal to the notification', async () => {
    settingsService.updateWebhook.mockRejectedValue(Object.assign(new Error('name taken'), { status: 409, data: {} }))
    const dialog = await openPanel()
    fireEvent.submit(dialog.querySelector('form'))
    await waitFor(() => expect(notify.showError).toHaveBeenCalledWith('name taken'))
    expect(field()).not.toHaveAttribute('aria-invalid')
  })
})
