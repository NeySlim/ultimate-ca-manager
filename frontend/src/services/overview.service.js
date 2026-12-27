/**
 * Overview aggregates (GET /dashboard/queue, health, compliance, issuance, expirations, revocation).
 */
import { apiClient, buildQueryString } from './apiClient'
import { WATCH_KINDS } from '../lib/overviewQueue'
import { peekRead, sharedRequest } from '../lib/sharedRequest'

// A card opening just after the shell read the queue takes that answer instead of asking again
const QUEUE_REUSE_MS = 3000

const key = (item) => `${item.kind}-${item.id}`

const queueUrl = (limit) => `/dashboard/queue${buildQueryString({ limit })}`
const watchUrl = (limit) => `/dashboard/queue${buildQueryString({ limit, kind: WATCH_KINDS })}`

// True when the first answer leaves out rows only to watch that its counts name
function missesWatch(res) {
  const data = res?.data
  const items = Array.isArray(data?.items) ? data.items : null
  if (!items || typeof data.total !== 'number' || items.length >= data.total) return false
  const counted = WATCH_KINDS.reduce((sum, kind) => sum + (Number(data.counts?.[kind]) || 0), 0)
  return counted > items.filter((i) => WATCH_KINDS.includes(i.kind)).length
}

function withWatch(res, watch) {
  const items = res.data.items
  const listed = new Set(items.map(key))
  const more = (Array.isArray(watch?.data?.items) ? watch.data.items : []).filter((i) => !listed.has(key(i)))
  return { ...res, data: { ...res.data, items: [...items, ...more] } }
}

async function readQueue(limit) {
  const res = await apiClient.get(queueUrl(limit))
  if (!missesWatch(res)) return res
  return withWatch(res, await apiClient.get(watchUrl(limit)))
}

const urls = {
  health: (days) => `/dashboard/health${buildQueryString({ days })}`,
  compliance: () => '/dashboard/compliance',
  issuance: (days) => `/dashboard/issuance${buildQueryString({ days })}`,
  expirations: (days) => `/dashboard/expirations${buildQueryString({ days })}`,
  revocation: (limit) => `/dashboard/revocation${buildQueryString({ limit })}`,
}

export const overviewService = {
  /**
   * The queue, critical first then by due date, at most `limit` rows; past the limit the interventions fill it, so the
   * rows only to watch that its counts name are asked apart and added after them.
   */
  getQueue(limit = 100, { reuse = false } = {}) {
    return sharedRequest(`dashboard/queue:${limit}`, () => readQueue(limit), { reuseMs: reuse ? QUEUE_REUSE_MS : 0 })
  },
  /** The rows of these kinds alone, in the order of the queue: a type whose rows are past the limit of the whole. */
  getQueueOf(kinds, limit = 100) {
    return apiClient.get(`/dashboard/queue${buildQueryString({ limit, kind: kinds })}`)
  },
  /** The queue as the tab last read it, both parts when it needed two, or undefined. */
  peekQueue(limit = 100) {
    const res = peekRead(queueUrl(limit))
    if (!res || !missesWatch(res)) return res
    const watch = peekRead(watchUrl(limit))
    return watch ? withWatch(res, watch) : undefined
  },
  getHealth(days = 7) {
    return apiClient.get(urls.health(days))
  },
  peekHealth(days = 7) {
    return peekRead(urls.health(days))
  },
  getCompliance() {
    return apiClient.get(urls.compliance())
  },
  peekCompliance() {
    return peekRead(urls.compliance())
  },
  getIssuance(days = 30) {
    return apiClient.get(urls.issuance(days))
  },
  peekIssuance(days = 30) {
    return peekRead(urls.issuance(days))
  },
  /** Expirations per UTC day from today over `days` (1-365): total, manual, automatic, signers, CAs. */
  getExpirations(days = 90) {
    return apiClient.get(urls.expirations(days))
  },
  peekExpirations(days = 90) {
    return peekRead(urls.expirations(days))
  },
  /** Active CAs by CRL state, and at most `limit` CAs with a distribution point, the ones to publish first. */
  getRevocation(limit = 10) {
    return apiClient.get(urls.revocation(limit))
  },
  peekRevocation(limit = 10) {
    return peekRead(urls.revocation(limit))
  },
  /**
   * The certificate list query for the expirations of the UTC days `from` to `to` included (YYYY-MM-DD), on the
   * population of `filter_hint`: the list counts what the days of /dashboard/expirations count.
   */
  expirationQuery(filterHint, from, to = from) {
    const next = new Date(`${to}T00:00:00Z`)
    next.setUTCDate(next.getUTCDate() + 1)
    return { status: filterHint?.status ?? ['valid', 'expiring'], expires_from: from, expires_to: next.toISOString().slice(0, 10) }
  },
}
