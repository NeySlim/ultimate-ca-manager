/** Work queue groups: every kind the server may send has its chip, and the split never hides a critical row. */
import { describe, it, expect } from 'vitest'
import en from '../../i18n/locales/en.json'
import { GROUP_OF, QUEUE_GROUPS, actsOn, isWatch, onlyWatches, queueSplit, toAct } from '../overviewQueue'

describe('queue groups', () => {
  it('place every kind of the queue in exactly one group, each with a label and a cause', () => {
    const kinds = Object.keys(en.overview.kind)
    expect(Object.values(QUEUE_GROUPS).flat().sort()).toEqual([...kinds].sort())
    for (const kind of kinds) expect(en.overview.cause[kind] || en.overview.cause[`${kind}_other`], kind).toBeTruthy()
    for (const group of Object.keys(QUEUE_GROUPS)) expect(en.overview.queue.group[group], group).toBeTruthy()
    expect(GROUP_OF.crl_missing).toBe('crl')
  })

  it('watches what needs no action today, never a critical row', () => {
    expect(isWatch({ kind: 'ca_expiring', tier: 'warning' })).toBe(true)
    expect(isWatch({ kind: 'client_renewal_overdue', tier: 'warning' })).toBe(true)
    expect(isWatch({ kind: 'ca_expiring', tier: 'critical' })).toBe(false)
    expect(isWatch({ kind: 'manual_renewal_due', tier: 'warning' })).toBe(false)
  })

  it('splits the whole queue from the totals per kind, critical rows counted as interventions', () => {
    const data = {
      total: 20, counts: { manual_renewal_due: 11, ca_expiring: 2, truststore_expiring: 3, key_recovery_pending: 4 },
      items: [{ kind: 'ca_expiring', tier: 'critical', id: 1 }, { kind: 'ca_expiring', tier: 'warning', id: 2 }],
    }
    expect(queueSplit(data)).toEqual({ total: 20, watch: 4, act: 16 })
  })

  it('is the account\'s own: a row it has no right to settle is to watch, critical or not', () => {
    const can = (...held) => actsOn({ hasPermission: (p) => held.includes(p) })
    const data = { total: 5, counts: { approval_pending: 2, crl_missing: 1, manual_renewal_due: 2 },
      items: [{ kind: 'crl_missing', tier: 'critical', id: 1 }] }
    expect(queueSplit(data, can('write:certificates', 'read:approvals'))).toEqual({ total: 5, act: 2, watch: 3 })
    expect(queueSplit(data, can('read:certificates'))).toEqual({ total: 5, act: 0, watch: 5 })
    expect(isWatch({ kind: 'crl_missing', tier: 'critical' }, can('write:cas'))).toBe(true)
    expect(toAct(data, 'crl_missing', can('write:crl'))).toBe(1)
    expect(onlyWatches(can('read:certificates', 'read:cas'))).toBe(true)
    expect(onlyWatches(can('write:scep'))).toBe(false)
  })

  it('an approval the account may not decide (its own, or already voted) is to watch, as the side menu counts', () => {
    const data = { total: 3, decidable: 1, counts: { approval_pending: 3 } }
    expect(queueSplit(data, () => true)).toEqual({ total: 3, act: 1, watch: 2 })
    expect(isWatch({ kind: 'approval_pending', tier: 'critical', decidable: false })).toBe(true)
    expect(isWatch({ kind: 'approval_pending', tier: 'warning', decidable: true })).toBe(false)
  })

  it('counts a right held on some CAs only', () => {
    expect(actsOn({ canAny: (p) => p === 'write:approvals', hasPermission: () => false })('approval_pending')).toBe(true)
  })

  it('every kind names the right that settles it', () => {
    const none = actsOn({ hasPermission: () => false })
    for (const kind of Object.values(QUEUE_GROUPS).flat()) expect(none(kind), kind).toBe(false)
  })

  it('has no figure before the queue answered', () => {
    expect(queueSplit(null)).toEqual({ total: null, watch: 0, act: null })
  })
})
