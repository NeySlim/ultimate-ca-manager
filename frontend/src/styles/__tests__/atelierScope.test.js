/**
 * The Atelier stylesheets (maquette.css, extensions.css) stay inside the zones drawn with them: every selector
 * under `.atl`, the browser's own styles given back beneath it (scope.css), no variable that nothing sets.
 */
import { describe, it, expect } from 'vitest'
import fs from 'fs'
import path from 'path'
import { parseRules, splitSelectors, declarations } from './cssRules'

const STYLES = path.resolve(__dirname, '..')
const SRC = path.resolve(STYLES, '..')
const PUBLIC = path.resolve(SRC, '../public')
const read = (file) => fs.readFileSync(path.join(STYLES, file), 'utf8')
const scope = parseRules(read('atelier/scope.css'))
// A theme root before the zone: :root[...] or :where(:root[...])
const ROOT = /^(?::where\(:root(?:\[[^\]]*\])*\)|:root(?:\[[^\]]*\])*) /
// The zones that are the page itself: a dialog drawn apart, the sign-in pages, the guide
const ON_SCOPE = new Set(['.atl.atl-island', '.atl.atl-auth', '.atl.guide-app'])

function sources(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (e.isDirectory()) { if (e.name !== '__tests__') sources(path.join(dir, e.name), out) } else if (/\.(jsx?|css)$/.test(e.name)) out.push(path.join(dir, e.name))
  }
  return out
}

describe('the scope of the Atelier stylesheets', () => {
  for (const file of ['atelier/maquette.css', 'atelier/extensions.css']) {
    it(`${file}: every selector sits under .atl`, () => {
      const rules = parseRules(read(file)).filter((r) => !/^(@(font-face|keyframes)|from$|to$|\d+%)/.test(r.sel))
      expect(rules.length).toBeGreaterThan(100)
      const loose = rules.flatMap((r) => splitSelectors(r.sel)).filter((s) => {
        const inner = s.replace(ROOT, '')
        return !/^\.atl([ >+~]|$)/.test(inner) && !ON_SCOPE.has(inner)
      })
      expect(loose).toEqual([])
    })
  }

  it('gives back the hidden attribute under the revert, at its weight and after it', () => {
    // all:revert drops the browser's [hidden] (a presentational hint in Chromium): a hidden panel would show
    const revert = scope.findIndex((r) => /all:revert/.test(r.body))
    const hidden = scope.findIndex((r) => r.sel === '.atl :where([hidden]:not([hidden=until-found]))' && /^display:none;?$/.test(r.body.trim()) && !r.media)
    expect(revert).toBeGreaterThanOrEqual(0)
    expect(hidden).toBeGreaterThan(revert)
  })

  it('takes every descendant but icons back to the browser', () => {
    // the element, its ::before and its ::after; an icon keeps its presentation attributes
    const revert = scope.find((r) => /all:\s*revert/.test(r.body))
    expect(splitSelectors(revert.sel)).toEqual(['', '::before', '::after'].map((pseudo) => `.atl :where(:not(svg,svg *))${pseudo}`))
  })

  it('serves its font file', () => {
    const face = parseRules(read('atelier/maquette.css')).find((r) => r.sel === '@font-face')
    expect(fs.existsSync(path.join(PUBLIC, face.body.match(/url\('\/([^']+)'\)/)[1]))).toBe(true)
  })

  it('reads no variable that nothing sets', () => {
    const files = sources(SRC)
    const text = files.map((f) => fs.readFileSync(f, 'utf8')).join('\n')
    const set = new Set([...text.matchAll(/(--[\w-]+)['"\]]*\s*:/g), ...text.matchAll(/setProperty\('(--[\w-]+)'/g)].map((m) => m[1]))
    const missing = files.filter((f) => f.includes('/styles/') && f.endsWith('.css'))
      .flatMap((f) => parseRules(fs.readFileSync(f, 'utf8'))).flatMap((r) => declarations(r.body))
      .flatMap(([, v]) => [...v.matchAll(/var\((--[\w-]+)\)/g)].map((m) => m[1])).filter((v) => !set.has(v))
    expect([...new Set(missing)]).toEqual([])
  })
})
