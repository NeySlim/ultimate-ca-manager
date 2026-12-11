/**
 * The form state of the validation types, ACME profiles and quotas of an EAB credential (#491), and
 * their words. A list left at « all » is sent as null (no restriction), an emptied one as [].
 */
import { durationFromStored, durationSeconds, durationWords } from '../../lib/duration'

// The longest quota window the server keeps (models/acme_models.py EAB_QUOTA_MAX_WINDOW, ten years)
const QUOTA_WINDOW_MAX_SECONDS = 3650 * 86400

export const EAB_TYPES = ['dv', 'ov', 'iv', 'ev', 'none']

/** The form state of a credential (or of a new one). */
export const limitsState = (cred = {}) => ({
  types: cred.allowed_validation_types ?? null,
  profiles: cred.allowed_profiles ?? null,
  quotas: (cred.quotas || []).map((q) => ({
    count: String(q.count), window: durationFromStored(null, q.window_seconds), type: q.validation_type || '',
  })),
})

export const quotaProblems = (q) => {
  const seconds = durationSeconds(q.window)
  return {
    count: /^\d+$/.test(String(q.count).trim()) && Number(q.count) >= 1 ? null : 'acme.eab.quotaCountInvalid',
    window: seconds !== null && seconds >= 1 && seconds <= QUOTA_WINDOW_MAX_SECONDS ? null : 'acme.eab.quotaWindowInvalid',
  }
}

/** Whether every quota row reads. */
export const limitsValid = (state) => state.quotas.every((q) => { const p = quotaProblems(q); return !p.count && !p.window })

/** The request fields of the form state. */
export const limitsBody = (state) => ({
  allowed_validation_types: state.types,
  allowed_profiles: state.profiles,
  quotas: state.quotas.length ? state.quotas.map((q) => ({
    count: Number(String(q.count).trim()), window_seconds: durationSeconds(q.window), validation_type: q.type || null,
  })) : null,
})

export const typeLabel = (type, t) => (type === 'none' ? t('acme.eab.typeNone') : type.toUpperCase())

/** « 3 / 10 in 10 minutes », « OV: 1 / 2 in 1 hour »: each quota with what it counts now. */
export function quotaUsageText(usage, t) {
  return (usage || []).map((u) => {
    const text = t('acme.eab.quotaUsage', { used: u.used, count: u.count, window: durationWords(u.window_seconds, t) })
    return u.validation_type ? t('acme.eab.quotaUsageTyped', { type: typeLabel(u.validation_type, t), usage: text }) : text
  }).join(' · ')
}
