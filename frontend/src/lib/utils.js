import { clsx } from 'clsx'
import i18next from 'i18next'
import { twMerge } from 'tailwind-merge'
import { getAppTimezone } from '../stores/timezoneStore'
import { getDateFormat, getShowTime } from '../stores/dateFormatStore'
import { sanitizeDownloadName } from './filename'
import { csvCell } from './csv'

export function cn(...inputs) {
  return twMerge(clsx(inputs))
}

/**
 * Safely parse JSON with fallback
 */
export function safeJsonParse(json, fallback = []) {
  if (!json) return fallback
  try {
    const parsed = JSON.parse(json)
    return parsed ?? fallback
  } catch {
    return fallback
  }
}

/**
 * Extract Common Name from subject DN. A subject dict (decode-csr, the tools) gives its
 * commonName; any other value that is not a string gives ''.
 */
export function extractCN(subject) {
  if (!subject) return ''
  if (typeof subject === 'object') return Array.isArray(subject) ? '' : String(subject.commonName || subject.CN || '')
  if (typeof subject !== 'string') return ''
  const match = subject.match(/CN=([^,]+)/)
  return match ? match[1] : subject
}

const DN_SHORT = [
  ['commonName', 'CN'], ['organizationalUnitName', 'OU'], ['organizationName', 'O'], ['localityName', 'L'],
  ['stateOrProvinceName', 'ST'], ['countryName', 'C'], ['emailAddress', 'E'],
]

/** An attribute value escaped as RFC 4514 section 2.4 requires, so a DN of them reads back unambiguously. */
export function escapeDnValue(value) {
  const chars = [...String(value)]
  return chars.map((c, i) => {
    if ('"+,;<>\\'.includes(c)) return `\\${c}`
    if (c === '\0') return '\\00'
    if ((i === 0 && (c === ' ' || c === '#')) || (i === chars.length - 1 && c === ' ')) return `\\${c}`
    return c
  }).join('')
}

/** A subject as a readable DN: a dict of attribute names in a fixed order (CN first), a string as it is. */
export function subjectText(subject) {
  if (typeof subject === 'string') return subject
  if (!subject || typeof subject !== 'object' || Array.isArray(subject)) return ''
  const known = new Map(DN_SHORT)
  const rdn = (type, value) => `${type}=${escapeDnValue(value)}`
  const parts = DN_SHORT.filter(([name]) => subject[name]).map(([name, short]) => rdn(short, subject[name]))
  for (const [name, value] of Object.entries(subject)) if (!known.has(name) && value) parts.push(rdn(name, value))
  return parts.join(', ')
}

/**
 * A certificate is named by its CN, with its description (Rename) alongside when it
 * says something else. The API's `common_name` already falls back to the SAN, then the description.
 */
export function certificateNames(cert) {
  const name = cert?.common_name || cert?.cn || cert?.subject_cn || ''
  if (!name) return { name: cert?.descr || '', subtitle: null }
  return { name, subtitle: cert.descr && cert.descr !== name ? cert.descr : null }
}

export const joinCertificateName = (name, subtitle) => (subtitle ? `${name} · ${subtitle}` : name)

/** One-line certificateNames, for selects and exports. */
export function certificateLabel(cert) {
  const { name, subtitle } = certificateNames(cert)
  return joinCertificateName(name, subtitle)
}

/**
 * Extract data from API response
 * If key is provided, extracts that key. Otherwise extracts .data field.
 */
export function extractData(obj, key, fallback = null) {
  if (!obj) return fallback
  // If key provided, extract that specific key
  if (key !== undefined) {
    return obj?.[key] ?? fallback
  }
  // Default: extract .data field (standard API response format)
  return obj?.data ?? obj ?? fallback
}

/**
 * Format date for display
 */
export function formatDate(date, { time, ...options } = {}) {
  if (!date) return '-'
  try {
    const tz = getAppTimezone()
    const fmt = getDateFormat()
    // `time` (true or false) overrides the user's "show time" preference for one call
    const showTime = typeof time === 'boolean' ? time : getShowTime()
    const d = new Date(date)

    const timeOpts = showTime ? { hour: '2-digit', minute: '2-digit' } : {}

    const formatMap = {
      short: { year: 'numeric', month: 'short', day: 'numeric', timeZone: tz, ...timeOpts, ...options },
      long: { year: 'numeric', month: 'long', day: 'numeric', timeZone: tz, ...timeOpts, ...options },
      us: { year: 'numeric', month: '2-digit', day: '2-digit', timeZone: tz, ...timeOpts, ...options },
      eu: { year: 'numeric', month: '2-digit', day: '2-digit', timeZone: tz, ...timeOpts, ...options },
      iso: { timeZone: tz },
    }

    if (fmt === 'iso') {
      const parts = new Intl.DateTimeFormat('en-CA', { year: 'numeric', month: '2-digit', day: '2-digit', timeZone: tz }).formatToParts(d)
      const y = parts.find(p => p.type === 'year')?.value
      const m = parts.find(p => p.type === 'month')?.value
      const dd = parts.find(p => p.type === 'day')?.value
      let result = `${y}-${m}-${dd}`
      if (showTime) {
        const timeParts = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: tz }).format(d)
        result += ` ${timeParts}`
      }
      return result
    }

    if (fmt === 'eu') {
      const parts = new Intl.DateTimeFormat('en-GB', formatMap.eu).formatToParts(d)
      return parts.map(p => p.value).join('')
    }

    // Month names in the language shown (i18next), the browser's only before it is ready
    const locale = fmt === 'us' ? 'en-US' : (i18next.resolvedLanguage || i18next.language || undefined)
    const opts = formatMap[fmt] || formatMap.short
    try {
      return new Intl.DateTimeFormat(locale, opts).format(d)
    } catch (err) {
      if (!(err instanceof RangeError) || !locale) throw err
      return new Intl.DateTimeFormat(undefined, opts).format(d)
    }
  } catch {
    return '-'
  }
}

/**
 * Export data to CSV file
 * @param {Array} data - Array of objects to export
 * @param {Array} columns - Column definitions with { key, header }
 * @param {string} filename - File name without extension
 */
export function exportToCSV(data, columns, filename = 'export') {
  if (!data || data.length === 0) return
  
  const headers = columns.map(col => csvCell(col.header || col.key))
  // A cell a spreadsheet would run as a formula starts with a quote (csvCell)
  const rows = data.map(row =>
    columns.map(col => csvCell(col.accessor ? col.accessor(row) : row[col.key])).join(',')
  )
  
  // Combine and download
  const csv = [headers.join(','), ...rows].join('\n')
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = sanitizeDownloadName(`${filename}-${new Date().toISOString().split('T')[0]}.csv`)
  link.click()
  URL.revokeObjectURL(link.href)
}


/**
 * Export data to JSON file
 * @param {Array} data - Data to export
 * @param {string} filename - File name without extension
 */
export function exportToJSON(data, filename = 'export') {
  if (!data || data.length === 0) return
  
  const json = JSON.stringify(data, null, 2)
  const blob = new Blob([json], { type: 'application/json' })
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = sanitizeDownloadName(`${filename}-${new Date().toISOString().split('T')[0]}.json`)
  link.click()
  URL.revokeObjectURL(link.href)
}
/**
 * Warn that an export left unreadable rows out of its file; the client sets blob.skippedCount
 * from the X-Skipped-*-Count header. Returns the count.
 */
export function warnSkippedExport(blob, t, showWarning) {
  const count = blob?.skippedCount || 0
  if (count) showWarning(t('export.skippedUnreadable', { count }))
  return count
}

/**
 * Trigger a browser file download from a Blob
 * @param {Blob} blob - The blob to download
 * @param {string} filename - Target filename for download
 */
export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = sanitizeDownloadName(filename)
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

/**
 * Format an X.509 serial number as colon-separated uppercase hex (browser/OpenSSL style).
 * Accepts decimal strings (UCM DB), compact hex, 0x-prefixed hex, or colon-separated hex.
 */
export function formatSerialNumberHex(serial) {
  if (serial == null || serial === '') return null

  const raw = String(serial).trim()
  if (!raw) return null

  if (/^([0-9A-Fa-f]{2}:)+[0-9A-Fa-f]{2}$/.test(raw)) {
    return raw.toUpperCase()
  }

  const stripped = raw.replace(/^0x/i, '').replace(/:/g, '')
  if (!/^[0-9A-Fa-f]+$/.test(stripped)) return null

  let hex
  if (/[A-Fa-f]/.test(stripped)) {
    hex = stripped.toUpperCase()
  } else if (/^\d+$/.test(stripped)) {
    try {
      hex = BigInt(stripped).toString(16).toUpperCase()
    } catch {
      return null
    }
  } else {
    return null
  }

  if (hex.length % 2 !== 0) {
    hex = `0${hex}`
  }

  return hex.match(/.{2}/g).join(':')
}


/**
 * Public base URL for ACME endpoints: API-provided value (configured vhost)
 * or the current origin + fallbackPath, trailing slash stripped.
 */
export function publicBaseUrl(configured, fallbackPath) {
  return (configured || `${window.location.origin}${fallbackPath}`).replace(/\/$/, '')
}

/**
 * Whole days between now and an expiry date, signed.
 *
 * Same convention as the server (contracts/days_remaining_contract.json):
 * time left rounds up, time past rounds down, and a missing or unparseable
 * date is null. It used to floor in both directions, so it read a day short
 * of the `days_remaining` the payload carried and flipped a certificate
 * between the 7-day and 30-day bands. Prefer the server's field when the
 * payload has one; CA payloads do not.
 */
export function daysRemaining(validTo, now = new Date()) {
  if (!validTo) return null
  const end = new Date(validTo)
  if (Number.isNaN(end.getTime())) return null
  const millis = end - new Date(now)
  return millis > 0 ? Math.ceil(millis / 86400000) : Math.floor(millis / 86400000)
}

/**
 * Parse a date string ensuring UTC interpretation.
 * Backend stores UTC timestamps without 'Z' suffix — JS would parse as local time.
 */
function parseUTC(date) {
  if (date instanceof Date) return date
  if (typeof date === 'string' && !date.endsWith('Z') && !date.includes('+') && !date.includes('-', 10)) {
    return new Date(date + 'Z')
  }
  return new Date(date)
}

/**
 * Format relative time with precision:
 *   < 60s  → "just now"
 *   < 60m  → "Xm ago"
 *   < 24h  → "Xh Ym ago"
 *   < 7d   → "Xd Yh ago"
 *   older  → formatted date
 *
 * Moved here from lib/ui.js, which carried a second copy of formatDate. That
 * copy hardcoded `day: 'numeric'`, so under the `us` preference it rendered
 * 02/6/2026 beside the 02/06/2026 every table cell showed, and its catch
 * returned the raw input where this one returns '-'. Falling through to the
 * formatDate above removes both divergences.
 */
export function formatRelativeTime(date, t) {
  if (!date) return '-'

  const now = new Date()
  const then = parseUTC(date)
  const diffMs = now - then
  if (diffMs < 0) return formatDate(date)
  const diffSecs = Math.floor(diffMs / 1000)
  const diffMins = Math.floor(diffSecs / 60)
  const diffHours = Math.floor(diffMins / 60)
  const diffDays = Math.floor(diffHours / 24)
  const remainMins = diffMins % 60
  const remainHours = diffHours % 24

  if (t) {
    if (diffSecs < 60) return t('common.justNow')
    if (diffMins < 60) return t('common.minutesAgo', { count: diffMins })
    if (diffHours < 24) {
      if (remainMins > 0) return t('common.hoursMinutesAgo', { hours: diffHours, minutes: remainMins, defaultValue: `${diffHours}h ${remainMins}m ago` })
      return t('common.hoursAgo', { count: diffHours })
    }
    if (diffDays < 7) {
      if (remainHours > 0) return t('common.daysHoursAgo', { days: diffDays, hours: remainHours, defaultValue: `${diffDays}d ${remainHours}h ago` })
      return t('common.daysAgo', { count: diffDays })
    }
  } else {
    if (diffSecs < 60) return 'just now'
    if (diffMins < 60) return `${diffMins}m ago`
    if (diffHours < 24) {
      if (remainMins > 0) return `${diffHours}h ${remainMins}m ago`
      return `${diffHours}h ago`
    }
    if (diffDays < 7) {
      if (remainHours > 0) return `${diffDays}d ${remainHours}h ago`
      return `${diffDays}d ago`
    }
  }

  return formatDate(date)
}

// On hold: still revocable for good, never held again (RFC 5280 §5.2.4)
export const isOnHold = (cert) => !!cert?.revoked
  && (cert.revoke_reason === 'certificateHold' || cert.revoke_reason === 'certificate_hold')
