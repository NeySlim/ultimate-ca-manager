import { durationWords } from './duration'
import { isNoExpiry, maxDurationSeconds } from './expiry'

// Bounds the renew route enforces (backend utils/validity.py): no ceiling of ten years (#497),
// a duration ends before 9999-12-31T23:59:59Z
export const RENEW_MIN_DAYS = 1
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

/**
 * Asks how long the renewed certificate lasts. Resolves to null when the user
 * cancels, {} to keep the original duration (left unchanged, it is not sent so
 * the server keeps it exactly), or { validity_days } for a chosen one. A
 * Microsoft CA sets its own durations, and a span not in whole days cannot be
 * asked in days: only a confirmation is asked there.
 */
export async function askRenewal(cert, { showPrompt, showConfirm, showError, t }) {
  if (cert?.source === 'msca') {
    const confirmed = await showConfirm(t('certificates.confirmRenew'), {
      title: t('certificates.renewCertificate'),
      confirmText: t('common.renew'),
      variant: 'primary',
    })
    return confirmed ? {} : null
  }
  // A span that is not whole days (an hour, 36 hours) cannot be asked in days: it is kept as is
  const seconds = originalDurationSeconds(cert)
  if (seconds && seconds % 86400 !== 0) {
    const confirmed = await showConfirm(t('certificates.confirmRenewKeeping', { duration: durationWords(seconds, t) }), {
      title: t('certificates.renewCertificate'),
      confirmText: t('common.renew'),
      variant: 'primary',
    })
    return confirmed ? {} : null
  }
  const original = originalDurationDays(cert)
  const answer = await showPrompt(t('certificates.renewDaysPrompt'), {
    title: t('certificates.renewCertificate'),
    type: 'number',
    defaultValue: original ? String(original) : '',
    confirmText: t('common.renew'),
  })
  if (answer === null || answer === undefined) return null
  const text = String(answer).trim()
  if (text === '' || (original && text === String(original))) return {}
  const days = /^\d+$/.test(text) ? Number(text) : NaN
  if (!(days >= RENEW_MIN_DAYS && days <= RENEW_MAX_DAYS)) {
    showError(t('certificates.renewDaysInvalidEnd'))
    return null
  }
  return { validity_days: days }
}
