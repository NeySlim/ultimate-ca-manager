/**
 * Settings, one section per screen: the bar comes with the first change and names it, undo gives back what
 * was loaded, a save sends the changed keys only, a refusal keeps the input, and a section left with a
 * change asks what to do with it. A link opens its section, the address of one that moved leads to its page.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Link, Routes, Route, useLocation } from 'react-router'

vi.mock('../settings/GeneralSection', () => ({
  default: ({ settings, updateSetting }) => (
    <input aria-label="system-name" value={settings.system_name || ''} onChange={(e) => updateSetting('system_name', e.target.value)} />
  ),
}))
vi.mock('../settings/EmailSection', () => ({
  default: ({ settings, updateSetting, fieldErrors = {} }) => (
    <>
      <input aria-label="smtp-host" value={settings.smtp_host || ''} onChange={(e) => updateSetting('smtp_host', e.target.value)} />
      <input aria-label="smtp-port" value={settings.smtp_port ?? ''} aria-invalid={fieldErrors.smtp_port ? true : undefined}
        onChange={(e) => updateSetting('smtp_port', e.target.value === '' ? '' : Number(e.target.value))} />
      {fieldErrors.smtp_port && <p>{fieldErrors.smtp_port}</p>}
    </>
  ),
}))
vi.mock('../settings/AuditSection', () => ({
  default: ({ syslogConfig, updateSyslogConfig, updateSetting, settings, handleTestSyslog, syslogTestResult }) => (
    <>
      <button type="button" onClick={handleTestSyslog}>test-syslog</button>
      {syslogTestResult && <p data-testid="syslog-result">{`${syslogTestResult.ok}:${syslogTestResult.text}`}</p>}
      <input aria-label="syslog-host" value={syslogConfig.host || ''} onChange={(e) => updateSyslogConfig('host', e.target.value)} />
      <input aria-label="retention" value={settings.audit_retention_days ?? ''} onChange={(e) => updateSetting('audit_retention_days', e.target.value)} />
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

const at = { url: '' }
function Where() {
  const { pathname, search, hash } = useLocation()
  at.url = `${pathname}${search}${hash}`
  return null
}
const open = (entry = '/settings') => render(
  <MemoryRouter initialEntries={[entry]}>
    <Link to="/certificates">elsewhere</Link>
    <Where />
    <Routes>
      <Route path="/settings" element={<SettingsPage />} />
      <Route path="*" element={<p>another page</p>} />
    </Routes>
  </MemoryRouter>,
)
const type = async (label, value) => fireEvent.change(await screen.findByLabelText(label), { target: { value } })
const bar = () => document.getElementById('settings-savebar')
// As a mouse or a keyboard does: the button takes the focus, then the click
const press = (name) => act(async () => {
  const button = within(bar()).getByRole('button', { name })
  button.focus()
  fireEvent.click(button)
})
const tocLink = (label) => within(screen.getByRole('navigation', { name: 'settings.tocLabel' })).getByRole('link', { name: new RegExp(label) })
const leaving = () => screen.queryByTestId('leave-form')
const answer = (name) => act(async () => { fireEvent.click(within(leaving()).getByRole('button', { name })) })

beforeEach(() => {
  settingsService.getAll = vi.fn().mockResolvedValue({ data: { system_name: 'PKI', audit_retention_days: 90 } })
  settingsService.getEmailSettings = vi.fn().mockResolvedValue({ data: { smtp_host: 'smtp.example.com', smtp_port: 587 } })
  settingsService.getSyslogConfig = vi.fn().mockResolvedValue({ data: { enabled: true, host: 'log.example.com', port: 514 } })
  settingsService.updateBulk = vi.fn().mockResolvedValue({ data: {} })
  settingsService.updateEmailSettings = vi.fn().mockResolvedValue({ data: {} })
  settingsService.updateSyslogConfig = vi.fn().mockResolvedValue({ data: {} })
})
afterEach(() => vi.clearAllMocks())

describe('SettingsPage: the bar of a change', () => {
  it('comes with the first change in the page head, not over the fields, and goes with the last (#525)', async () => {
    open('/settings?tab=email')
    await screen.findByLabelText('smtp-host')
    expect(bar()).toBeNull()
    await type('smtp-host', 'relay.example.com')
    expect(document.querySelector('.page-head')).toContainElement(bar())
    expect(document.getElementById('view-scroll')).not.toContainElement(bar())
    await press('sectioned.undo')
    expect(bar()).toBeNull()
  })
})

describe('SettingsPage: one section per screen', () => {
  it('draws the section of the address alone, listed in four groups that hold every section once', async () => {
    open('/settings?tab=email')
    await screen.findByLabelText('smtp-host')
    expect([...document.querySelectorAll('[id^="set-sec-"]')].map((e) => e.id)).toEqual(['set-sec-email'])
    const toc = document.getElementById('settings-toc')
    expect([...toc.querySelectorAll('h2')].map((h) => h.textContent)).toEqual([
      'settings.groups.instance', 'settings.groups.access', 'settings.groups.alerts', 'settings.groups.maintenance'])
    const listed = [...toc.querySelectorAll('a[data-jump]')].map((a) => a.dataset.jump)
    expect(listed).toEqual(['general', 'appearance', 'https', 'security', 'sso', 'email', 'webhooks', 'audit', 'ct', 'backup', 'scheduler', 'database', 'updates'])
    expect([...document.querySelectorAll('#settings-jump option')].map((o) => o.value)).toEqual(listed)
    expect(tocLink('settings.tabs.email')).toHaveAttribute('aria-current', 'true')
    // General's own fields are not on this screen, nor read for it
    expect(screen.queryByLabelText('system-name')).toBeNull()
    expect(settingsService.getAll).not.toHaveBeenCalled()
  })

  it.each([['?tab=audit', 'audit'], ['?section=audit', 'audit'], ['?tab=nowhere', 'general']])('opens %s on %s', async (search, id) => {
    open(`/settings${search}`)
    expect(document.getElementById(`set-sec-${id}`)).not.toBeNull()
  })

  it('gives the title of the section a link names the focus, without the keyboard outline', async () => {
    open('/settings?tab=email')
    const title = document.getElementById('set-title-email')
    await waitFor(() => expect(document.activeElement).toBe(title))
    expect(title).toHaveAttribute('data-quiet-focus')
  })

  it('opens a section picked in the menu and writes it in the address', async () => {
    open()
    await act(async () => { fireEvent.click(tocLink('settings.tabs.audit')) })
    expect(at.url).toBe('/settings?tab=audit')
    await waitFor(() => expect(document.activeElement).toBe(document.getElementById('set-title-audit')))
  })

  it.each([
    ['deploy', '/deployment'],
    ['autoRenewal', '/deployment?tab=renewal'],
    ['xcepWstep', '/windows'],
    ['xcepWstep&profile=4', '/windows?profile=4'],
    ['adConnector&ad-sort=realm', '/windows?ad-sort=realm&tab=adConnector'],
    ['microsoftCA', '/windows?tab=microsoftCA'],
    ['about', '/settings?tab=updates'],
  ])('leads the old address of %s to %s', async (tab, url) => {
    open(`/settings?tab=${tab}`)
    await waitFor(() => expect(at.url).toBe(url))
  })
})

describe('SettingsPage: the save bar of a section', () => {
  it('shows no bar until something changes, then names the field; undo gives back what was loaded', async () => {
    open()
    await screen.findByLabelText('system-name')
    expect(bar()).toBeNull()
    await type('system-name', 'PKI 2')
    expect(bar()).toHaveTextContent('sectioned.pendingTitle')
    expect(bar()).toHaveTextContent('settings.systemName')
    await press('sectioned.undo')
    expect(screen.getByLabelText('system-name')).toHaveValue('PKI')
    expect(bar()).toBeNull()
    // Typed back by hand: nothing pending either
    await type('system-name', 'PKI 2')
    await type('system-name', 'PKI')
    expect(bar()).toBeNull()
  })

  it('sends the last value typed and the changed keys only, once, and reads the section again', async () => {
    open()
    await type('system-name', 'PKI 2')
    await type('system-name', 'PKI 3')
    settingsService.getAll.mockResolvedValue({ data: { system_name: 'PKI 3', audit_retention_days: 90 } })
    await press('common.save')
    expect(settingsService.updateBulk.mock.calls).toEqual([[{ system_name: 'PKI 3' }]])
    expect(notificationSpies.showSuccess).toHaveBeenCalledWith('sectioned.savedToast')
    expect(bar()).toBeNull()
    expect(screen.getByLabelText('system-name')).toHaveValue('PKI 3')
    // The focus the bar held goes to the section, not to the top of the page
    expect(document.activeElement).toBe(document.getElementById('set-title-general'))
  })

  it('stores each changed part by its own route; one refused is said in the bar, its input kept, the other stored', async () => {
    settingsService.updateSyslogConfig = vi.fn().mockRejectedValue(new Error('Syslog refused'))
    open('/settings?tab=audit')
    await type('retention', '30')
    await type('syslog-host', 'log2.example.com')
    settingsService.getAll.mockResolvedValue({ data: { audit_retention_days: '30' } })
    await press('common.save')
    expect(settingsService.updateBulk).toHaveBeenCalledWith({ audit_retention_days: '30' })
    expect(settingsService.updateSyslogConfig).toHaveBeenCalledWith(expect.objectContaining({ host: 'log2.example.com' }))
    expect(within(bar()).getByRole('alert')).toHaveTextContent('Syslog refused')
    expect(screen.getByLabelText('syslog-host')).toHaveValue('log2.example.com')
    expect(notificationSpies.showSuccess).not.toHaveBeenCalled()
    // Sent again, the part already stored stays out
    settingsService.updateSyslogConfig.mockResolvedValue({ data: {} })
    await press('common.save')
    expect(settingsService.updateBulk).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(bar()).toBeNull())
  })

  it('sends nothing while a port is out of range, marks the field and focuses it', async () => {
    open('/settings?tab=email')
    await type('smtp-port', '99999')
    await press('common.save')
    expect(settingsService.updateEmailSettings).not.toHaveBeenCalled()
    const port = screen.getByLabelText('smtp-port')
    expect(port).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText('settings.portOutOfRange')).toBeInTheDocument()
    await waitFor(() => expect(document.activeElement).toBe(port))
    expect(document.getElementById('settings-announce')).toHaveTextContent('sectioned.fieldsToCorrect')
    // Typing in the field clears its mark; a valid port is then sent
    await type('smtp-port', '2525')
    expect(port).not.toHaveAttribute('aria-invalid')
    await press('common.save')
    expect(settingsService.updateEmailSettings).toHaveBeenCalledWith(expect.objectContaining({ smtp_port: 2525 }))
  })

  it('saves on Enter in a field, as a form does', async () => {
    open()
    await type('system-name', 'PKI 2')
    await act(async () => { fireEvent.keyDown(screen.getByLabelText('system-name'), { key: 'Enter' }) })
    expect(settingsService.updateBulk).toHaveBeenCalledWith({ system_name: 'PKI 2' })
  })
})

describe('SettingsPage: a section left with a change pending', () => {
  it('goes at once while nothing is pending', async () => {
    open()
    await screen.findByLabelText('system-name')
    await act(async () => { fireEvent.click(tocLink('settings.tabs.audit')) })
    expect(leaving()).toBeNull()
    expect(at.url).toBe('/settings?tab=audit')
  })

  it.each([['another section', () => fireEvent.click(tocLink('settings.tabs.audit')), '/settings?tab=audit'],
    ['another page', () => fireEvent.click(screen.getByText('elsewhere')), '/certificates']])('asks before %s, and stays on request with the change', async (_name, go, url) => {
    open()
    await type('system-name', 'PKI 2')
    await act(async () => { go() })
    expect(leaving()).toHaveTextContent('settings.leave.text')
    expect(at.url).toBe('/settings')
    await answer('settings.leave.stay')
    expect(leaving()).toBeNull()
    expect(screen.getByLabelText('system-name')).toHaveValue('PKI 2')
    // Left without saving: nothing sent
    await act(async () => { go() })
    await answer('settings.leave.discard')
    await waitFor(() => expect(at.url).toBe(url))
    expect(settingsService.updateBulk).not.toHaveBeenCalled()
  })

  it('saves then leaves, or stays on a refusal with its reason and the input', async () => {
    settingsService.updateBulk = vi.fn().mockRejectedValueOnce(new Error('Name refused')).mockResolvedValue({ data: {} })
    open()
    await type('system-name', 'PKI 2')
    await act(async () => { fireEvent.click(tocLink('settings.tabs.audit')) })
    await answer('settings.leave.save')
    expect(leaving()).toBeNull()
    expect(at.url).toBe('/settings')
    expect(within(bar()).getByRole('alert')).toHaveTextContent('Name refused')
    expect(screen.getByLabelText('system-name')).toHaveValue('PKI 2')
    await act(async () => { fireEvent.click(tocLink('settings.tabs.audit')) })
    await answer('settings.leave.save')
    await waitFor(() => expect(at.url).toBe('/settings?tab=audit'))
    expect(settingsService.updateBulk).toHaveBeenLastCalledWith({ system_name: 'PKI 2' })
  })
})

describe('SettingsPage: left while a slow save runs', () => {
  // A saved, B typed while its answer is awaited, then a link
  const typedMeanwhile = async () => {
    const answers = []
    settingsService.updateBulk = vi.fn(() => new Promise((resolve, reject) => { answers.push({ resolve, reject }) }))
    open()
    await type('system-name', 'A')
    await press('common.save')
    await type('system-name', 'AB')
    await act(async () => { fireEvent.click(screen.getByText('elsewhere')) })
    await answer('settings.leave.save')
    expect(settingsService.updateBulk.mock.calls).toEqual([[{ system_name: 'A' }]])
    await act(async () => { answers[0].resolve({ data: {} }) })
    await waitFor(() => expect(settingsService.updateBulk).toHaveBeenCalledTimes(2))
    expect(settingsService.updateBulk).toHaveBeenLastCalledWith({ system_name: 'AB' })
    expect(at.url).toBe('/settings')
    return answers[1]
  }
  it('goes once what was typed meanwhile is written too', async () => {
    const second = await typedMeanwhile()
    await act(async () => { second.resolve({ data: {} }) })
    await waitFor(() => expect(at.url).toBe('/certificates'))
    expect(settingsService.updateBulk).toHaveBeenCalledTimes(2)
  })
  it('stays with the draft when that one is refused', async () => {
    const second = await typedMeanwhile()
    await act(async () => { second.reject(new Error('Name refused')) })
    await waitFor(() => expect(leaving()).toBeNull())
    expect(at.url).toBe('/settings')
    expect(screen.getByLabelText('system-name')).toHaveValue('AB')
    expect(bar()).toHaveTextContent('Name refused')
  })
})

describe('SettingsPage: the syslog test', () => {
  it('tests the saved forwarding and keeps the result beside the button', async () => {
    settingsService.testSyslog = vi.fn().mockResolvedValue({ message: 'sent' })
    open('/settings?tab=audit')
    fireEvent.click(await screen.findByText('test-syslog'))
    expect(await screen.findByTestId('syslog-result')).toHaveTextContent('true:sent')
    expect(settingsService.testSyslog).toHaveBeenCalledTimes(1)
  })

  it('says syslog is off instead of testing a forwarding that is not saved on', async () => {
    settingsService.getSyslogConfig = vi.fn().mockResolvedValue({ data: { enabled: false, host: 'log.example.com', port: 514 } })
    settingsService.testSyslog = vi.fn()
    open('/settings?tab=audit')
    fireEvent.click(await screen.findByText('test-syslog'))
    expect(await screen.findByTestId('syslog-result')).toHaveTextContent('false:settings.syslogTestOff')
    expect(settingsService.testSyslog).not.toHaveBeenCalled()
  })
})
