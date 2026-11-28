/**
 * A section of the Settings page is drawn once its own reads have answered: before, its
 * placeholder, never its fields on their defaults (a value typed there would be overwritten).
 */
import { describe, it, expect, vi, beforeAll, beforeEach } from 'vitest'
import { render, act, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import './pageRenderingSetup.jsx'
import { showSections, recordNetwork } from './settingsNetwork'

vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true,
    isAdmin: () => true, permissions: ['*'],
  }),
}))

let SettingsPage
let apiClient
let dropSharedRequests

beforeAll(async () => {
  for (const name of ['cas', 'settings', 'system', 'audit', 'certificates']) vi.doUnmock(`../../services/${name}.service`)
  vi.resetModules()
  ;({ apiClient } = await import('../../services/apiClient'))
  ;({ dropSharedRequests } = await import('../../lib/sharedRequest'))
  ;({ default: SettingsPage } = await import('../SettingsPage'))
}, 60000)

beforeEach(() => {
  dropSharedRequests()
  recordNetwork(apiClient)
})

describe('Settings page: a section waits for its reads', () => {
  it('shows its placeholder, not its default fields, until its read answers', async () => {
    let answer
    const held = new Promise((resolve) => { answer = resolve })
    const others = apiClient.get.getMockImplementation()
    apiClient.get.mockImplementation((url, ...rest) => (url === '/system/audit/syslog' ? held : others(url, ...rest)))
    showSections(['audit'])
    render(<MemoryRouter initialEntries={['/settings?tab=audit']}><SettingsPage /></MemoryRouter>)
    const frame = () => document.getElementById('set-sec-audit')
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/system/audit/syslog'))
    // Long enough for the page's settings to have answered
    await act(() => new Promise((resolve) => setTimeout(resolve, 300)))
    expect(frame().querySelector('#set-syslog_host')).toBeNull()
    expect(frame().querySelector('.sk-panel')).not.toBeNull()
    await act(async () => { answer({ data: { enabled: true, host: 'logs.example.com', port: 514 } }) })
    await waitFor(() => expect(frame().querySelector('#set-syslog_host')).toHaveValue('logs.example.com'))
  })
})
