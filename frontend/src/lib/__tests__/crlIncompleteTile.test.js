import { describe, it, expect } from 'vitest'
import { coverParts } from '../overviewTiles'

describe('revocation coverage', () => {
  it('counts a CRL that lacks a revocation among those to publish', () => {
    const value = (data) => coverParts(data).find((p) => p.key === 'toPublish').value
    expect(value({ total: 3, current: 1, stale: 1, incomplete: 1 })).toBe(2)
  })
})
