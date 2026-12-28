import { describe, expect, it } from 'vitest'
import { treeUsesHsm } from '../caScope'

const CAS = [
  { id: 1, parent_id: null }, { id: 2, parent_id: 1 }, { id: 3, parent_id: 2, uses_hsm: true },
  { id: 4, parent_id: 1 }, { id: 5, parent_id: null, uses_hsm: true },
]

describe('treeUsesHsm', () => {
  it('reads the CA and those under it, at any depth, and no other', () => {
    expect(treeUsesHsm(CAS[0], CAS)).toBe(true)
    expect(treeUsesHsm(CAS[1], CAS)).toBe(true)
    expect(treeUsesHsm(CAS[3], CAS)).toBe(false)
    expect(treeUsesHsm(CAS[4], CAS)).toBe(true)
  })

  it('knows the CA itself without a list', () => {
    expect(treeUsesHsm({ id: 9, uses_hsm: true }, null)).toBe(true)
    expect(treeUsesHsm({ id: 9 }, undefined)).toBe(false)
  })
})
