/**
 * The wide layout starts above 800 px, a fractional width included (a zoomed window): `min-width:801px`
 * leaves 800 to 801 px to neither layout. The mockup's copied rules keep that form (maquette.css), so
 * each is carried again under `not all and (max-width:800px)` (extensions.css); no other stylesheet uses it.
 * Chromium sizes a page and a frame in whole CSS pixels: no browser test can open a fractional viewport.
 */
import { describe, it, expect } from 'vitest'
import fs from 'fs'
import path from 'path'
import { parseRules } from './atelierCopy'

const SRC = path.resolve(__dirname, '../..')
const read = (file) => fs.readFileSync(file, 'utf8')
const NARROW_GAP = /min-width:\s*801px/
const WIDE = '@media not all and (max-width:800px)'
const norm = (s) => s.replace(/\s+/g, '').replace(/;}/g, '}').replace(/;$/, '')

function sheets(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const file = path.join(dir, entry.name)
    if (entry.isDirectory()) { if (!['__tests__', 'node_modules'].includes(entry.name)) sheets(file, out) }
    else if (entry.name.endsWith('.css')) out.push(file)
  }
  return out
}

describe('the wide layout above 800 px', () => {
  it('carries every copied min-width:801px rule again for a width between 800 and 801 px', () => {
    const copied = parseRules(read(path.join(SRC, 'styles/atelier/maquette.css'))).filter((r) => NARROW_GAP.test(r.media))
    expect(copied.length).toBeGreaterThan(0)
    const carried = new Set(parseRules(read(path.join(SRC, 'styles/atelier/extensions.css')))
      .filter((r) => r.media === WIDE).map((r) => `${r.sel}{${norm(r.body)}}`))
    expect(copied.map((r) => `${r.sel}{${norm(r.body)}}`).filter((rule) => !carried.has(rule))).toEqual([])
  })

  it('is written nowhere else as min-width:801px', () => {
    const own = sheets(SRC).filter((file) => !file.endsWith(path.join('atelier', 'maquette.css')))
    expect(own.filter((file) => NARROW_GAP.test(read(file))).map((file) => path.relative(SRC, file))).toEqual([])
  })
})
