/**
 * Settings: a save that would turn scheduled backups on without a password, or expiry
 * alerts on without a recipient, is stopped on the page with the field marked; the
 * server's own refusal is said by its reason.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('../settings/BackupSection', () => ({
  default: ({ updateSetting, fieldErrors = {} }) => (
    <>
      <button type="button" onClick={() => updateSetting('auto_backup_enabled', true)}>backup-on</button>
      {fieldErrors.backup_password && <p data-testid="backup-error">{fieldErrors.backup_password}</p>}
    </>
  ),
}))
vi.mock('../settings/EmailSection', () => ({
  default: ({ setExpiryAlerts, fieldErrors = {} }) => (
    <>
      <button type="button" onClick={() => setExpiryAlerts((prev) => ({ ...prev, enabled: true }))}>alerts-on</button>
      {fieldErrors['expiry.recipients'] && <p data-testid="expiry-error">{fieldErrors['expiry.recipients']}</p>}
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
import { dropAllDrafts } from '../../lib/draftMemory'

const saveButton = () => within(document.getElementById('settings-savebar')).getByRole('button', { name: 'common.save' })

beforeEach(() => {
  settingsService.getAll = vi.fn().mockResolvedValue({ data: { system_name: 'PKI', auto_backup_enabled: false, backup_password_set: false } })
  settingsService.getEmailSettings = vi.fn().mockResolvedValue({ data: { smtp_host: 'smtp.example.com', smtp_port: 587 } })
  settingsService.getExpiryAlerts = vi.fn().mockResolvedValue({ data: { enabled: false, alert_days: [30], recipients: [], include_revoked: false, exclude_acme: false } })
  settingsService.updateBulk = vi.fn().mockResolvedValue({ data: {} })
  settingsService.updateExpiryAlerts = vi.fn().mockResolvedValue({ data: {} })
  notificationSpies.showConfirm = vi.fn().mockResolvedValue(false)
  window.history.replaceState(null, '', '/settings')
})
afterEach(() => { vi.clearAllMocks(); dropAllDrafts() })

async function loaded() {
  render(<MemoryRouter><SettingsPage /></MemoryRouter>)
  await screen.findByText('backup-on', {}, { timeout: 5000 })
  await screen.findByText('alerts-on', {}, { timeout: 5000 })
}

describe('SettingsPage: states a save may not enter', { timeout: 20000 }, () => {
  it('turning scheduled backups on with no password stops the save on the password field', async () => {
    await loaded()
    fireEvent.click(screen.getByText('backup-on'))
    await act(async () => { fireEvent.click(saveButton()) })
    expect(screen.getByTestId('backup-error')).toHaveTextContent('settings.check.backupPasswordRequired')
    expect(settingsService.updateBulk).not.toHaveBeenCalled()
  })

  it('turning expiry alerts on with no recipient stops the save on the recipients', async () => {
    await loaded()
    fireEvent.click(screen.getByText('alerts-on'))
    await act(async () => { fireEvent.click(saveButton()) })
    expect(screen.getByTestId('expiry-error')).toHaveTextContent('settings.check.expiryRecipientsRequired')
    expect(settingsService.updateExpiryAlerts).not.toHaveBeenCalled()
  })

  it('a refusal of the server is said by its reason', async () => {
    const refused = Object.assign(new Error('Certificate expiry alerts need at least one recipient'),
      { status: 400, data: { details: { reason: 'recipients_required', field: 'recipients' } } })
    settingsService.getExpiryAlerts = vi.fn().mockResolvedValue({ data: { enabled: false, alert_days: [30], recipients: ['ops@example.org'], include_revoked: false, exclude_acme: false } })
    settingsService.updateExpiryAlerts = vi.fn().mockRejectedValue(refused)
    await loaded()
    fireEvent.click(screen.getByText('alerts-on'))
    await act(async () => { fireEvent.click(saveButton()) })
    await waitFor(() => expect(settingsService.updateExpiryAlerts).toHaveBeenCalled())
    await waitFor(() => expect(screen.getAllByText('settings.check.expiryRecipientsRequired').length).toBeGreaterThan(0))
  })
})
