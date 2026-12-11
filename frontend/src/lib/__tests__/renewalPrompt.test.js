import { describe, it, expect, vi } from 'vitest'
import { askRenewal, originalDurationDays, originalDurationSeconds } from '../renewalPrompt'

const t = (key, vars) => (vars?.duration ? `${key}:${vars.duration}` : vars?.count !== undefined ? `${vars.count} ${key}` : vars ? `${key}:${vars.min}-${vars.max}` : key)
const cert27 = { id: 1, valid_from: '2026-10-01T00:00:00Z', valid_to: '2026-10-28T00:00:00Z' }

function deps(answer) {
  return {
    showPrompt: vi.fn().mockResolvedValue(answer),
    showConfirm: vi.fn().mockResolvedValue(true),
    showError: vi.fn(),
    t,
  }
}

describe('askRenewal', () => {
  it('offers the original duration as the default', async () => {
    const d = deps('27')
    await askRenewal(cert27, d)
    expect(d.showPrompt.mock.calls[0][1]).toMatchObject({ type: 'number', defaultValue: '27' })
  })

  it('an unchanged default is not sent, so the server keeps the exact duration', async () => {
    expect(await askRenewal(cert27, deps('27'))).toEqual({})
    expect(await askRenewal(cert27, deps(' '))).toEqual({})
  })

  it('a new duration is sent as validity_days', async () => {
    expect(await askRenewal(cert27, deps('90'))).toEqual({ validity_days: 90 })
  })

  it('cancelling renews nothing', async () => {
    expect(await askRenewal(cert27, deps(null))).toBeNull()
  })

  it.each(['0', '10000000', '1.5', '-3', 'abc'])('refuses %s with the bounds', async (bad) => {
    const d = deps(bad)
    expect(await askRenewal(cert27, d)).toBeNull()
    expect(d.showError).toHaveBeenCalledWith('certificates.renewDaysInvalidEnd')
  })

  it('takes twenty years (#497)', async () => {
    expect(await askRenewal(cert27, deps('7300'))).toEqual({ validity_days: 7300 })
  })

  it('a Microsoft CA certificate is only confirmed, never given a duration', async () => {
    const d = deps('90')
    expect(await askRenewal({ ...cert27, source: 'msca' }, d)).toEqual({})
    expect(d.showPrompt).not.toHaveBeenCalled()
    d.showConfirm.mockResolvedValue(false)
    expect(await askRenewal({ ...cert27, source: 'msca' }, d)).toBeNull()
  })

  it('a certificate not in whole days is confirmed for its own duration, never cut to days (#477)', async () => {
    const hour = { id: 2, valid_from: '2026-12-06T11:45:00Z', valid_to: '2026-12-06T13:00:00Z' }
    const d = deps('1')
    expect(await askRenewal(hour, d)).toEqual({})
    expect(d.showPrompt).not.toHaveBeenCalled()
    expect(d.showConfirm.mock.calls[0][0]).toBe('certificates.confirmRenewKeeping:1 time.long.hours')
    d.showConfirm.mockResolvedValue(false)
    expect(await askRenewal(hour, d)).toBeNull()
  })

  it('without dates there is no default to offer', () => {
    expect(originalDurationDays({})).toBeNull()
    expect(originalDurationSeconds({})).toBeNull()
  })

  it('keeps under a day the seconds of the original less its backdating, whole days from a day up (#477)', () => {
    expect(originalDurationSeconds({ valid_from: '2026-12-06T11:45:00Z', valid_to: '2026-12-06T13:00:00Z' })).toBe(3600)
    expect(originalDurationSeconds({ valid_from: '2026-12-06T11:45:00Z', valid_to: '2026-12-06T12:00:30Z' })).toBe(60)
    expect(originalDurationSeconds({ valid_from: '2026-01-01T00:00:00Z', valid_to: '2026-04-01T00:15:00Z' })).toBe(90 * 86400)
  })

  it('keeps the seconds of a span that is not whole days, as the server renews it (#477)', () => {
    // 36 hours issued with the backdating: 36 hours, not one day
    expect(originalDurationSeconds({ valid_from: '2026-12-06T11:45:00Z', valid_to: '2026-12-08T00:00:00Z' })).toBe(36 * 3600)
    // 23 h 50 do not grow to a day
    expect(originalDurationSeconds({ valid_from: '2026-12-06T11:45:00Z', valid_to: '2026-12-07T11:50:00Z' })).toBe(85800)
    // 30 days without backdating stay 30 days
    expect(originalDurationSeconds({ valid_from: '2026-01-01T00:00:00Z', valid_to: '2026-01-31T00:00:00Z' })).toBe(30 * 86400)
  })
})
