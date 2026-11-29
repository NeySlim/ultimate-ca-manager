/** Settings sections that open together and need the same data share one request. */
import { describe, it, expect, vi, beforeAll, beforeEach } from 'vitest'
import { render } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import './pageRenderingSetup.jsx'
import { showSections, revealSection, recordNetwork } from './settingsNetwork'

// The readers mount for an administrator: About's compliance panel, Security, HTTPS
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
const times = (url) => net.asked().filter((u) => u === url).length

describe('Settings page requests', () => {
  // General's service widget, About, then Security and HTTPS (the page reads the kind of install)
  it('asks /system/service/status once with every section in view', async () => {
    showSections('all')
    open('/settings')
    await net.quiet()
    expect(times('/system/service/status')).toBe(1)
  })

  // Security (the trusted CA of mTLS) and XCEP/WSTEP open together once General has answered
  it('asks /cas once with every section in view', async () => {
    showSections('all')
    open('/settings')
    await net.quiet()
    expect(times('/cas')).toBe(1)
  })

  // Security scrolled to just after XCEP/WSTEP opened takes its CA list instead of asking again
  it('asks /cas once when Security is scrolled to after XCEP/WSTEP', async () => {
    showSections(['xcepWstep'])
    open('/settings?tab=xcepWstep')
    await net.quiet()
    expect(times('/cas')).toBe(1)
    await revealSection('security')
    await net.quiet()
    expect(times('/cas')).toBe(1)
  })

  // General's service widget opening just after About (scrolled to) takes About's answer instead of asking again
  it('asks /system/service/status once when General is scrolled to after About', async () => {
    showSections(['about'])
    open('/settings?tab=about')
    await net.quiet()
    expect(times('/system/service/status')).toBe(1)
    await revealSection('general')
    await net.quiet()
    expect(times('/system/service/status')).toBe(1)
  })

  // The page's settings and About's compliance panel open together
  it('asks /settings/general once with About open', async () => {
    showSections(['about'])
    open('/settings?tab=about')
    await net.quiet()
    expect(times('/settings/general')).toBe(1)
  })
})
