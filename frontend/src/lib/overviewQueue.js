/** Work queue of the overview: the filter groups, and what only needs watching. */

import { causeOf } from './revocationPublication'

/** The filter chips: every kind of the queue belongs to one group. */
export const QUEUE_GROUPS = {
  renew: ['manual_renewal_due', 'client_renewal_overdue', 'auto_renewal_blocked', 'auto_renewal_failed', 'renewal_declined'],
  acme: ['acme_order_failed', 'acme_client_renewal_failed', 'acme_client_order_failed'],
  request: ['approval_pending', 'scep_request_pending', 'key_recovery_pending'],
  crl: ['revocation_unpublished', 'crl_due', 'crl_missing', 'crl_refused'],
  ca: ['hsm_provider_suspended', 'hsm_provider_failing', 'ca_expiring', 'truststore_expiring'],
  deploy: ['deploy_failed', 'crl_deploy_failed', 'deploy_binding_left_behind', 'https_binding_left_behind'],
  mail: ['alert_email_failing'],
}
export const GROUP_OF = Object.fromEntries(
  Object.entries(QUEUE_GROUPS).flatMap(([group, kinds]) => kinds.map((kind) => [kind, group])))

// Nothing to do today: the client renews on its own, or the expiry is still far
export const WATCH_KINDS = ['client_renewal_overdue', 'ca_expiring', 'truststore_expiring']
/** Kinds whose date is when it happened, not a deadline. */
export const SINCE_KINDS = ['acme_order_failed', 'acme_client_renewal_failed', 'acme_client_order_failed', 'scep_request_pending',
  'key_recovery_pending', 'revocation_unpublished', 'hsm_provider_suspended', 'hsm_provider_failing', 'deploy_failed', 'crl_deploy_failed']

/** Kinds the server dates with the time of the request: there is no deadline to show. */
export const UNDATED_KINDS = ['crl_missing', 'crl_refused', 'alert_email_failing']

// The right that settles a row of each kind, as the routes behind its action ask it
const RIGHT_OF = {
  acme_order_failed: 'write:acme', acme_client_renewal_failed: 'write:acme',
  approval_pending: 'write:approvals', scep_request_pending: 'write:scep', key_recovery_pending: 'admin:key_recovery',
  revocation_unpublished: 'write:crl', crl_due: 'write:crl', crl_missing: 'write:crl', crl_refused: 'write:crl',
  hsm_provider_suspended: 'write:hsm', hsm_provider_failing: 'write:hsm',
  ca_expiring: 'write:cas', truststore_expiring: 'write:truststore',
  manual_renewal_due: 'write:certificates', client_renewal_overdue: 'write:certificates',
  auto_renewal_blocked: 'write:certificates', renewal_declined: 'write:certificates',
  deploy_binding_left_behind: 'write:deploy', https_binding_left_behind: 'admin:system',
  auto_renewal_failed: 'write:certificates', acme_client_order_failed: 'write:acme',
  deploy_failed: 'write:deploy', crl_deploy_failed: 'write:deploy', alert_email_failing: 'write:settings',
}

/** Whether this account can act on a kind of row (a right held on some CAs counts: the server judges the object). */
export const actsOn = (can) => (kind) => !RIGHT_OF[kind] || (can.canAny ? can.canAny(RIGHT_OF[kind]) : can.hasPermission(RIGHT_OF[kind]))

/** An account that can act on nothing has rows to watch, not tasks. */
export const onlyWatches = (acts) => !Object.keys(RIGHT_OF).some(acts)

/** Why a row is there: what the server recorded of a failure, after the servers it did not reach; else the sentence of its kind. */
export function queueCause(item, t) {
  // This kind names its cause by a code, not by the text of an error
  if (item.kind === 'revocation_unpublished') {
    return t('overview.cause.revocation_unpublished', { count: item.count || 1, cause: causeOf(item.cause, t).cause })
  }
  const key = item.kind === 'alert_email_failing' && item.reason !== 'refused' ? `${item.kind}_${item.reason}` : item.kind
  const said = item.cause || t(`overview.cause.${key}`, { defaultValue: '' })
  return item.targets?.length ? t('table.filterChip', { label: item.targets.join(', '), value: said }) : said
}

const anyone = () => true

/** To watch: what the account cannot act on (its own approval request included), or what needs no action today (never a critical row). */
export const isWatch = (item, acts = anyone) => !acts(item.kind) || item.decidable === false || (WATCH_KINDS.includes(item.kind) && item.tier !== 'critical')

/** Rows of `kind` to act on in the whole queue: of the kinds only watched, the critical ones (loaded first). */
export function toAct(data, kind, acts = anyone) {
  if (!acts(kind)) return 0
  if (kind === 'approval_pending' && data?.decidable != null) return Number(data.decidable) || 0
  if (WATCH_KINDS.includes(kind)) return (data?.items || []).filter((i) => i.kind === kind && i.tier === 'critical').length
  return Number(data?.counts?.[kind]) || 0
}

/** The one split of the queue every figure reads: rows to act on, and rows to watch. */
export function queueSplit(data, acts = anyone) {
  const total = typeof data?.total === 'number' ? data.total : null
  const act = Object.keys(data?.counts || {}).reduce((sum, kind) => sum + toAct(data, kind, acts), 0)
  return { total, act: total === null ? null : act, watch: Math.max(0, (total ?? 0) - act) }
}

export const DAY_MS = 86400000
// The countdown bar measures what is left of the last 30 days before a deadline still to come
export const COUNTDOWN_DAYS = 30

/** Share of the countdown left (1 a month ahead or more, 0 at the deadline); null once it is past. */
export function countdownShare(at, now = Date.now()) {
  if (!Number.isFinite(at) || at <= now) return null
  return Math.min(1, (at - now) / (COUNTDOWN_DAYS * DAY_MS))
}

