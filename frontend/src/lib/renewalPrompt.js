import { isNoExpiry, maxDurationSeconds } from './expiry'
import { formatDate } from './utils'

// Bounds the renew route enforces (backend utils/validity.py): no ceiling of ten years (#497),
// a duration ends before 9999-12-31T23:59:59Z
export const RENEW_MAX_DAYS = Math.floor(maxDurationSeconds() / 86400)

const DAY_MS = 86400000

export function originalDurationDays(cert) {
  if (isNoExpiry(cert?.valid_to)) return null
  const from = Date.parse(cert?.valid_from)
  const to = Date.parse(cert?.valid_to)
  if (!Number.isFinite(from) || !Number.isFinite(to) || to <= from) return null
  return Math.floor((to - from) / DAY_MS)
}

// notBefore is backdated by 15 minutes at issuance (backend CERT_NOT_BEFORE_SKEW)
const BACKDATE_SECONDS = 900
const MIN_SECONDS = 60

/** The day count *seconds* is to the second, else 0 (backend renewal._whole_days). */
function wholeDays(seconds) {
  const days = Math.floor(seconds / 86400)
  const rest = seconds - days * 86400
  if (rest <= 1) return days
  return rest >= 86399 ? days + 1 : 0
}

/**
 * The duration a renewal keeps when none is sent, as the server computes it (#477): whole days
 * when the span, with or without the backdating, is whole days, else its own seconds less the
 * backdating (60 at least); null without dates.
 */
export function originalDurationSeconds(cert) {
  if (isNoExpiry(cert?.valid_to)) return null  // renewed without expiry when none is sent
  const from = Date.parse(cert?.valid_from)
  const to = Date.parse(cert?.valid_to)
  if (!Number.isFinite(from) || !Number.isFinite(to) || to <= from) return null
  const span = Math.floor((to - from) / 1000)
  const net = span - BACKDATE_SECONDS
  const days = wholeDays(span) || (net > 0 ? wholeDays(net) : 0)
  if (days) return days * 86400
  return Math.max(MIN_SECONDS, net)
}

/** The one renewal without the renewal form: a Microsoft CA keeps the names and sets its own duration. */
export const confirmMscaRenewal = (cert, { showConfirm, t }) => showConfirm(
  `${t('certificates.confirmRenewMsca')} ${t('previousVersions.mscaKept', { date: formatDate(cert?.valid_to) })}`, {
  title: t('certificates.issueForm.titleRenew', { name: cert?.common_name || cert?.cn || '' }),
  confirmText: t('certificates.issueForm.renewAction'),
  variant: 'primary',
})
