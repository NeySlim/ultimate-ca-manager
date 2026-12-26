/**
 * The Settings page asks what the section shown needs, each thing once, and nothing for the others; a
 * section is drawn once its own reads have answered (a value typed on a default would be overwritten).
 */
import { describe, it, expect, vi, beforeAll, beforeEach } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import './pageRenderingSetup.jsx'
import { recordNetwork } from './settingsNetwork'

vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true,
    isAdmin: () => true, permissions: ['*'],
  }),
}))

let SettingsPage
let apiClient
let dropSharedRequests
let net

beforeAll(async () => {
  // The services run for real here, over the mocked HTTP client
  for (const name of ['cas', 'settings', 'system', 'audit', 'certificates']) vi.doUnmock(`../../services/${name}.service`)
  vi.resetModules()
  ;({ apiClient } = await import('../../services/apiClient'))
  ;({ dropSharedRequests } = await import('../../lib/sharedRequest'))
  ;({ default: SettingsPage } = await import('../SettingsPage'))
  // The page's module tree is imported afresh: on a loaded host it takes more than the 10 s default
}, 60000)

beforeEach(() => {
  dropSharedRequests()
  net = recordNetwork(apiClient)
})

const open = (tab) => render(<MemoryRouter initialEntries={[tab ? `/settings?tab=${tab}` : '/settings']}><SettingsPage /></MemoryRouter>)

// One read each section alone needs
const READS = {
  https: '/system/https/cert-info', security: '/system/security/encryption-status', sso: '/sso/providers',
  email: '/settings/email', webhooks: '/webhooks', audit: '/system/audit/syslog', ct: '/settings/ct', backup: '/system/backups',
  scheduler: '/system/scheduler', database: '/system/database/stats', updates: '/system/updates/settings',
}

describe('Settings page: the requests of a section', () => {
  it.each(Object.keys(READS))('%s asks its own reads, each once, and none of another section', async (id) => {
    open(id)
    await waitFor(() => expect(net.asked).toContain(READS[id]))
    await net.quiet()
    const others = Object.entries(READS).filter(([other, url]) => other !== id && net.asked.includes(url)).map(([other]) => other)
    expect(others).toEqual([])
    // The jobs are asked by kind: a running backup, a running restore
    expect(net.asked.filter((url, i) => url !== '/system/jobs' && net.asked.indexOf(url) !== i)).toEqual([])
    expect(net.asked.length, net.asked.join('\n')).toBeLessThanOrEqual(6)
  })

  it('General asks its settings alone: what it folds is read when it is opened', async () => {
    open()
    await waitFor(() => expect(net.asked).toContain('/settings/general'))
    await net.quiet()
    expect(net.asked).toEqual(['/settings/general'])
    const fold = screen.getByRole('button', { name: 'settings.publicEndpoints.title' })
    fireEvent.click(fold)
    await waitFor(() => expect(net.asked).toEqual(['/settings/general', '/settings/public-endpoints']))
    // Closed and opened again: what it read stays
    fireEvent.click(fold)
    fireEvent.click(fold)
    await net.quiet()
    expect(net.asked).toHaveLength(2)
  })

  it('shows a placeholder, not default fields, until the read answers', async () => {
    let answer
    const held = new Promise((resolve) => { answer = resolve })
    const others = apiClient.get.getMockImplementation()
    apiClient.get.mockImplementation((url, ...rest) => (url === '/system/audit/syslog' ? held : others(url, ...rest)))
    open('audit')
    const frame = () => document.getElementById('set-sec-audit')
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/system/audit/syslog'))
    // Long enough for the page's settings to have answered
    await act(() => new Promise((resolve) => setTimeout(resolve, 300)))
    expect(frame().querySelector('#set-syslog_enabled')).toBeNull()
    expect(frame().querySelector('.sk-panel')).not.toBeNull()
    await act(async () => { answer({ data: { enabled: true, host: 'logs.example.com', port: 514 } }) })
    await waitFor(() => expect(frame().querySelector('#set-syslog_host')).toHaveValue('logs.example.com'))
  })
})
