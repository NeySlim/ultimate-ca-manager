/**
 * The wide layout starts above 800 px, a fractional width included (a zoomed window): `min-width:801px`
 * leaves 800 to 801 px to neither layout. The wide rules are written `not all and (max-width:800px)`.
 * Chromium sizes a page and a frame in whole CSS pixels: no browser test can open a fractional viewport.
 */
import { describe, it, expect } from 'vitest'
import fs from 'fs'
import path from 'path'

const SRC = path.resolve(__dirname, '../..')
const read = (file) => fs.readFileSync(file, 'utf8')
const NARROW_GAP = /min-width:\s*801px/
const WIDE = '@media not all and (max-width:800px)'

function sheets(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const file = path.join(dir, entry.name)
    if (entry.isDirectory()) { if (!['__tests__', 'node_modules'].includes(entry.name)) sheets(file, out) }
    else if (entry.name.endsWith('.css')) out.push(file)
  }
  return out
}

describe('the wide layout above 800 px', () => {
  it('is written the same way everywhere, never as min-width:801px', () => {
    const own = sheets(SRC)
    expect(own.length).toBeGreaterThan(8)
    expect(own.filter((file) => NARROW_GAP.test(read(file))).map((file) => path.relative(SRC, file))).toEqual([])
    expect(own.filter((file) => read(file).includes(WIDE)).length).toBeGreaterThan(1)
  })
})
