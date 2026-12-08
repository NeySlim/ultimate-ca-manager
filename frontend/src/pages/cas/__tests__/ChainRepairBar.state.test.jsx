/**
 * ChainRepairBar states (#475): never run, run over no authority, running, and the share of
 * linked authorities in the reader's notation. A total of zero is never shown as 100 %.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

vi.mock('../../../lib/utils', () => ({ cn: (...a) => a.filter(Boolean).join(' ') }))

import { ChainRepairBar } from '../ChainRepairBar'

const t = (key, vars) => (vars ? `${key}:${JSON.stringify(vars)}` : key)
const bar = (data, props = {}) => (
  <ChainRepairBar data={{ task: {}, ...data }} running={false} onRun={() => {}} canRunRepair t={t} locale="en" {...props} />
)

describe('ChainRepairBar states', () => {
  it('says the repair never ran before its first run, with no bar and no counts', () => {
    render(bar({ stats: null, stats_at: null }))
    expect(screen.getByText('cas.repair.neverRun')).toBeInTheDocument()
    expect(screen.queryByRole('progressbar')).toBeNull()
    expect(screen.queryByText(/cas\.repair\.counts/)).toBeNull()
    expect(screen.getByTestId('chain-repair').textContent).not.toMatch(/100/)
  })

  it('shows no bar and no 100 % when the run found no authority', () => {
    render(bar({ stats: { total_cas: 0, total_certs: 0, orphan_cas: 0 }, stats_at: '2026-12-08T07:00:00Z' }))
    expect(screen.queryByRole('progressbar')).toBeNull()
    expect(screen.getByText(/cas\.repair\.counts/)).toBeInTheDocument()
    expect(screen.getByTestId('chain-repair').textContent).not.toMatch(/100/)
  })

  it('shows the linked share of the authorities the last run counted', () => {
    render(bar({ stats: { total_cas: 4, total_certs: 9, orphan_cas: 1 }, stats_at: '2026-12-08T07:00:00Z' }))
    const progress = screen.getByRole('progressbar')
    expect(progress).toHaveAttribute('aria-valuenow', '75')
    expect(screen.getByText('75%')).toBeInTheDocument()
    expect(screen.getByText(/cas\.repair\.counts/).textContent)
      .toBe(t('cas.repair.counts', { cas: t('cas.repair.casCount', { count: 4 }), certs: t('cas.repair.certsCount', { count: 9 }) }))
    expect(screen.getByText('cas.repair.orphans:{"count":1}')).toBeInTheDocument()
  })

  it('never rounds a remaining orphan up to 100 %', () => {
    render(bar({ stats: { total_cas: 400, total_certs: 0, orphan_cas: 1 }, stats_at: '2026-12-08T07:00:00Z' }))
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '99')
    expect(screen.getByText('99%')).toBeInTheDocument()
  })

  it('writes the share in the reader\'s notation', () => {
    render(bar({ stats: { total_cas: 4, total_certs: 9, orphan_cas: 1 }, stats_at: '2026-12-08T07:00:00Z' }, { locale: 'fr' }))
    // French puts a no-break space before the sign: the figure never wraps away from it
    expect(screen.getByTestId('chain-repair').querySelector('.ca-repair-pct').textContent).toBe('75\u00a0%')
  })

  it('says a run is going on and keeps Run now unavailable meanwhile', () => {
    render(bar({ stats: { total_cas: 4, total_certs: 9, orphan_cas: 0 }, stats_at: '2026-12-08T07:00:00Z' }, { running: true }))
    expect(screen.getByRole('status')).toHaveTextContent('cas.repair.running')
    expect(screen.getByRole('button', { name: 'dashboard.chainRepairRun' })).toBeDisabled()
  })

  it('says the last run failed, with the reason, beside the counts of the run before', () => {
    render(bar({ stats: { total_cas: 4, total_certs: 9, orphan_cas: 0 }, stats_at: '2026-12-08T07:00:00Z', error: 'OperationalError: boom' }))
    expect(screen.getByRole('alert')).toHaveTextContent('cas.repair.lastRunFailed')
    expect(screen.getByRole('alert')).toHaveTextContent('OperationalError: boom')
    expect(screen.getByRole('progressbar')).toBeInTheDocument()
    expect(screen.getByTestId('chain-repair')).toHaveClass('warn')
  })

  it('says nothing of a failure while a run is going', () => {
    render(bar({ stats: null, error: 'OperationalError: boom' }, { running: true }))
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.getByRole('status')).toHaveTextContent('cas.repair.running')
  })
})
