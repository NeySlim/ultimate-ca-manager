/** The switch of the mail server: on with the first server saved, never back on by another save, told and offered when off. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

let mayWrite = true
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: (p) => mayWrite || !p.startsWith('write:'), canRead: () => true, canWrite: () => mayWrite, canDelete: () => true, isAdmin: () => true, permissions: ['*'],
  }),
}))

import './pageRenderingSetup.jsx'
import SettingsPage from '../SettingsPage'
import { settingsService } from '../../services/settings.service'
import { apiContract } from '../../test/apiContract'

const { email: BLANK, expiry: ALERTS } = apiContract('settings_defaults')
const SERVER = { ...BLANK, id: 1, enabled: true, smtp_host: 'mail.example.com', from_email: 'ucm@example.com' }
let stored
beforeEach(() => {
  mayWrite = true
  settingsService.getAll = vi.fn().mockResolvedValue({ data: {} })
  settingsService.getSmtpOAuthProviders = vi.fn().mockResolvedValue({ data: { providers: {} } })
  settingsService.getExpiryAlerts = vi.fn().mockResolvedValue({ data: ALERTS })
  settingsService.getEmailSettings = vi.fn(async () => ({ data: stored }))
  settingsService.updateEmailSettings = vi.fn(async (body) => { stored = { ...stored, ...body }; return { data: {} } })
})
const open = async (saved) => {
  stored = saved
  render(<MemoryRouter initialEntries={['/settings?tab=email']}><SettingsPage /></MemoryRouter>)
  await waitFor(() => expect(document.getElementById('set-smtp_host')).not.toBeNull())
}
const type = (id, value) => fireEvent.change(document.getElementById(id), { target: { value } })
const save = async () => { await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'common.save' })) }) }
const sent = () => settingsService.updateEmailSettings.mock.calls.map(([body]) => body)
const turnOn = () => screen.queryByRole('button', { name: 'protocols.status.turnOn' })

describe('the switch of the mail server', () => {
  it('goes on with the first server saved', async () => {
    await open(BLANK)
    expect(screen.queryByText('settings.emailOff')).toBeNull()
    type('set-smtp_host', 'mail.example.com')
    type('set-smtp_from_email', 'ucm@example.com')
    await save()
    expect(sent()).toEqual([{ smtp_host: 'mail.example.com', from_email: 'ucm@example.com', enabled: true }])
  })

  it('stays off when another setting is saved', async () => {
    await open({ ...SERVER, enabled: false })
    type('set-smtp_from_email', 'pki@example.com')
    await save()
    expect(sent()).toEqual([{ from_email: 'pki@example.com' }])
    expect(screen.getByText('settings.emailOff')).toBeInTheDocument()
  })

  it('is told when off, and turned on from there without losing what is typed', async () => {
    await open({ ...SERVER, enabled: false })
    type('set-smtp_from_email', 'pki@example.com')
    await act(async () => { fireEvent.click(turnOn()) })
    expect(sent()).toEqual([{ enabled: true }])
    await waitFor(() => expect(screen.queryByText('settings.emailOff')).toBeNull())
    expect(turnOn()).toBeNull()
    expect(document.getElementById('set-smtp_from_email')).toHaveValue('pki@example.com')
  })

  it('is told, with no button, to who may not write the settings', async () => {
    mayWrite = false
    await open({ ...SERVER, enabled: false })
    expect(screen.getByText('settings.emailOff')).toBeInTheDocument()
    expect(turnOn()).toBeNull()
  })

  it('leaves alerts that are on something to be switched off with, no server being there', async () => {
    settingsService.getExpiryAlerts = vi.fn().mockResolvedValue({ data: { ...ALERTS, enabled: true } })
    settingsService.updateExpiryAlerts = vi.fn().mockResolvedValue({ data: {} })
    await open(BLANK)
    await waitFor(() => expect(document.getElementById('set-expiry_enabled')).not.toBeNull())
    fireEvent.click(document.getElementById('set-expiry_enabled'))
    await save()
    expect(settingsService.updateExpiryAlerts).toHaveBeenCalledWith({ enabled: false })
  })

  it('says nothing while the server is on', async () => {
    await open(SERVER)
    expect(screen.queryByText('settings.emailOff')).toBeNull()
  })
})
