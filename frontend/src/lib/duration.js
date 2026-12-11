/**
 * A certificate duration typed as an amount and a unit (#477): seconds, minutes, hours, days or
 * years (365 days), never months. Days go to the API as `validity_days`, every other unit as the
 * exact `validity_seconds`; the unit is not stored, it is read back from the value.
 */
import { durationLong } from './relativeTime'
import { formatDate } from './utils'
import { maxDurationSeconds } from './expiry'

export const DURATION_UNITS = ['seconds', 'minutes', 'hours', 'days', 'years']
// Authorities and service certificates stay in whole days
export const DAY_UNITS = ['days', 'years']
export const UNIT_SECONDS = { seconds: 1, minutes: 60, hours: 3600, days: 86400, years: 365 * 86400 }
export const DAY_SECONDS = 86400
// Bounds of backend utils/validity.py: 60 s at least, an end before 9999-12-31T23:59:59Z (#497)
export const MIN_DURATION_SECONDS = 60
// Below two days the reminder and the remaining time are in hours and minutes
export const HOURS_BELOW_SECONDS = 2 * DAY_SECONDS

const WHOLE = /^\d+$/

/** `{ amount, unit }` in days. */
export const daysDuration = (days) => ({ amount: days === null || days === undefined ? '' : String(days), unit: 'days' })

/** The unit a stored duration reads in: days when only days are stored, else the largest unit that divides it. */
export function durationFromStored(days, seconds) {
  const s = Number(seconds)
  if (seconds !== null && seconds !== undefined && seconds !== '' && Number.isInteger(s) && s > 0) {
    for (const unit of ['days', 'hours', 'minutes']) {
      if (s % UNIT_SECONDS[unit] === 0) return { amount: String(s / UNIT_SECONDS[unit]), unit }
    }
    return { amount: String(s), unit: 'seconds' }
  }
  return daysDuration(days)
}

/** The duration in seconds, or null when the amount is not a whole number or the unit unknown. */
export function durationSeconds(value) {
  const text = String(value?.amount ?? '').trim()
  const size = UNIT_SECONDS[value?.unit]
  if (!size || !WHOLE.test(text)) return null
  return Number(text) * size
}

/** The day count stored beside seconds: ceil, at least 1 (backend days_view). */
export const daysView = (seconds) => Math.max(1, Math.ceil(Number(seconds) / DAY_SECONDS))

/**
 * What is wrong with a duration: 'invalid' (not a whole number above zero), 'tooShort' (under
 * 60 s), 'tooLong' (above *max* seconds, by default an end at 9999-12-31T23:59:59Z or later), or null.
 */
export function durationProblem(value, { max = maxDurationSeconds() } = {}) {
  const seconds = durationSeconds(value)
  if (seconds === null || seconds < 1) return 'invalid'
  if (seconds < MIN_DURATION_SECONDS) return 'tooShort'
  if (seconds > max) return 'tooLong'
  return null
}

/**
 * The request fields of a duration: `{ validity_days }` in days, `{ validity_seconds }` in any
 * other unit; `{}` when unreadable. `keys` renames them (an EST setting, a policy cap).
 */
export function durationBody(value, { days = 'validity_days', seconds = 'validity_seconds' } = {}) {
  const total = durationSeconds(value)
  if (total === null) return {}
  return value.unit === 'days' ? { [days]: Number(String(value.amount).trim()) } : { [seconds]: total }
}

/** Duration in words: days, months and years from two days on or for whole days, else hours, minutes, seconds (two at most). */
export function durationWords(seconds, t) {
  const s = Math.floor(Number(seconds))
  if (!Number.isFinite(s) || s < 1) return ''
  if (s >= HOURS_BELOW_SECONDS || s % DAY_SECONDS === 0) return durationLong(Math.floor(s / DAY_SECONDS), t)
  const parts = [['hours', Math.floor(s / 3600)], ['minutes', Math.floor((s % 3600) / 60)], ['seconds', s % 60]]
    .filter(([, n]) => n > 0).slice(0, 2).map(([unit, n]) => t(`time.long.${unit}`, { count: n }))
  return parts.length === 2 ? t('time.long.pair', { first: parts[0], second: parts[1] }) : parts[0]
}

// Beyond a hundred years the end date is no reminder, and far beyond it is no valid Date
const HINT_MAX_SECONDS = 36500 * DAY_SECONDS

/** The reminder of a duration: « ≈ 3 hours, ends <date and hour> if issued now »; '' when unreadable or below one second. */
export function durationHintText(seconds, t, { now = Date.now() } = {}) {
  const s = Number(seconds)
  if (!Number.isInteger(s) || s < 1 || s > HINT_MAX_SECONDS) return ''
  const end = new Date(new Date(now).getTime() + s * 1000)
  if (Number.isNaN(end.getTime())) return ''
  return t('common.validityDaysHint', {
    duration: durationWords(s, t), date: formatDate(end.toISOString(), { time: s < HOURS_BELOW_SECONDS }),
  })
}

/** A stored duration below or between whole days in words (« 1 hour »); '' when it is whole days, read in days by the caller. */
export function subDayWords(seconds, t) {
  const s = Number(seconds)
  return Number.isInteger(s) && s > 0 && s % DAY_SECONDS !== 0 ? durationWords(s, t) : ''
}

/** `id` while the reminder of *value* is drawn, for aria-describedby; undefined otherwise. */
export const durationHintId = (value, id) => (durationHintText(durationSeconds(value), (k) => k) ? id : undefined)

/** The error a duration shows by itself: under 60 seconds, once the amount is a whole number. */
export function durationOwnError(value, t) {
  return durationSeconds(value) !== null && durationProblem(value) === 'tooShort' ? t('common.duration.tooShort') : ''
}

/** The words of any problem of a duration (unreadable, under 60 s, beyond *maxDays*, else past 9999), or ''. */
export function durationErrorText(value, t, { maxDays } = {}) {
  const problem = durationProblem(value, maxDays ? { max: maxDays * 86400 } : {})
  if (!problem) return ''
  if (problem === 'tooLong') return maxDays ? t('common.duration.tooLong', { max: maxDays }) : t('common.duration.pastEnd')
  return t(`common.duration.${problem}`)
}

/** `id` while the reminder of a count of *days* is drawn (the fields that stay in days); undefined otherwise. */
export const validityHintId = (days, id) => durationHintId(daysDuration(days), id)
