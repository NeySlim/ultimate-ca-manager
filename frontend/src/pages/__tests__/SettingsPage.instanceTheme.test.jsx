/**
 * The instance theme in its section (#485): a draft under the save bar and the unload guard, applied to
 * the page once stored, never before.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const perm = vi.hoisted(() => ({ write: true }))
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => perm.write, canDelete: () => true,
    isAdmin: () => true, permissions: ['*'],
  }),
}))

import { themeSpies } from './pageRenderingSetup.jsx'

import SettingsPage from '../SettingsPage'
import { settingsService } from '../../services/settings.service'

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
})
afterEach(() => { vi.clearAllMocks(); perm.write = true })

async function loaded() {
  render(<MemoryRouter initialEntries={['/settings?tab=appearance']}><SettingsPage /></MemoryRouter>)
  await screen.findByTestId('instance-theme')
  await waitFor(() => expect(within(instanceGroup()).getByLabelText('settings.instanceTheme.family')).toHaveValue('atelier'))
}

describe('SettingsPage: the instance theme (#485)', { timeout: 20000 }, () => {
  it('counts a changed instance theme as pending, in its section, under the unload guard', async () => {
    await loaded()
    expect(unloadBlocked()).toBe(false)
    expect(within(instanceGroup()).queryByRole('button', { name: 'settings.instanceTheme.save' })).toBeNull()
    fireEvent.change(within(instanceGroup()).getByLabelText('settings.instanceTheme.family'), { target: { value: 'aurore' } })
    expect(saveButton()).toBeEnabled()
    expect(bar()).toHaveTextContent('settings.instanceTheme.family')
    expect(unloadBlocked()).toBe(true)
    // The draft is not applied to the page before it is saved
    expect(themeSpies.setInstanceTheme).not.toHaveBeenCalled()
  })

  it('stores the changed theme, then applies it to the page', async () => {
    await loaded()
    fireEvent.change(within(instanceGroup()).getByLabelText('settings.instanceTheme.family'), { target: { value: 'aurore' } })
    fireEvent.click(within(within(instanceGroup()).getByRole('group', { name: 'settings.instanceTheme.mode' })).getByRole('button', { name: 'shell.theme.dark' }))
    await act(async () => { fireEvent.click(saveButton()) })
    expect(settingsService.updateBulk.mock.calls).toEqual([[{ instance_theme_family: 'aurore', instance_theme_mode: 'dark' }]])
    expect(themeSpies.setInstanceTheme).toHaveBeenLastCalledWith({ family: 'aurore', mode: 'dark' })
    await waitFor(() => expect(bar()).toBeNull())
  })

  it('without write:settings the default is shown from the page, not changed', async () => {
    perm.write = false
    await loaded()
    expect(within(instanceGroup()).getByLabelText('settings.instanceTheme.family')).toBeDisabled()
  })
})
