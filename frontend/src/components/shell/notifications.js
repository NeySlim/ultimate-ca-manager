/**
 * Bell items, derived from what the API returns: the work queue (critical items and approvals
 * the account can settle; needs read:dashboard) and notable journal events (needs read:audit).
 * A source the user has no right on is not asked and shows nothing, not an error.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { overviewService } from '../../services/overview.service'
import { actsOn } from '../../lib/overviewQueue'
import auditService from '../../services/audit.service'
import { useWebSocket } from '../../hooks/useWebSocket'
import { getPreferences, subscribePreferences, persistPreference } from '../../stores/userPreferencesStore'

export const BELL_KINDS = ['acme_order_failed', 'acme_client_renewal_failed', 'approval_pending', 'revocation_unpublished', 'crl_due',
  'crl_missing', 'crl_refused', 'manual_renewal_due', 'auto_renewal_blocked', 'ca_expiring', 'deploy_binding_left_behind',
  'https_binding_left_behind', 'truststore_expiring', 'hsm_provider_suspended', 'hsm_provider_failing',
  'auto_renewal_failed', 'acme_client_order_failed', 'deploy_failed', 'crl_deploy_failed', 'alert_email_failing']
// Told whatever their tier: alerts that reach nobody are not told anywhere else
const ANY_TIER = ['approval_pending', 'alert_email_failing']
// A new failure of the same object is a new line to read
const keyId = (i) => (i.kind === 'alert_email_failing' ? `${i.reason}:${i.label}` : /deploy_failed$/.test(i.kind) ? `${i.id}:${i.due_at}` : i.id)
// Journal events worth a notification: a revoked session, a failed backup or restore.
// Failures are asked for on their own so successful runs cannot push them out of the page.
export const SESSION_ACTIONS = ['session_revoke', 'session_revoke_all']
export const FAILURE_ACTIONS = ['system_backup', 'system_restore']
const MAX_MARKS = 200
const FAILURES_SHOWN = 20
const FAILURE_PAGE = 50
const MAX_FAILURE_PAGES = 5
const REFRESH_DELAY_MS = 1500

const keyOf = (prefix, id) => `${prefix}:${id}`.replace(/[^A-Za-z0-9_.:-]/g, '_').slice(0, 120)

export function queueItems(data, acts = () => true) {
  const rows = Array.isArray(data?.items) ? data.items : []
  return rows
    .filter(i => i && BELL_KINDS.includes(i.kind) && acts(i.kind) && (i.tier === 'critical' || ANY_TIER.includes(i.kind)))
    .map(i => ({
      key: keyOf(i.kind, keyId(i)), source: 'queue', kind: i.kind, tier: i.tier, id: i.id, title: i.label || '', canPublish: i.can_publish !== false,
      request: i.request || null, cause: i.cause, count: i.count, targets: i.targets, reason: i.reason, deliveries: i.deliveries,
      at: i.kind === 'alert_email_failing' ? null : i.request?.created_at || i.due_at || null, href: typeof i.href_hint === 'string' && i.href_hint.startsWith('/') ? i.href_hint : null,
    }))
}

// A restore refused before the archive was read is not a failed restore: the backend
// marks it (services/backup/restore_completion.py); older rows carry their fixed phrase.
export const REQUEST_REFUSED = 'Restore request refused: '
const LEGACY_REFUSAL = /^Restore refused: (no file|password missing|unknown mode|mode not allowed|invalid file name|file too large|a backend (switch|migration)|a backup or|not allowed in FIPS mode)/
const requestRefused = (details = '') => details.startsWith(REQUEST_REFUSED) || LEGACY_REFUSAL.test(details)

export function auditItems(rows) {
  return (Array.isArray(rows) ? rows : [])
    .filter(e => e && (e.action.startsWith('session_') || e.success === false)
      && !(e.action === 'system_restore' && requestRefused(e.details || '')))
    .map(e => ({
      key: keyOf('audit', e.id), source: 'audit', kind: e.action, tier: e.success === false ? 'critical' : 'warning',
      title: e.resource_name || e.username || '', detail: typeof e.details === 'string' ? e.details : '', at: e.timestamp || null,
      href: `/audit`,
    }))
}

// Refused requests are dropped after the query, so pages are read until enough real failures remain
async function failedRuns() {
  const kept = []
  for (let page = 1; page <= MAX_FAILURE_PAGES && kept.length < FAILURES_SHOWN; page++) {
    const res = await auditService.getLogs({ action: FAILURE_ACTIONS, success: false, per_page: FAILURE_PAGE, page })
    const rows = res?.data ?? res
    kept.push(...auditItems(rows))
    if (!Array.isArray(rows) || rows.length < FAILURE_PAGE) break
  }
  return kept.slice(0, FAILURES_SHOWN)
}

function useReadMarks() {
  const [marks, setMarks] = useState(() => getPreferences().notifications_read || [])
  useEffect(() => subscribePreferences(p => setMarks(Array.isArray(p.notifications_read) ? p.notifications_read : [])), [])
  return marks
}

export function useNotifications(can) {
  const canQueue = !!can?.hasPermission?.('read:dashboard')
  const canAudit = !!can?.hasPermission?.('read:audit')
  const { lastEvent } = useWebSocket()
  const [parts, setParts] = useState({ queue: [], audit: [], failures: [] })
  const marks = useReadMarks()
  const alive = useRef(true)
  const rights = useRef(can)
  rights.current = can

  const refresh = useCallback(async (opening) => {
    const [q, a, f] = await Promise.allSettled([
      canQueue ? overviewService.getQueue(undefined, { reuse: opening === true }) : Promise.resolve(null),
      canAudit ? auditService.getLogs({ action: SESSION_ACTIONS, per_page: 20 }) : Promise.resolve(null),
      canAudit ? failedRuns() : Promise.resolve(null),
    ])
    if (!alive.current) return
    // A transient failure keeps what was shown; a refused call (rights changed) empties the source
    const next = (res, prev, make) => {
      if (res.status === 'fulfilled') return res.value ? make(res.value) : []
      const status = res.reason?.status
      return status === 401 || status === 403 ? [] : prev
    }
    setParts(p => ({
      queue: next(q, p.queue, v => queueItems(v.data ?? v, actsOn(rights.current))),
      audit: next(a, p.audit, v => auditItems(v.data ?? v)),
      failures: next(f, p.failures, v => v),
    }))
  }, [canQueue, canAudit])

  useEffect(() => {
    alive.current = true
    // The first read joins the one the side menu and the overview make as the page opens
    refresh(true)
    return () => { alive.current = false }
  }, [refresh])

  // Real-time events refresh the list once the burst has passed
  useEffect(() => {
    if (!lastEvent) return undefined
    const timer = setTimeout(() => refresh(), REFRESH_DELAY_MS)
    return () => clearTimeout(timer)
  }, [lastEvent, refresh])

  // Newest first across the sources (the panel groups them by day), undated items last
  const items = [...parts.queue, ...parts.audit, ...parts.failures]
    .sort((x, y) => (Date.parse(y.at) || 0) - (Date.parse(x.at) || 0))
    .filter((item, i, all) => all.findIndex(o => o.key === item.key) === i)
    .map(item => ({ ...item, unread: !marks.includes(item.key) }))
  const unread = items.filter(i => i.unread).length

  // Marks of items that left their source are dropped, and the list stays bounded
  const writeMarks = (keys) => {
    const present = new Set(items.map(i => i.key))
    persistPreference('notifications_read', keys.filter(k => present.has(k)).slice(-MAX_MARKS))
  }
  const markRead = (key) => { if (!marks.includes(key)) writeMarks([...marks, key]) }
  const markAllRead = () => writeMarks([...new Set([...marks, ...items.map(i => i.key)])])

  return { items, unread, refresh, markRead, markAllRead }
}
