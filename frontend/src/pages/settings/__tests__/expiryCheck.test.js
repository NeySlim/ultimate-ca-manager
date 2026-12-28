import { describe, expect, it } from 'vitest'
import { expiryCheckOutcome } from '../expiryCheck'

describe('manual expiry check answer', () => {
  it('a run held by another node is not reported as zero alerts sent', () => {
    expect(expiryCheckOutcome({ status: 'skipped', reason: 'another node is running the expiry checks' }))
      .toEqual({ skipped: true })
  })
  it('counts the certificate and CRL alerts of a run, taken over or not', () => {
    const counts = { cert_expiring: { notified: 2 }, crl_expiring: { notified: 1 } }
    expect(expiryCheckOutcome(counts)).toEqual({ skipped: false, noRecipient: false, count: 3 })
    expect(expiryCheckOutcome({ ...counts, status: 'warning' })).toEqual({ skipped: false, noRecipient: false, count: 3 })
  })
  it('alerts with no recipient are told apart from zero alerts sent', () => {
    const data = { cert_expiring: { checked: 0, notified: 0, failed: 0, skipped: 'no_recipients' }, crl_expiring: { notified: 0 } }
    expect(expiryCheckOutcome(data)).toEqual({ skipped: false, noRecipient: true, count: 0 })
  })
  it('CRL alerts sent are reported even when the certificate alerts have no recipient', () => {
    const data = { cert_expiring: { notified: 0, skipped: 'no_recipients' }, crl_expiring: { notified: 2 } }
    expect(expiryCheckOutcome(data)).toEqual({ skipped: false, noRecipient: false, count: 2 })
  })
  it('names each address the mail server refused, whatever else was sent', () => {
    const data = { cert_expiring: { notified: 1 }, ca_expiring: { notified: 2 },
      undelivered: [{ recipient: 'gone@example.com', error: 'Address refused: 550 user unknown' }] }
    expect(expiryCheckOutcome(data)).toEqual({ skipped: false, noRecipient: false, count: 3,
      undelivered: 'gone@example.com (Address refused: 550 user unknown)' })
  })
})
