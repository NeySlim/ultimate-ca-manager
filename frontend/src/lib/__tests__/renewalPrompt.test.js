import { describe, it, expect, vi } from 'vitest'
import { confirmMscaRenewal, originalDurationDays, originalDurationSeconds } from '../renewalPrompt'

describe('a renewal through a Microsoft CA', () => {
  it('names the certificate, says who sets the duration, and is only confirmed', async () => {
    const showConfirm = vi.fn().mockResolvedValue(true)
    const t = (key, vars) => (vars?.name ? `${key}:${vars.name}` : key)
    expect(await confirmMscaRenewal({ common_name: 'web.example.com' }, { showConfirm, t })).toBe(true)
    expect(showConfirm).toHaveBeenCalledWith('certificates.confirmRenewMsca previousVersions.mscaKept', expect.objectContaining({
      title: 'certificates.issueForm.titleRenew:web.example.com', confirmText: 'certificates.issueForm.renewAction' }))
  })
})

describe('the duration a renewal keeps', () => {
  it('without dates there is none', () => {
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
