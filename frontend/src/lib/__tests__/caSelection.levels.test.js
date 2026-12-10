import { describe, it, expect } from 'vitest'
import { caOptionLabeler } from '../caSelection'

const tr = (key, o = {}) => ({
  'cas.level.root': 'Root',
  'cas.level.intermediate': 'Intermediate',
  'cas.level.intermediateN': `Intermediate, level ${o.level}`,
  'cas.level.option': `${o.name} (${o.kind})`,
  'cas.level.optionUnder': `${o.name} (${o.kind}, under ${o.parent})`,
  'cas.level.optionUntil': `${o.name} (${o.kind}, valid until ${o.date})`,
  'cas.level.optionUnderUntil': `${o.name} (${o.kind}, under ${o.parent}, valid until ${o.date})`,
  'cas.level.withId': `${o.label} #${o.id}`,
}[key])
const nameOf = (ca) => ca.name
const label = (all, listed = all) => caOptionLabeler(tr, all, listed, nameOf)

const root = { id: 1, refid: 'r', name: 'Acme', is_root: true, type: 'root' }
const mid = { id: 2, refid: 'm', name: 'Issuing', is_root: false, type: 'intermediate', parent_id: 1, caref: 'r' }
const leaf = { id: 3, refid: 'l', name: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, caref: 'm' }

describe('CA levels in pickers (#492)', () => {
  it('names the root, the first and the second generation', () => {
    const f = label([root, mid, leaf])
    expect(f(root)).toBe('Acme (Root)')
    expect(f(mid)).toBe('Issuing (Intermediate, level 2)')
    expect(f(leaf)).toBe('Leaf (Intermediate, level 3)')
  })

  it('adds the parent only to CAs that share a name', () => {
    const twin = { ...mid, name: 'Acme' }
    const f = label([root, twin])
    expect(f(root)).toBe('Acme (Root)')
    expect(f(twin)).toBe('Acme (Intermediate, level 2, under Acme)')
    expect(label([root, mid])(mid)).toBe('Issuing (Intermediate, level 2)')
  })

  it('reads the level through a parent the picker leaves out', () => {
    expect(label([root, mid, leaf], [leaf])(leaf)).toBe('Leaf (Intermediate, level 3)')
  })

  it('shows a bare Intermediate when the parent is outside UCM', () => {
    const orphan = { id: 9, name: 'Lost', is_root: false, type: 'intermediate', parent_id: 99 }
    expect(label([orphan])(orphan)).toBe('Lost (Intermediate)')
    expect(label([mid])(mid)).toBe('Issuing (Intermediate)')
  })

  it('follows caref when parent_id is missing and survives a loop', () => {
    const byRef = { ...mid, parent_id: null }
    expect(label([root, byRef])(byRef)).toBe('Issuing (Intermediate, level 2)')
    const a = { id: 5, refid: 'a', name: 'A', type: 'intermediate', is_root: false, parent_id: 6 }
    const b = { id: 6, refid: 'b', name: 'B', type: 'intermediate', is_root: false, parent_id: 5 }
    expect(label([a, b])(a)).toBe('A (Intermediate)')
  })

  describe('homonyms', () => {
    const until = (d) => ({ valid_to: `${d}T00:00:00Z` })
    it('tells two roots of one name apart by their end date', () => {
      const r1 = { ...root, id: 10, refid: 'r1', ...until('2031-05-01') }
      const r2 = { ...root, id: 11, refid: 'r2', ...until('2035-05-01') }
      const f = label([r1, r2])
      expect(f(r1)).toMatch(/^Acme \(Root, valid until .+\)$/)
      expect(f(r1)).not.toBe(f(r2))
    })

    it('tells apart intermediates of one name under homonymous roots', () => {
      const r1 = { ...root, id: 10, refid: 'r1', ...until('2031-05-01') }
      const r2 = { ...root, id: 11, refid: 'r2', ...until('2035-05-01') }
      const m1 = { ...mid, id: 12, refid: 'm1', name: 'Acme', parent_id: 10, caref: 'r1', ...until('2029-03-12') }
      const m2 = { ...mid, id: 13, refid: 'm2', name: 'Acme', parent_id: 11, caref: 'r2', ...until('2029-04-12') }
      const f = label([r1, r2, m1, m2])
      expect(f(m1)).toMatch(/^Acme \(Intermediate, level 2, under Acme, valid until .+\)$/)
      expect(new Set([r1, r2, m1, m2].map(f)).size).toBe(4)
    })

    it('falls back to the id without an end date or when the dates match', () => {
      const r1 = { ...root, id: 10, refid: 'r1' }
      const r2 = { ...root, id: 11, refid: 'r2', ...until('2031-05-01') }
      const f = label([r1, r2])
      expect(f(r1)).toBe('Acme (Root) #10')
      expect(f(r2)).toMatch(/valid until/)
      const r3 = { ...root, id: 12, refid: 'r3', ...until('2031-05-01') }
      const g = label([r2, r3])
      expect(g(r2)).toMatch(/valid until .+ #11$/)
      expect(g(r3)).toMatch(/valid until .+ #12$/)
    })

    it('reads an unreadable end date as none, so the id tells them apart', () => {
      const r1 = { ...root, id: 10, refid: 'r1', valid_to: 'not a date' }
      const r2 = { ...root, id: 11, refid: 'r2', valid_to: 'not a date' }
      const f = label([r1, r2])
      expect([f(r1), f(r2)]).toEqual(['Acme (Root) #10', 'Acme (Root) #11'])
    })

    it('leaves a unique label bare', () => {
      const r1 = { ...root, ...until('2031-05-01') }
      expect(label([r1, mid])(r1)).toBe('Acme (Root)')
    })
  })
})
