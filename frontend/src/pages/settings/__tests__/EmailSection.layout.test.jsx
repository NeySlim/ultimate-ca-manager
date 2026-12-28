/**
 * The e-mail section: the template group names the template once (its legend), its sentence and button under it;
 * the expiry alerts switched off grey their thresholds, recipients and options.
 */
import { describe, it, expect, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k) => k, i18n: { language: 'en' } }) }))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }) }))
vi.mock('../../../hooks/useClipboard', () => ({ useClipboard: () => ({ copy: vi.fn() }) }))
vi.mock('../EmailTemplateDialog', () => ({ default: () => null }))

import EmailSection from '../EmailSection'

const draw = (enabled, extra = {}) => render(
  <EmailSection settings={{ smtp_host: 'mail.example', smtp_auth_method: 'none' }} savedEmail={{}} updateSetting={vi.fn()} canWrite={() => true}
    isMobile={false} expiryAlerts={{ enabled, alert_days: [30], recipients: [], include_revoked: false, exclude_acme: false }}
    setExpiryAlerts={vi.fn()} triggerExpiryCheck={vi.fn()} showTemplateEditor={false} setShowTemplateEditor={vi.fn()}
    handleTestEmail={vi.fn()} applyOAuthProviderPreset={vi.fn()} handleSmtpOAuthAuthorize={vi.fn()} handleSmtpOAuthRevoke={vi.fn()} {...extra} />,
)

describe('EmailSection', () => {
  it('names the template once, its sentence and its button under the legend', () => {
    draw(true)
    expect(screen.getAllByText('settings.emailTemplate')).toHaveLength(1)
    expect(screen.getByText('settings.emailTemplate').tagName).toBe('LEGEND')
    expect(screen.getByRole('button', { name: 'settings.editTemplate' })).toBeEnabled()
  })

  it('sets the days of the CAs apart from those of the certificates', () => {
    const setExpiryAlerts = vi.fn()
    draw(true, { setExpiryAlerts, expiryAlerts: { enabled: true, alert_days: [30], ca_alert_days: [365, 30], recipients: [] } })
    const days = [...screen.getByRole('group', { name: 'settings.caAlertDays' }).querySelectorAll('button')]
    expect(days.map((b) => b.getAttribute('aria-pressed'))).toEqual(['true', 'false', 'false', 'true', 'false', 'false', 'false'])
    fireEvent.click(days[1])
    expect(setExpiryAlerts.mock.calls[0][0]({ alert_days: [30], ca_alert_days: [365, 30] })).toEqual({ alert_days: [30], ca_alert_days: [365, 180, 30] })
  })

  it('greys the alerts\' settings while the alerts are off, and gives them back when on', () => {
    const { unmount } = draw(false)
    expect(document.getElementById('set-expiry_recipients')).toBeDisabled()
    expect(document.getElementById('set-expiry_include_revoked')).toBeDisabled()
    expect(screen.getByRole('group', { name: 'settings.alertDays' }).querySelector('button')).toBeDisabled()
    unmount()
    draw(true)
    expect(document.getElementById('set-expiry_recipients')).toBeEnabled()
    expect(document.getElementById('set-expiry_include_revoked')).toBeEnabled()
  })
})

describe('EmailSection: what a saved server lacks to send', () => {
  const saved = { smtp_host: 'mail.example', smtp_port: 587, smtp_from_email: 'ucm@example.com', enabled: true }
  it.each([['the port', { smtp_port: null }, 'settings.emailNoPort'], ['the sender', { smtp_from_email: ' ' }, 'settings.emailNoSender']])('says %s is missing', (_what, over, text) => {
    draw(true, { savedEmail: { ...saved, ...over } })
    expect(screen.getByText(text)).toBeInTheDocument()
  })
  it.each([['nothing is missing', saved], ['no server is saved', { smtp_port: 587 }]])('says nothing when %s', (_when, savedEmail) => {
    draw(true, { savedEmail })
    expect(screen.queryByText(/settings\.emailNo/)).toBeNull()
  })
})

describe('EmailSection: alerts and no mail server', () => {
  const settings = { smtp_host: '', smtp_auth_method: 'none' }
  it('hides the alerts while they are off: a server comes first', () => {
    draw(false, { settings, expiryStoredOn: false })
    expect(screen.getByText('settings.smtpRequiredForAlerts')).toBeInTheDocument()
    expect(document.getElementById('set-expiry_enabled')).toBeNull()
  })

  it('leaves the switch of alerts that are on, and keeps it once switched off, until saved', () => {
    const setExpiryAlerts = vi.fn()
    const { unmount } = draw(true, { settings, expiryStoredOn: true, setExpiryAlerts })
    expect(screen.getByText('settings.smtpRequiredForAlerts')).toBeInTheDocument()
    fireEvent.click(document.getElementById('set-expiry_enabled'))
    expect(setExpiryAlerts.mock.calls[0][0]({ enabled: true })).toEqual({ enabled: false })
    // A run would send nothing
    expect(screen.queryByRole('button', { name: 'settings.checkNow' })).toBeNull()
    unmount()
    draw(false, { settings, expiryStoredOn: true })
    expect(document.getElementById('set-expiry_enabled')).toBeInTheDocument()
  })
})

describe('EmailSection: expiry alerts with no recipient', () => {
  it('says no e-mail is sent while the stored alerts are on without a recipient', () => {
    draw(true, { expiryWithoutRecipient: true })
    expect(screen.getByText('settings.expiryAlertsNoRecipient')).toBeInTheDocument()
  })

  it('says nothing when the stored alerts have a recipient', () => {
    draw(true, { expiryWithoutRecipient: false })
    expect(screen.queryByText('settings.expiryAlertsNoRecipient')).not.toBeInTheDocument()
  })

  it('marks the recipients the save check refused', () => {
    draw(true, { fieldErrors: { 'expiry.recipients': 'add one' } })
    expect(screen.getByText('add one')).toBeInTheDocument()
    expect(document.getElementById('set-expiry_recipients')).toHaveAttribute('aria-invalid', 'true')
  })
})
