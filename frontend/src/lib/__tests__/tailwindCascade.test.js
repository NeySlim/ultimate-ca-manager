/**
 * Tailwind 4 kept in the cascade of the 3.x build: preflight, the base rules and the utilities are
 * unlayered and in that order, ahead of the hand-written rules, so a mockup rule wins or loses on
 * weight and order as before; the theme keeps the 3.x breakpoints, line heights and hover.
 */
import { describe, it, expect } from 'vitest'
import path from 'path'
import postcss from 'postcss'
import { buildTailwindCss } from '../../test/tailwind'

const SRC = path.resolve(__dirname, '../..')
const CANDIDATES = ['p-2', 'text-sm', 'hover:bg-bg-tertiary', 'lg:grid-cols-2', 'sr-only', 'border-3', 'outline-hidden']

const root = postcss.parse(await buildTailwindCss(path.join(SRC, 'index.css'), CANDIDATES))
const top = root.nodes.filter((n) => n.type === 'rule' || n.type === 'atrule')
const at = (selector) => top.findIndex((n) => n.type === 'rule' && n.selectors.includes(selector))
const rule = (selector) => {
  let found = null
  root.walkRules((r) => { if (!found && r.selectors.includes(selector)) found = r })
  return found
}
const decl = (r, prop) => r?.nodes.find((d) => d.type === 'decl' && d.prop === prop)?.value

describe('Tailwind cascade', () => {
  it('keeps the placeholder color-mix() on currentColor away from Safari 16 (tailwindcss#17194)', () => {
    const found = []
    const ancestors = (n) => { const all = []; for (let p = n.parent; p; p = p.parent) all.push(p); return all }
    root.walkDecls((d) => {
      const up = ancestors(d)
      if (!/placeholder/.test(up.find((p) => p.selector)?.selector || '') || !/color-mix\([^)]*currentcolor/i.test(d.value)) return
      found.push(up.some((p) => p.type === 'atrule' && p.name === 'supports' && p.params.includes('contain-intrinsic-size')))
    })
    expect(found.length).toBeGreaterThan(0)
    expect(found.every(Boolean)).toBe(true)
  })

  it('leaves preflight, base rules and utilities out of any cascade layer', () => {
    const layered = []
    root.walkAtRules('layer', (a) => { if (a.nodes) a.walkRules((r) => { layered.push(`${a.params} ${r.selector}`) }) })
    // Only the theme variables and the @property fallbacks may sit in a layer: they set custom properties
    expect(layered.filter((l) => !/^(theme|properties) /.test(l))).toEqual([])
  })

  it('orders preflight, then the base rules, then the utilities, then the hand-written rules', () => {
    const preflight = at('hr'), base = at('input[type="checkbox"]'), utility = at('.p-2'), handWritten = at('.font-mono')
    expect([preflight, base, utility, handWritten].every((i) => i >= 0)).toBe(true)
    expect(preflight).toBeLessThan(base)
    expect(base).toBeLessThan(utility)
    expect(utility).toBeLessThan(handWritten)
  })

  it('keeps the 3.x preflight, which leaves buttons their pointer and every element its own margin', () => {
    expect(decl(rule('[role="button"]'), 'cursor')).toBe('pointer')
    expect(rule('*')?.nodes.some((d) => d.prop === 'margin')).toBe(false)
  })

  it('keeps the 3.x theme: px breakpoints, rem line heights, hover on every pointer', () => {
    const media = []
    root.walkRules('.lg\\:grid-cols-2', (r) => media.push(r.parent.params))
    expect(media).toEqual(['(width >= 1024px)'])
    expect(decl(rule('.text-sm'), 'line-height')).toBe('var(--tw-leading, 1.25rem)')
    const hover = []
    root.walkRules('.hover\\:bg-bg-tertiary:hover', (r) => hover.push(r.parent.type === 'root' ? 'root' : r.parent.params))
    expect(hover.length).toBeGreaterThan(0)
    expect(hover.filter((h) => h !== 'root')).toEqual([])
  })

  it('writes sr-only with clip and generates no border-3, as Tailwind 3 did', () => {
    let srOnly = 0
    root.walkRules('.sr-only', (r) => { srOnly++; expect(decl(r, 'clip')).toBe('rect(0, 0, 0, 0)') })
    expect(srOnly).toBe(1)
    expect(rule('.border-3')).toBeNull()
  })
})
