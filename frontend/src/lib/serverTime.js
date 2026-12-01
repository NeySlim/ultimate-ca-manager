/**
 * Times the server sends. It writes UTC: a date and time without zone ('2026-12-01T10:00:00') is UTC,
 * never the browser's local time, nor is one ending in ' UTC' (backups); a date alone and a time that names its
 * zone read as Date reads them.
 */
const NAIVE = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)(?:\s*UTC)?$/

export function serverDate(value) {
  // No time is no instant, as Date.parse has it (new Date(null) would be 1970)
  if (value === null || value === undefined) return new Date(NaN)
  if (typeof value === 'string') {
    const m = NAIVE.exec(value.trim())
    if (m) return new Date(`${m[1]}T${m[2]}Z`)
  }
  return new Date(value)
}

/** Milliseconds of a server time, NaN when unreadable. */
export const serverMs = (value) => serverDate(value).getTime()
