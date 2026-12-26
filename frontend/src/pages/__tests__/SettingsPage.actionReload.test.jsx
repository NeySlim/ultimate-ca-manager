/**
 * Settings: a one-off action (revoke or authorize SMTP OAuth, clear the backup password)
 * reloads its section but keeps the change still pending in it.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('../settings/EmailSection', () => ({
  default: ({ settings, updateSetting, handleSmtpOAuthRevoke, handleSmtpOAuthAuthorize }) => (
    <>
      <input aria-label="smtp-host" value={settings.smtp_host || ''} onChange={(e) => updateSetting('smtp_host', e.target.value)} />
      <input aria-label="client-id" value={settings.smtp_oauth_client_id || ''} onChange={(e) => updateSetting('smtp_oauth_client_id', e.target.value)} />
      <button type="button" onClick={handleSmtpOAuthRevoke}>revoke</button>
      <button type="button" onClick={handleSmtpOAuthAuthorize}>authorize</button>
    </>
  ),
}))
vi.mock('../settings/BackupSection', () => ({
  default: ({ settings, updateSetting, handleClearBackupPassword }) => (
    <>
      <input aria-label="retention" value={settings.backup_retention_days ?? ''} onChange={(e) => updateSetting('backup_retention_days', e.target.value)} />
      <output data-testid="scheduled">{String(settings.auto_backup_enabled)}</output>
      <button type="button" onClick={handleClearBackupPassword}>clear-backup-password</button>
    </>
  ),
}))
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true,
    isAdmin: () => true, permissions: ['*'],
  }),
}))

import { notificationSpies } from './pageRenderingSetup.jsx'
import SettingsPage from '../SettingsPage'
import { settingsService } from '../../services/settings.service'

beforeEach(() => {
  settingsService.getAll = vi.fn().mockResolvedValue({ data: { backup_retention_days: 30, auto_backup_enabled: true, backup_password_set: true } })
  settingsService.getEmailSettings = vi.fn().mockResolvedValue({ data: { smtp_host: 'smtp.example.com', smtp_port: 587 } })
  settingsService.updateBulk = vi.fn().mockResolvedValue({ data: {} })
  settingsService.updateEmailSettings = vi.fn().mockResolvedValue({ data: {} })
  settingsService.revokeSmtpOAuth = vi.fn().mockResolvedValue({ data: {} })
  settingsService.getSmtpOAuthAuthorizeUrl = vi.fn().mockResolvedValue({ data: { authorize_url: 'https://idp.example.com/authorize' } })
  notificationSpies.showConfirm = vi.fn().mockResolvedValue(true)
})
afterEach(() => vi.clearAllMocks())

// A message as the browser delivers it: its origin, and the window that sent it
function postFrom(source, data, origin = window.location.origin) {
  const event = new MessageEvent('message', { data, origin })
  Object.defineProperty(event, 'source', { value: source })
  window.dispatchEvent(event)
}

const open = (tab) => render(<MemoryRouter initialEntries={[`/settings?tab=${tab}`]}><SettingsPage /></MemoryRouter>)
async function openEmail() {
  open('email')
  await waitFor(() => expect(screen.getByLabelText('smtp-host')).toHaveValue('smtp.example.com'), { timeout: 5000 })
}

describe('SettingsPage: a one-off action keeps the pending drafts', { timeout: 20000 }, () => {
  it('after revoking SMTP OAuth', async () => {
    await openEmail()
    fireEvent.change(screen.getByLabelText('smtp-host'), { target: { value: 'smtp2.example.com' } })
    const loads = settingsService.getEmailSettings.mock.calls.length
    await act(async () => { fireEvent.click(screen.getByText('revoke')) })
    await waitFor(() => expect(settingsService.getEmailSettings.mock.calls.length).toBeGreaterThan(loads))
    await act(async () => {})
    expect(screen.getByLabelText('smtp-host')).toHaveValue('smtp2.example.com')
  })

  it('after clearing the backup password', async () => {
    open('backup')
    fireEvent.change(await screen.findByLabelText('retention', {}, { timeout: 5000 }), { target: { value: '777' } })
    await act(async () => { fireEvent.click(screen.getByText('clear-backup-password')) })
    // The schedule never stays on without a password: it is turned off in the same request
    expect(notificationSpies.showConfirm).toHaveBeenCalledWith('settings.clearBackupPasswordScheduleOff', expect.anything())
    expect(settingsService.updateBulk).toHaveBeenCalledWith({ clear_backup_password: true, auto_backup_enabled: false })
    await act(async () => {})
    expect(screen.getByLabelText('retention')).toHaveValue('777')
  })

  it('saves the changed account before its consent, then reads what the server holds', async () => {
    const popup = { closed: false }
    const opened = vi.spyOn(window, 'open').mockReturnValue(popup)
    try {
      await openEmail()
      fireEvent.change(screen.getByLabelText('client-id'), { target: { value: 'client-2' } })
      await act(async () => { fireEvent.click(screen.getByText('authorize')) })
      expect(settingsService.updateEmailSettings).toHaveBeenCalledWith(expect.objectContaining({ smtp_oauth_client_id: 'client-2' }))
      const loads = settingsService.getEmailSettings.mock.calls.length
      await act(async () => { postFrom(popup, { type: 'smtp-oauth', ok: true }) })
      await waitFor(() => expect(settingsService.getEmailSettings.mock.calls.length).toBeGreaterThan(loads))
      expect(screen.getByLabelText('client-id')).toHaveValue('')
    } finally {
      popup.closed = true
      opened.mockRestore()
    }
  })
})

describe('SettingsPage: the SMTP OAuth result comes from its own popup only', { timeout: 20000 }, () => {
  it.each([
    ['another origin', (popup) => [popup, 'https://idp.example.com']],
    ['another window of the console origin', () => [window, window.location.origin]],
    ['no window at all', () => [null, window.location.origin]],
  ])('ignores a success posted from %s', async (_name, from) => {
    const popup = { closed: false }
    const opened = vi.spyOn(window, 'open').mockReturnValue(popup)
    try {
      await openEmail()
      await act(async () => { fireEvent.click(screen.getByText('authorize')) })
      const [source, origin] = from(popup)
      await act(async () => { postFrom(source, { type: 'smtp-oauth', ok: true }, origin) })
      expect(notificationSpies.showSuccess).not.toHaveBeenCalledWith('settings.smtpOauthSuccess')
      // The popup's own answer still settles it
      await act(async () => { postFrom(popup, { type: 'smtp-oauth', ok: true }) })
      await waitFor(() => expect(notificationSpies.showSuccess).toHaveBeenCalledWith('settings.smtpOauthSuccess'))
    } finally {
      popup.closed = true
      opened.mockRestore()
    }
  })
})
