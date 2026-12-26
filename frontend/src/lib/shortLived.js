/**
 * Short-lived certificates (#477): a validity period of 7 days at most, notBefore to notAfter
 * inclusive (CA/Browser Forum BR 1.6.1), the backend's SHORT_LIVED_MAX_SECONDS. Such a
 * certificate is « expiring » only in the last third of its life, not all its life long.
 */
import { serverMs } from './serverTime'
import { isNoExpiry } from './expiry'
import { formatDate } from './utils'

export const SHORT_LIVED_MAX_SECONDS = 7 * 86400

const msOf = (date) => {
  if (date === null || date === undefined || date === '') return null
  const ms = serverMs(date)
  return Number.isNaN(ms) ? null : ms
}

/** The validity period in seconds, notAfter included (RFC 5280 4.1.2.5); null without both dates. */
export function lifetimeSeconds(cert) {
  const from = msOf(cert?.valid_from)
  const to = msOf(cert?.valid_to)
  if (from === null || to === null || to < from || isNoExpiry(to)) return null
  return Math.floor((to - from) / 1000) + 1
}

/** Whether the certificate's validity period is 7 days or less. */
export function isShortLived(cert) {
  const life = lifetimeSeconds(cert)
  return life !== null && life <= SHORT_LIVED_MAX_SECONDS
}

/** Whether a short-lived certificate is in the last third of its life, not yet expired. */
export function inLastThird(cert, now = Date.now()) {
  const from = msOf(cert?.valid_from)
  const to = msOf(cert?.valid_to)
  if (from === null || to === null) return false
  const left = to - new Date(now).getTime()
  return left > 0 && left <= (to - from) / 3
}

/** When a short-lived certificate enters its last third, from which it reads as to renew; null for any other. */
export function renewalWindowStart(cert) {
  if (!isShortLived(cert)) return null
  const to = msOf(cert.valid_to)
  return new Date(to - (to - msOf(cert.valid_from)) / 3)
}

/** The status a list shows: a short-lived certificate the server calls expiring stays valid until its last third. */
export function shortLivedStatus(cert, now = Date.now()) {
  if (cert?.status === 'expiring' && isShortLived(cert) && !inLastThird(cert, now)) return 'valid'
  return cert?.status
}

/** What the chip stands for, in a sentence or two: the inspector writes it out. */
export function shortLivedRule(item, t) {
  const from = renewalWindowStart(item)
  return [
    from && t('certificates.shortLived.rule', { date: formatDate(from.toISOString(), { time: true }) }),
    item?.no_rev_avail === true && t('certificates.shortLived.noRevocation'),
  ].filter(Boolean).join(' ')
}
