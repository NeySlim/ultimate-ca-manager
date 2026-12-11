/**
 * The last end of an SSH certificate typed in a datetime-local input (#497): east of UTC the last
 * instant 9999-12-31T23:59Z reads in local year 10000, a value Date cannot parse as text.
 */
import { describe, it, expect, afterAll } from 'vitest'
import { sshCustomRange, sshLastLocalEnd, sshLocalToDate } from '../sshValidity'

const endAccepted = (value) => !sshCustomRange('', value).refused

const savedTz = process.env.TZ
afterAll(() => {
  if (savedTz === undefined) delete process.env.TZ
  else process.env.TZ = savedTz
})

describe.each([
  ['Europe/Paris', 1],
  ['America/New_York', -5],
])('the last SSH end in %s', (zone, winterOffsetHours) => {
  const inZone = () => {
    process.env.TZ = zone
    // Precondition: the zone really applies to Date in this worker
    expect(-new Date(Date.UTC(2026, 0, 15)).getTimezoneOffset() / 60).toBe(winterOffsetHours)
  }

  it('offers the local reading of 9999-12-31T23:59Z as the bound, and accepts it', () => {
    inZone()
    const last = sshLastLocalEnd()
    expect(sshLocalToDate(last).toISOString()).toBe('9999-12-31T23:59:00.000Z')
    expect(endAccepted(last)).toBe(true)
  })

  it('accepts a valid end of 9999-12-31T23:30Z typed in local time', () => {
    inZone()
    const local = winterOffsetHours > 0 ? '10000-01-01T00:30' : '9999-12-31T18:30'
    expect(endAccepted(local)).toBe(true)
    expect(sshLocalToDate(local).toISOString()).toBe('9999-12-31T23:30:00.000Z')
  })

  it('refuses an end at or after the no-expiry instant, and text that is not a date', () => {
    inZone()
    const past = winterOffsetHours > 0 ? '10000-01-01T01:00' : '9999-12-31T19:00'
    expect(endAccepted(past)).toBe(false)
    for (const v of ['soon', '9999-13-01T00:00', '9999-02-30T00:00']) expect(endAccepted(v)).toBe(false)
    expect(sshLocalToDate('2030-06-01T12:00').getTime()).toBe(new Date(2030, 5, 1, 12, 0).getTime())
  })

  it('refuses an hour, minute or second out of range instead of rolling it into another day', () => {
    inZone()
    for (const v of ['2030-06-01T25:70', '2030-06-01T24:00', '2030-06-01T12:60', '2030-06-01T12:00:60']) {
      expect(sshLocalToDate(v)).toBeNull()
      expect(endAccepted(v)).toBe(false)
    }
    expect(sshLocalToDate('2030-06-01T23:59:59').getTime()).toBe(new Date(2030, 5, 1, 23, 59, 59).getTime())
  })
})
