import { daysRemaining } from './utils'
import { serverMs } from './serverTime'

/**
 * Without expiry (#497): the notAfter 99991231235959Z of RFC 5280 §4.1.2.5, and the all-1s
 * valid_before of an SSH certificate, which the server stores and sends as that instant.
 * One helper reads it for every screen: « No expiry », never a date in year 9999.
 */
export const NO_EXPIRY_ISO = '9999-12-31T23:59:59Z'
const NO_EXPIRY_MS = Date.UTC(9999, 11, 31, 23, 59, 59)
/** The last end date a finite certificate may be given in a date field: 9999-12-31 means no expiry. */
export const LAST_FINITE_DATE = '9999-12-30'

/** Whether a date (server text, Date or milliseconds) is the no-expiry instant or past it. */
export function isNoExpiry(value) {
  if (value === null || value === undefined || value === '') return false
  // A date without its time (a date input, a split ISO text) names the no-expiry day
  if (typeof value === 'string' && value.trim() === '9999-12-31') return true
  const ms = typeof value === 'number' ? value : value instanceof Date ? value.getTime() : serverMs(value)
  return Number.isFinite(ms) && ms >= NO_EXPIRY_MS
}

/** Whole seconds a finite duration may last from *now*: it ends before the no-expiry instant. */
export const maxDurationSeconds = (now = Date.now()) => Math.floor((NO_EXPIRY_MS - new Date(now).getTime()) / 1000) - 1

/** « No expiry » for the no-expiry instant, else *format*(value). */
export const expiryText = (value, t, format) => (isNoExpiry(value) ? t('common.noExpiry') : format(value))

/**
 * What a `days_remaining` value means.
 *
 * The server publishes a signed number of days, or `null` when the row has
 * no expiry date at all (see backend/utils/days_remaining.py). Every badge,
 * colour and threshold in the product was deciding that for itself, and they
 * had drifted: the certificate detail panel called `<= 0` expired while the
 * CSR page called `< 0` expired, and the CSR page additionally ran
 * `cert.days_remaining || 0`, which turned a missing expiry date into a
 * confident "0 days left".
 *
 * contracts/days_remaining_contract.json is the shared table, and
 * backend/tests/test_days_remaining_contract.py holds the server to the
 * other half of it.
 */

/** Days inside which a certificate counts as expiring (backend EXPIRY_WINDOW_DAYS). */
export const EXPIRY_WINDOW_DAYS = 30

/**
 * @param {number|null|undefined} daysRemaining
 * @param {number} [windowDays] days inside which an entry is expiring
 * @returns {'none'|'expired'|'expiring'|'valid'}
 */
export function expiryBucket(daysRemaining, windowDays = EXPIRY_WINDOW_DAYS) {
  if (daysRemaining === null || daysRemaining === undefined) return 'none'
  const days = Number(daysRemaining)
  if (!Number.isFinite(days)) return 'none'
  if (days <= 0) return 'expired'
  if (days <= windowDays) return 'expiring'
  return 'valid'
}

/** Whether the row carries an expiry date the UI can talk about at all. */
export function hasExpiry(daysRemaining) {
  return expiryBucket(daysRemaining) !== 'none'
}

/** Badge variant for a bucket, the one mapping the pages shared by eye. */
export function expiryVariant(daysRemaining) {
  switch (expiryBucket(daysRemaining)) {
    case 'expired':
      return 'danger'
    case 'expiring':
      return 'warning'
    case 'valid':
      return 'success'
    default:
      return 'secondary'
  }
}

/** Whole days since expiry, for the "expired N days ago" wording. */
export function daysSinceExpiry(daysRemaining) {
  return expiryBucket(daysRemaining) === 'expired'
    ? Math.abs(Number(daysRemaining))
    : 0
}

/** Days ahead the trust store page and its export filter call an entry expiring. */
export const TRUST_STORE_EXPIRY_WINDOW_DAYS = 90

/**
 * The trust store page's state for an entry's `not_after`, on the shared
 * rounding (lib/utils daysRemaining); an entry with no date lists as valid.
 */
export function trustStoreExpiryStatus(notAfter) {
  const bucket = expiryBucket(daysRemaining(notAfter), TRUST_STORE_EXPIRY_WINDOW_DAYS)
  return bucket === 'none' ? 'valid' : bucket
}
