/**
 * The refused items of a bulk answer, named and with the server's reason, and the order a bulk
 * deletion of CAs is sent in: cas/bulk/delete takes the ids as sent and refuses a CA with sub-CAs (#486).
 */
import { describe, it, expect } from 'vitest'
import { leavesFirst, refusedItems } from '../bulkOutcome'

const byId = (list) => new Map(list.map((ca) => [ca.id, ca]))

describe('refusedItems', () => {
  it('names each refused item and keeps the reason the server gave', () => {
    const names = { 2: 'web.example.com' }
    expect(refusedItems({ success: [1], failed: [{ id: 2, error: 'Cannot delete a valid certificate: revoke it first' }, { id: 7, error: 'Not found' }] },
      (id) => names[id])).toEqual([
      { id: 2, name: 'web.example.com', reason: 'Cannot delete a valid certificate: revoke it first' },
      { id: 7, name: '#7', reason: 'Not found' },
    ])
  })

  it('reads nothing from an answer without failures', () => {
    expect(refusedItems({ success: [1] }, () => 'x')).toEqual([])
    expect(refusedItems(undefined, () => 'x')).toEqual([])
  })
})

describe('leavesFirst', () => {
  // Root 1 > 2 > 3 ; root 1 > 4 ; root 5 alone
  const cas = byId([{ id: 1 }, { id: 2, parent_id: 1 }, { id: 3, parent_id: 2 }, { id: 4, parent_id: 1 }, { id: 5 }])

  it('sends every sub-CA before its parent', () => {
    const order = leavesFirst([1, 2, 3], cas)
    expect(order).toEqual([3, 2, 1])
    expect(leavesFirst([1, 4, 5, 3], cas)).toEqual([3, 4, 1, 5])
  })

  it('keeps the given order between CAs of one depth', () => {
    expect(leavesFirst([5, 1], cas)).toEqual([5, 1])
    expect(leavesFirst([4, 2], cas)).toEqual([4, 2])
  })

  it('ends on a loop of parents and on a parent it does not hold', () => {
    const loop = byId([{ id: 1, parent_id: 2 }, { id: 2, parent_id: 1 }, { id: 3, parent_id: 99 }])
    expect(leavesFirst([3, 1, 2], loop)).toEqual(expect.arrayContaining([1, 2, 3]))
  })
})
