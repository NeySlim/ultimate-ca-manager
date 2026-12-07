/**
 * The instance theme on the settings page (#485): its draft goes through the page's save bar,
 * counts as a pending change, holds the unload guard, and a later save of another section
 * sends the stored theme back, never the one loaded before it changed.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('../settings/GeneralSection', () => ({
  default: ({ settings, updateSetting }) => (
    <input aria-label="system-name" value={settings.system_name || ''} onChange={(e) => updateSetting('system_name', e.target.value)} />
  ),
}))

const perm = vi.hoisted(() => ({ write: true }))
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => perm.write, canDelete: () => true,
    isAdmin: () => true, permissions: ['*'],
  }),
}))

import { notificationSpies, themeSpies } from './pageRenderingSetup.jsx'

import SettingsPage from '../SettingsPage'
import { settingsService } from '../../services/settings.service'
import { dropAllDrafts } from '../../lib/draftMemory'

// What the server holds: each PATCH is stored, each read returns it
let stored
const bar = () => document.getElementById('settings-savebar')
const saveButton = () => within(bar()).getByRole('button', { name: 'common.save' })
const instanceGroup = () => screen.getByTestId('instance-theme')
const unloadBlocked = () => {
  const event = new Event('beforeunload', { cancelable: true })
  window.dispatchEvent(event)
  return event.defaultPrevented
}

beforeEach(() => {
  stored = { system_name: 'PKI', instance_theme_family: 'atelier', instance_theme_mode: 'system' }
  settingsService.getAll = vi.fn(async () => ({ data: { ...stored } }))
  settingsService.getEmailSettings = vi.fn().mockResolvedValue({ data: {} })
  settingsService.getSyslogConfig = vi.fn().mockResolvedValue({ data: {} })
  settingsService.updateBulk = vi.fn(async (body) => { Object.assign(stored, body); return { data: {} } })
  themeSpies.instanceTheme = { family: 'atelier', mode: 'system' }
  window.history.replaceState(null, '', '/settings')
})
afterEach(() => { vi.clearAllMocks(); dropAllDrafts(); perm.write = true })

async function loaded() {
  render(<MemoryRouter initialEntries={['/settings?tab=appearance']}><SettingsPage /></MemoryRouter>)
  await screen.findByLabelText('system-name')
  await waitFor(() => expect(within(instanceGroup()).getByLabelText('settings.instanceTheme.family')).toHaveValue('atelier'))
}

describe('SettingsPage: the instance theme (#485)', { timeout: 20000 }, () => {
  it('counts a changed instance theme as pending, in its section, under the unload guard', async () => {
    await loaded()
    expect(unloadBlocked()).toBe(false)
    expect(within(instanceGroup()).queryByRole('button', { name: 'settings.instanceTheme.save' })).toBeNull()
    fireEvent.change(within(instanceGroup()).getByLabelText('settings.instanceTheme.family'), { target: { value: 'aurore' } })
    expect(bar()).toHaveClass('dirty')
    expect(saveButton()).toBeEnabled()
    const toc = screen.getByRole('navigation', { name: 'settings.tocLabel' })
    expect(within(toc).getByRole('link', { name: /settings\.tabs\.appearance/ })).toHaveTextContent('sectioned.flagModified')
    expect(within(toc).getByRole('link', { name: /settings\.tabs\.general/ })).not.toHaveTextContent('sectioned.flagModified')
    expect(unloadBlocked()).toBe(true)
    // The draft is not applied to the page before it is saved
    expect(themeSpies.setInstanceTheme).not.toHaveBeenCalled()
  })

  it('a later save of another section sends the stored theme back, not the one loaded before', async () => {
    await loaded()
    fireEvent.change(within(instanceGroup()).getByLabelText('settings.instanceTheme.family'), { target: { value: 'aurore' } })
    fireEvent.click(within(within(instanceGroup()).getByRole('group', { name: 'settings.instanceTheme.mode' })).getByRole('button', { name: 'shell.theme.dark' }))
    await act(async () => { fireEvent.click(saveButton()) })
    expect(settingsService.updateBulk).toHaveBeenCalledTimes(1)
    expect(settingsService.updateBulk.mock.calls[0][0]).toMatchObject({ instance_theme_family: 'aurore', instance_theme_mode: 'dark' })
    expect(themeSpies.setInstanceTheme).toHaveBeenLastCalledWith({ family: 'aurore', mode: 'dark' })
    await waitFor(() => expect(saveButton()).toBeDisabled())

    fireEvent.change(screen.getByLabelText('system-name'), { target: { value: 'PKI 2' } })
    await act(async () => { fireEvent.click(saveButton()) })
    expect(settingsService.updateBulk).toHaveBeenCalledTimes(2)
    expect(settingsService.updateBulk.mock.calls[1][0]).toMatchObject({ system_name: 'PKI 2', instance_theme_family: 'aurore', instance_theme_mode: 'dark' })
    expect(stored).toMatchObject({ instance_theme_family: 'aurore', instance_theme_mode: 'dark' })
    expect(notificationSpies.showError).not.toHaveBeenCalledWith('sectioned.saveFailedToast')
  })

  it('without write:settings the default is shown from the page, not changed', async () => {
    perm.write = false
    await loaded()
    expect(within(instanceGroup()).getByLabelText('settings.instanceTheme.family')).toBeDisabled()
  })
})
