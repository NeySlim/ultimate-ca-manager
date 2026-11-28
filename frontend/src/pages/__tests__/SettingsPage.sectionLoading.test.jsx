/**
 * The Settings page loads a section when it is shown: the section the address names first, then
 * the frames in view, then at idle the frames next to a shown one. A frame never in view and next
 * to none asks nothing.
 */
import { describe, it, expect, vi, beforeAll, beforeEach } from 'vitest'
import { render } from '@testing-library/react'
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
  // The services' own copy of the shared requests (modules were reset): none passes between tests
  dropSharedRequests()
  net = recordNetwork(apiClient)
})

const open = (route) => render(<MemoryRouter initialEntries={[route]}><SettingsPage /></MemoryRouter>)

// What the page reads whatever the section: its settings, the history of saves, a running backup or restore
const PAGE_READS = ['/settings/general', '/settings/email', '/audit/logs', '/system/jobs']

// One read of each section far from General (General, Appearance and Updates excepted)
const FAR_READS = {
  scheduler: '/system/scheduler', database: '/system/database/stats', https: '/system/https/cert-info',
  backup: '/system/backups', security: '/system/security/encryption-status', sso: '/sso/providers',
  ct: '/settings/ct', audit: '/system/audit/syslog', email: '/system/alerts/expiry', webhooks: '/webhooks',
  autoRenewal: '/settings/auto-renewal', deploy: '/deploy/targets', microsoftCA: '/microsoft-cas',
  adConnector: '/ad-connectors', xcepWstep: '/windows-profiles/settings',
}

describe('Settings page: sections loaded when shown', () => {
  it('section out of view: no request', async () => {
    showSections(['general'])
    open('/settings')
    await net.quiet()
    expect(net.asked()).toContain('/settings/public-endpoints')
    const far = Object.entries(FAR_READS).filter(([, url]) => net.asked().includes(url))
    expect(far, `asked for sections out of view: ${far.map(([id]) => id)}`).toEqual([])
  })

  it('opens with at most 15 requests', async () => {
    showSections(['general'])
    open('/settings')
    await net.quiet()
    const asked = net.asked()
    expect(asked.length, asked.join('\n')).toBeLessThanOrEqual(15)
  })

  it('deep link: the named section loads first', async () => {
    // The window shows the named frame and the end of the one above it
    showSections(['webhooks', 'email'])
    open('/settings?tab=webhooks')
    await net.quiet()
    const answered = net.answerIndex('/webhooks')
    expect(answered).toBeGreaterThan(-1)
    const before = net.log.slice(0, answered).filter((e) => e.kind === 'ask').map((e) => e.url)
    expect(before.filter((url) => url !== '/webhooks' && !PAGE_READS.includes(url))).toEqual([])
    // The frame above, in view too, follows once the named one has answered
    expect(net.askIndex('/system/alerts/expiry')).toBeGreaterThan(answered)
  })

  it('preloads the neighbours at idle once the section shown is complete', async () => {
    showSections(['scheduler'])
    open('/settings?tab=scheduler')
    await net.quiet()
    const answered = net.answerIndex('/system/scheduler')
    expect(answered).toBeGreaterThan(-1)
    // Updates above, Database below: asked after the scheduler's answer
    expect(net.askIndex('/system/updates/settings')).toBeGreaterThan(answered)
    expect(net.askIndex('/system/database/stats')).toBeGreaterThan(answered)
    // HTTPS, two frames below, is no neighbour
    expect(net.asked()).not.toContain('/system/https/cert-info')
  })
})
