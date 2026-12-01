/** A server time without zone is UTC whatever the browser's zone; the readers of server times agree. */
import { describe, it, expect, beforeAll, afterAll, vi } from 'vitest'
import { serverDate, serverMs } from '../serverTime'
import { daysRemaining, formatDate, formatRelativeTime } from '../utils'
import { setDateFormat, setShowTime } from '../../stores/dateFormatStore'
import { setAppTimezone } from '../../stores/timezoneStore'
import { dateTimeOf } from '../../pages/admin/adminDates'
import { fullTime, rowTime } from '../../pages/activity/activityDates'
import { relativeParts, shortParts } from '../relativeTime'
import { validityFacts } from '../certificateDetail'
import { clockOf, daysUntil, elapsedPercent, relativeTime } from '../overviewTime'
import { chooseTiles, daysSince } from '../overviewTiles'
import { crlState } from '../../pages/protocols/protocolStates'
import { requestDeadline } from '../../pages/approvals/approvalModel'
import { issueBlockReason } from '../../pages/cas/caTree'

const BROWSER_ZONE = process.env.TZ
const NAIVE = '2026-01-06T12:00:00'
const ZONED = `${NAIVE}Z`
// 22 h before the time read as UTC, 27 h before it read as New York's
const NOW = Date.UTC(2026, 0, 5, 14, 0, 0)
const DAY = 86400000
const t = (key, opts) => `${key}:${JSON.stringify(opts || {})}`

describe('server times without zone, in a browser five hours behind UTC', () => {
  beforeAll(() => {
    process.env.TZ = 'America/New_York'
    setAppTimezone('UTC')
    setShowTime(true)
    // The readers that take no `now` read the clock: two hours after the time
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(NOW + DAY)
  })
  afterAll(() => {
    vi.useRealTimers()
    if (BROWSER_ZONE === undefined) delete process.env.TZ
    else process.env.TZ = BROWSER_ZONE
    setDateFormat('short')
  })

  it('the browser does read such a time as local (the test would prove nothing otherwise)', () => {
    expect(new Date(NAIVE).getTime()).not.toBe(Date.parse(ZONED))
  })

  it('reads a time without zone as UTC, keeps a date alone and a zoned time', () => {
    expect(serverDate(NAIVE).getTime()).toBe(Date.parse(ZONED))
    expect(serverDate('2026-01-06 12:00:00.123456').getTime()).toBe(Date.parse('2026-01-06T12:00:00.123Z'))
    expect(serverDate('2026-01-06 12:00:00 UTC').getTime()).toBe(Date.parse(ZONED))
    expect(serverDate('2026-01-06').getTime()).toBe(new Date('2026-01-06').getTime())
    expect(serverDate('2026-01-06T12:00:00+02:00').getTime()).toBe(Date.parse('2026-01-06T10:00:00Z'))
    expect(serverDate(NOW).getTime()).toBe(NOW)
    expect(serverMs(null)).toBeNaN()
    expect(serverMs(undefined)).toBeNaN()
  })

  it('formatDate shows the UTC hour', () => {
    setDateFormat('iso')
    expect(formatDate(NAIVE)).toBe('2026-01-06 12:00')
  })

  it.each([
    ['daysRemaining', (d) => daysRemaining(d, new Date(NOW))],
    ['formatRelativeTime', (d) => formatRelativeTime(d, t)],
    ['dateTimeOf', (d) => dateTimeOf(d, 'en')],
    ['fullTime', (d) => fullTime(d, 'en')],
    ['rowTime', (d) => rowTime(d, 'en', new Date(NOW))],
    ['relativeParts', (d) => relativeParts(d, { now: new Date(NOW) })],
    ['shortParts', (d) => shortParts(d, { now: new Date(NOW) })],
    ['validityFacts', (d) => validityFacts({ valid_from: '2026-01-04T12:00:00Z', valid_to: d }, new Date(NOW)).ratio],
    ['overview relativeTime', (d) => relativeTime(d, 'en', NOW)],
    ['daysUntil', (d) => daysUntil(d, NOW)],
    ['elapsedPercent', (d) => elapsedPercent('2026-01-04T12:00:00Z', d, NOW)],
    ['clockOf', (d) => clockOf(d, t, 'en', NOW)],
    ['daysSince', (d) => daysSince(d, NOW + 3 * DAY)],
    ['crlState', (d) => crlState({ has_crl: true, crl_next_update: d }, NOW + DAY)],
    ['requestDeadline', (d) => requestDeadline({ expires_at: d })?.getTime()],
    ['issueBlockReason', (d) => issueBlockReason({ valid_to: d }, t)],
    ['chooseTiles', (d) => chooseTiles({ cas: [{ id: 1, cdp_enabled: true }], crls: [{ ca_id: 1, next_update: d }], now: NOW + DAY }).tiles[0].crl.state],
  ])('%s reads it as the same time with its Z', (_, read) => {
    expect(read(NAIVE)).toEqual(read(ZONED))
  })
})
