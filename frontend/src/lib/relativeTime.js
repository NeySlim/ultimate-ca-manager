/**
 * Relative wording of a date ("in 3 days", "expired 5 days ago", "20 hours ago")
 * and the urgency tone of a due date. Beyond 48 h the days are whole days, the
 * part of a day left out both ways, as the mockup counts them ("in 4 d" at 4 d 22 h).
 */
import { daysRemaining, formatDate } from './utils'
import { serverMs } from './serverTime'

const HOUR = 3600000
const DAY = 24 * HOUR
// Below this the count is in hours
const HOURS_WINDOW = 48 * HOUR

const toTime = (date) => {
  if (date === null || date === undefined || date === '') return null
  const ms = serverMs(date)
  return Number.isNaN(ms) ? null : ms
}

/**
 * The i18n key and count that word a date against now, or null without a date.
 * mode 'due' (default) words a past date as overdue, 'event' as "ago"; `minutes`
 * counts minutes under one hour (a task run every few minutes), one at least.
 */
export function relativeParts(date, { now = new Date(), mode = 'due', minutes = false } = {}) {
  const ms = toTime(date)
  if (ms === null) return null
  const left = ms - new Date(now).getTime()
  if (minutes && Math.abs(left) < HOUR && (left > 0 || mode === 'event')) {
    return { key: left > 0 ? 'time.inMinutes' : 'time.minutesAgo', count: Math.max(1, Math.round(Math.abs(left) / 60000)) }
  }
  if (left > 0) {
    return left < HOURS_WINDOW
      ? { key: 'time.inHours', count: Math.max(1, Math.round(left / HOUR)) }
      : { key: 'time.inDays', count: Math.floor(left / DAY) }
  }
  if (mode === 'event') {
    return -left < HOURS_WINDOW
      ? { key: 'time.hoursAgo', count: Math.max(1, Math.round(-left / HOUR)) }
      : { key: 'time.daysAgo', count: Math.floor(-left / DAY) }
  }
  return { key: 'time.overdueDays', count: Math.max(1, Math.floor(-left / DAY)) }
}

const say = (parts, t) => (parts ? t(parts.key, { count: parts.count }) : '')

/** "in 28 hours", "in 3 days", "expired 5 days ago"; '' without a date. */
export const relativeDue = (date, t, opts) => say(relativeParts(date, { ...opts, mode: 'due' }), t)

/** "20 hours ago", "3 days ago"; '' without a date. */
export const relativeAgo = (date, t, opts) => say(relativeParts(date, { ...opts, mode: 'event' }), t)

// Compact wording of the work queues ("dans 28 h", "il y a 3 j"): same counts, keys under time.compact
const compact = (parts) => (parts ? { ...parts, key: parts.key.replace(/^time\./, 'time.compact.') } : null)

/** "in 28 h", "in 3 d", "overdue by 5 d"; '' without a date. */
export const compactDue = (date, t, opts) => say(compact(relativeParts(date, { ...opts, mode: 'due' })), t)

/** "20 h ago", "3 d ago"; '' without a date. */
export const compactAgo = (date, t, opts) => say(compact(relativeParts(date, { ...opts, mode: 'event' })), t)

/** A run of a task: "56 min ago", "in 5 h", a past due date as "ago"; '' without a date. */
export const compactRun = (date, t, opts) => {
  const ms = toTime(date)
  if (ms === null) return ''
  const past = ms <= new Date(opts?.now ?? new Date()).getTime()
  return say(compact(relativeParts(date, { ...opts, minutes: true, mode: past ? 'event' : 'due' })), t)
}

/** 'bad' once the date is past, 'warn' inside warnDays, '' beyond or without a date. */
export function dueTone(date, { now = new Date(), warnDays = 7 } = {}) {
  const ms = toTime(date)
  if (ms === null) return ''
  const left = ms - new Date(now).getTime()
  if (left <= 0) return 'bad'
  return left < warnDays * DAY ? 'warn' : ''
}

// Short form of a due date: days below two months, then months, then years and the
// months left beyond twelve months ("1 y 4 mo", "9 y" when no month is left)
const SHORT_MONTH_DAYS = 60
const YEAR_DAYS = 365.25
const MONTH_DAYS = 30.44

/** The i18n key and counts of the short form ("3 d", "5 mo", "1 y 4 mo", "Expired"), or null without a date. */
export function shortParts(date, { now = new Date() } = {}) {
  const ms = toTime(date)
  if (ms === null) return null
  if (ms - new Date(now).getTime() <= 0) return { key: 'time.short.expired' }
  const days = daysRemaining(date, now)
  if (days < SHORT_MONTH_DAYS) return { key: 'time.short.days', count: days }
  const years = Math.floor(days / YEAR_DAYS)
  if (years < 1) return { key: 'time.short.months', count: Math.floor(days / MONTH_DAYS) }
  const months = Math.floor((days - years * YEAR_DAYS) / MONTH_DAYS)
  return months > 0
    ? { key: 'time.short.yearsMonths', count: years, months }
    : { key: 'time.short.years', count: years }
}

/** "3 d", "5 mo", "1 y 4 mo", "9 y", "Expired" in the user's language; '' without a date. */
export const relativeShort = (date, t, opts) => {
  const parts = shortParts(date, opts)
  return parts ? t(parts.key, { count: parts.count, months: parts.months }) : ''
}

/**
 * The short form of a duration in days, rounded to the nearest month from two months on
 * ("30 d", "2 mo", "1 y", "1 y 1 mo"): the same keys as shortParts; null below one day.
 */
export function durationParts(days) {
  const n = Number(days)
  if (!Number.isFinite(n) || n < 1) return null
  const whole = Math.floor(n)
  if (whole < SHORT_MONTH_DAYS) return { key: 'time.short.days', count: whole }
  const total = Math.round(whole / MONTH_DAYS)
  const years = Math.floor(total / 12)
  const months = total % 12
  if (years < 1) return { key: 'time.short.months', count: months }
  return months > 0
    ? { key: 'time.short.yearsMonths', count: years, months }
    : { key: 'time.short.years', count: years }
}

/** "30 d", "1 y", "1 y 1 mo" for a count of days in the user's language; '' below one day. */
export const durationShort = (days, t) => {
  const parts = durationParts(days)
  return parts ? t(parts.key, { count: parts.count, months: parts.months }) : ''
}

/** "30 days", "1 year", "1 year and 1 month": the same rounding as durationShort, in words; '' below one day. */
export const durationLong = (days, t) => {
  const parts = durationParts(days)
  if (!parts) return ''
  if (parts.key !== 'time.short.yearsMonths') return t(parts.key.replace('.short.', '.long.'), { count: parts.count })
  return t('time.long.yearsMonths', {
    years: t('time.long.years', { count: parts.count }), months: t('time.long.months', { count: parts.months }),
  })
}

// Beyond a hundred years the end date is no reminder, and far beyond it is no valid Date
const VALIDITY_HINT_MAX_DAYS = 36500

/** The reminder of a validity in days: « ≈ 1 year and 1 month, ends … if issued now »; '' unless a whole count from 1 to 36500. */
export function validityDaysText(days, t, { now = Date.now() } = {}) {
  const text = String(days ?? '').trim()
  if (!/^\d+$/.test(text) || Number(text) < 1 || Number(text) > VALIDITY_HINT_MAX_DAYS) return ''
  const endMs = new Date(now).getTime() + Number(text) * DAY
  if (!Number.isFinite(endMs) || Number.isNaN(new Date(endMs).getTime())) return ''
  const end = new Date(endMs).toISOString()
  return t('common.validityDaysHint', { duration: durationLong(Number(text), t), date: formatDate(end, { time: false }) })
}

/** `id` while the validity reminder is drawn, for its field's aria-describedby; undefined otherwise. */
export const validityHintId = (days, id) => (validityDaysText(days, (k) => k) ? id : undefined)
