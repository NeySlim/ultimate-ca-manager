/**
 * Figures strip: under the four figures, the pending signing requests, the revoked certificates
 * and the SSH certificates of GET /dashboard/stats, each leading to its list.
 */
import { cloneElement } from 'react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { apiContract } from '../../../test/apiContract'

vi.mock('react-i18next', () => ({
  // The real Trans puts the count in the first component and the words after it
  Trans: ({ i18nKey, count, components }) => <>{components?.[0] ? cloneElement(components[0], {}, count) : null} {i18nKey}</>,
  useTranslation: () => ({ t: (k, o) => (o && Object.keys(o).length > 0 ? `${k}:${Object.values(o).join(',')}` : k) }),
}))
const api = vi.hoisted(() => ({ getDashStats: vi.fn(), never: vi.fn(() => new Promise(() => {})), can: vi.fn(() => true) }))
vi.mock('../../../services', () => ({
  dashboardService: { getStats: api.getDashStats },
  overviewService: { getQueue: api.never, getHealth: api.never, getIssuance: api.never, getExpirations: api.never },
}))
vi.mock('../../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ connectionState: 'connected' }),
  ConnectionState: { CONNECTED: 'connected', DISCONNECTED: 'disconnected', CONNECTING: 'connecting', ERROR: 'error' },
}))
vi.mock('../../../hooks/usePermission', () => ({ usePermission: () => ({ hasPermission: api.can }) }))

import { MetricStrip } from '..'

const more = (id) => document.querySelector(`.metric-more [data-metric="${id}"]`)

beforeEach(() => {
  vi.clearAllMocks()
  api.can.mockImplementation(() => true)
  const stats = apiContract('dashboard_stats')
  Object.assign(stats, { pending_csrs: 3, revoked: 12, ssh_certificates: 5 })
  api.getDashStats.mockResolvedValue({ data: stats })
})

describe('figures strip: the three counts under the figures', () => {
  it('counts the pending requests, the revoked and the SSH certificates, each a link to its list', async () => {
    render(<MemoryRouter><MetricStrip /></MemoryRouter>)
    await waitFor(() => expect(more('pending_csrs')).not.toBeNull())
    expect(more('pending_csrs').textContent).toBe('3 overview.metrics.more.pendingCsrs')
    expect(more('pending_csrs').getAttribute('href')).toBe('/csrs?tab=pending')
    expect(more('revoked').textContent).toBe('12 overview.metrics.more.revoked')
    expect(more('revoked').getAttribute('href')).toBe('/certificates?status=revoked')
    expect(more('ssh_certificates').textContent).toBe('5 overview.metrics.more.sshCertificates')
    expect(more('ssh_certificates').getAttribute('href')).toBe('/ssh/certificates')
  })

  it('leaves the SSH count without a link for an account that may not read the SSH certificates', async () => {
    api.can.mockImplementation((p) => p !== 'read:ssh')
    render(<MemoryRouter><MetricStrip /></MemoryRouter>)
    await waitFor(() => expect(more('ssh_certificates')).not.toBeNull())
    expect(more('ssh_certificates').getAttribute('href')).toBeNull()
    expect(more('revoked').getAttribute('href')).toBe('/certificates?status=revoked')
  })

  it('leaves each count without a link for an account that may not read its list', async () => {
    api.can.mockImplementation((p) => !['read:csrs', 'read:certificates'].includes(p))
    render(<MemoryRouter><MetricStrip /></MemoryRouter>)
    await waitFor(() => expect(more('pending_csrs')).not.toBeNull())
    expect(more('pending_csrs').textContent).toBe('3 overview.metrics.more.pendingCsrs')
    expect(more('pending_csrs').getAttribute('href')).toBeNull()
    expect(more('revoked').getAttribute('href')).toBeNull()
    expect(more('ssh_certificates').getAttribute('href')).toBe('/ssh/certificates')
  })
})
