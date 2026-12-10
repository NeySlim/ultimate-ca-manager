import { describe, it, expect } from 'vitest'
import { caOptionLabeler } from '../caSelection'

const tr = (key, o = {}) => ({
  'cas.level.root': 'Root',
  'cas.level.intermediate': 'Intermediate',
  'cas.level.intermediateN': `Intermediate, level ${o.level}`,
  'cas.level.option': `${o.name} (${o.kind})`,
  'cas.level.optionUnder': `${o.name} (${o.kind}, under ${o.parent})`,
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
})
