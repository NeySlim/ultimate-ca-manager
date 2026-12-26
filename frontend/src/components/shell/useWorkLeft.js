/**
 * What the side menu counts and reports, each part read only for an account that may act on it or follow it:
 * the approvals it may decide itself, the certificates left to renew by hand (the overview's queue) and the
 * background jobs running (backup and restore for admin:system, the audit chain check for read:audit).
 * Read again on a data change and once a minute; with nothing readable, nothing is asked. A count not read
 * yet, or that failed, stays null.
 */
import { useEffect, useState } from 'react'
import { approvalsService } from '../../services/approvals.service'
import { overviewService } from '../../services/overview.service'
import jobsService from '../../services/jobs.service'

export const WORK_POLL_MS = 60000
// Changes come in bursts, one per kind of object: one reading for them all
const BURST_MS = 200
const unwrap = (res) => res?.data ?? res

export function useWorkLeft(can) {
  const has = (p) => !!can?.hasPermission?.(p)
  const any = (p) => (can?.canAny ? can.canAny(p) : has(p))
  const approvals = any('read:approvals') && any('write:approvals')
  const renewals = has('read:dashboard') && any('write:certificates')
  const jobs = has('admin:system') || has('read:audit')
  const [state, setState] = useState({ approvals: null, renewals: null, jobs: [] })

  useEffect(() => {
    if (!approvals && !renewals && !jobs) return undefined
    let alive = true
    const set = (patch) => { if (alive) setState((s) => ({ ...s, ...patch })) }
    // The first read joins one the page opening alongside has started; the later ones read afresh
    const load = (opening) => {
      if (approvals) {
        approvalsService.getStats()
          .then((res) => { const n = Number(unwrap(res)?.decidable); if (Number.isFinite(n)) set({ approvals: n }) })
          .catch(() => {})
      }
      if (renewals) {
        overviewService.getQueue(undefined, { reuse: opening === true })
          .then((res) => { const { counts } = unwrap(res) || {}; if (counts) set({ renewals: Number(counts.manual_renewal_due) || 0 }) })
          .catch(() => {})
      }
      if (jobs) {
        jobsService.list({ state: 'active', limit: 10 })
          .then((res) => { const list = unwrap(res); if (Array.isArray(list)) set({ jobs: list }) })
          .catch(() => {})
      }
    }
    load(true)
    const refresh = () => load(false)
    const timer = setInterval(refresh, WORK_POLL_MS)
    let burst = null
    const onChange = () => { burst ??= setTimeout(() => { burst = null; refresh() }, BURST_MS) }
    window.addEventListener('ucm:data-changed', onChange)
    return () => { alive = false; clearInterval(timer); clearTimeout(burst); window.removeEventListener('ucm:data-changed', onChange) }
  }, [approvals, renewals, jobs])

  // By module id, the entry each count sits on
  return {
    counts: { approvals: approvals ? state.approvals : null, certificates: renewals ? state.renewals : null },
    jobs: jobs ? state.jobs : [],
  }
}
