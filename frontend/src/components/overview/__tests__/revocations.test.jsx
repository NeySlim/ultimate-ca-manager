/** Revocations per day: one column per UTC day of GET /dashboard/certificate-trend, the window's total, the revoked list a link away. */
import { cloneElement } from 'react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, configure } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { apiContract } from '../../../test/apiContract'

vi.mock('react-i18next', () => ({
  // The real Trans puts the count in the first component and the words after it
  Trans: ({ i18nKey, count, components }) => <>{components?.[0] ? cloneElement(components[0], {}, count) : null} {i18nKey}</>,
  useTranslation: () => ({ t: (k, o) => (o && typeof o === 'object' && Object.keys(o).length > 0 ? `${k}:${JSON.stringify(o)}` : k), i18n: { language: 'en' } }),
}))
const api = vi.hoisted(() => ({ getCertificateTrend: vi.fn() }))
vi.mock('../../../services', () => ({ dashboardService: { getCertificateTrend: api.getCertificateTrend } }))
vi.mock('../../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ connectionState: 'connected' }),
  ConnectionState: { CONNECTED: 'connected', DISCONNECTED: 'disconnected', CONNECTING: 'connecting', ERROR: 'error' },
}))
const perms = vi.hoisted(() => ({ list: true }))
vi.mock('../../../hooks/usePermission', () => ({ usePermission: () => ({ hasPermission: (p) => p !== 'read:certificates' || perms.list }) }))

import { RevocationsCard } from '..'

configure({ asyncUtilTimeout: 5000 })

// The server's answer, its revocations set per day: 2, 0, 5 on the last three days
const answer = (revoked) => {
  const body = apiContract('dashboard_certificate_trend')
  body.trend = body.trend.map((d, i) => ({ ...d, revoked: revoked[i] ?? 0 }))
  return { data: body }
}
const col = (date) => document.querySelector(`#card-revocations g[data-day="${date}"]`)

beforeEach(() => {
  perms.list = true
  api.getCertificateTrend.mockReset().mockResolvedValue(answer([0, 0, 0, 0, 2, 0, 5]))
})

describe('revocations per day', () => {
  it('asks 30 days first and draws one column per day, the busiest day labelled, the total in the head', async () => {
    render(<MemoryRouter><RevocationsCard /></MemoryRouter>)
    await screen.findByTestId('revocations-chart')
    expect(api.getCertificateTrend).toHaveBeenCalledWith(30)
    const days = apiContract('dashboard_certificate_trend').trend.map((d) => d.date)
    expect(document.querySelectorAll('#card-revocations g[data-day]')).toHaveLength(days.length)
    expect(col(days[4]).dataset.revoked).toBe('2')
    expect(col(days[5]).querySelector('rect.bar')).toBeNull()
    expect(col(days[6]).querySelector('text.lab').textContent).toBe('5')
    expect(document.querySelector('#card-revocations .fig').textContent).toBe('7')
    expect(document.querySelector('#card-revocations a[href="/certificates?status=revoked"]')).not.toBeNull()
  })

  it('reads another period when one is picked', async () => {
    render(<MemoryRouter><RevocationsCard /></MemoryRouter>)
    await screen.findByTestId('revocations-chart')
    fireEvent.click(document.getElementById('revocations-7'))
    await waitFor(() => expect(api.getCertificateTrend).toHaveBeenLastCalledWith(7))
  })

  it('shows a failed trend as an error, never as a window without revocation', async () => {
    api.getCertificateTrend.mockRejectedValue(Object.assign(new Error('Certificate trend unavailable'), { status: 500 }))
    render(<MemoryRouter><RevocationsCard /></MemoryRouter>)
    expect((await screen.findByRole('alert')).textContent).toContain('overview.state.errorTitle')
    expect(screen.queryByText('overview.revocations.quiet:{"count":30}')).toBeNull()
  })

  it('says a window without revocation in one line', async () => {
    api.getCertificateTrend.mockResolvedValue(answer([]))
    render(<MemoryRouter><RevocationsCard /></MemoryRouter>)
    expect(await screen.findByText('overview.revocations.quiet:{"count":30}')).toBeTruthy()
    expect(screen.queryByTestId('revocations-chart')).toBeNull()
  })

  it('offers no link to the list to an account that may not read certificates', async () => {
    perms.list = false
    render(<MemoryRouter><RevocationsCard /></MemoryRouter>)
    await screen.findByTestId('revocations-chart')
    expect(document.querySelector('#card-revocations a[href="/certificates?status=revoked"]')).toBeNull()
  })
})
