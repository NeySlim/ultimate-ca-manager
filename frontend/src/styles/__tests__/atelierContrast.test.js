/**
 * Contrast of the fourteen palettes of tokens.css, on the pairs that tire the eye when they are weak:
 * body text 7:1, muted text 5.5:1, the accent and the state words 4.5:1 on every surface they sit on (page,
 * panel, table header and dock tabs on raised, hovered and selected rows), the borders of the fields and the
 * words of a disabled control 3:1 (WCAG 1.4.11; a disabled control is exempt from 1.4.3, it stays readable here).
 * Atelier draws its surface hierarchy by luminance alone, Aurore by gradient borders and glows; the families
 * of #485 are held to the thresholds of their approved mockup (CONTRASTES.md), on their own surfaces too.
 */
import { describe, it, expect } from 'vitest'
import fs from 'fs'
import path from 'path'
import { parseTokens, paletteDecls, contrast, resolve, hexToRgb, FAMILIES, MODES } from '../../lib/__tests__/themeTokensParser'
import { parseRules, splitSelectors, declarations } from './cssRules'
import { glowField, rgba, over, hex } from './auroreGlow'

const tokens = parseTokens()
const SURFACES = ['bg', 'panel', 'raised', 'hover', 'selected']

const PAIRS = [
  ...SURFACES.map((s) => ['text', s, 7]),
  ...SURFACES.map((s) => ['muted', s, 5.5]),
  // the border of a field and of a button, the focus ring's neighbour, and the words of a disabled one
  ...SURFACES.map((s) => ['control', s, 3]),
  ...['accent', 'good', 'warn', 'bad'].flatMap((c) => SURFACES.map((s) => [c, s, 4.5])),
  ...['bg', 'panel', 'raised'].map((s) => ['warn-fill', s, 3]),
  // the count of the work left on an entry of the side menu
  ['ink', 'warn-fill', 4.5],
  ['good', 'goodbg', 4.5], ['warn', 'warnbg', 4.5], ['bad', 'badbg', 4.5],
]

// The flat families (Atelier, Sunset, Metal, Encre, Phosphore): surfaces stand apart by luminance, dividers show
// without weighing; Aurore and Verre part their surfaces by borders, glows and blur
const STEPPED = new Set(['atelier', 'sunset', 'metal', 'encre', 'phosphore'])
// Metal (steel) and Encre (ink on paper) are neutral grounds by design: no tint asked of them
const NEUTRAL = new Set(['metal', 'encre'])
const ATELIER_STEPS = [
  ['panel', 'bg', 1.15], ['raised', 'panel', 1.12], ['hover', 'panel', 1.2], ['selected', 'panel', 1.3],
  ['line', 'panel', 1.7], ['line', 'raised', 1.4],
]

// Aurore's accents: the gradient's two ends under the active tabs (page, dock), the sorted column (raised header)
// and beside the open row (selected), 3:1; the module icons tinted by family on every ground of the bar,
// the side menu and the palette, 3:1 (WCAG 1.4.11)
const AURORE_PAIRS = [
  ...['grad-a', 'grad-b'].flatMap((c) => ['bg', 'panel', 'raised', 'selected'].map((s) => [c, s, 3])),
  ...['pki', 'protocols', 'governance', 'admin'].flatMap((f) => SURFACES.map((s) => [`fam-${f}`, s, 3])),
  // the avatar's initials on its gradient
  ['on-accent', 'grad-a', 4.5], ['on-accent', 'grad-b', 4.5],
]

// Aurore's rules of the console: the mockup's block (maquette.css), then the product's (adjust.css), which outranks it
const read = (file) => fs.readFileSync(path.resolve(__dirname, file), 'utf8')
const MAQUETTE = parseRules(read('../atelier/maquette.css'))
const ADJUST = parseRules(read('../atelier/adjust.css'))
const DETACHED = parseRules(read('../atelier/detached.css'))
const FAMILY_RULES = parseRules(read('../families.css'))
function auroreRules(rules, mode) {
  return rules.flatMap((r) => splitSelectors(r.sel).map((sel) => ({ ...r, sel }))).filter((r) => {
    if (r.media || !/^:root\[data-theme(\|=aurore|="aurore")\]/.test(r.sel)) return false
    const m = r.sel.match(/^:root\S*\[data-mode="(\w+)"\]/)
    return !m || m[1] === mode
  })
}
const valuesOf = (rules, re, prop) => rules.filter((r) => re.test(r.sel)).flatMap((r) => declarations(r.body))
  .filter(([p]) => p === prop).map(([, v]) => v.replace(/\s+/g, ' '))

// The key figures written in a gradient (--fig-a to --fig-b by tone): the mockup's, then the product's
function figureGradients(mode) {
  const ends = {}
  for (const r of [...auroreRules(MAQUETTE, mode), ...auroreRules(ADJUST, mode)]) {
    for (const [prop, v] of declarations(r.body)) {
      if (prop !== '--fig-a' && prop !== '--fig-b') continue
      const tone = r.sel.match(/\.value\.(warn|bad|good)/)?.[1] || 'plain'
      ends[tone] = { ...ends[tone], [prop]: v }
    }
  }
  return ends
}

// The glass surfaces Aurore lays over its glow (adjust.css): a surface token mixed with transparent
const GLASS = /^color-mix\(in srgb,\s*var\(--(bg|panel|raised|hover|selected)\) ([0-9.]+)%,\s*transparent\)$/
function glassSurfaces(mode) {
  // the light rules come after the shared ones: the last value for an element and a property holds
  const out = new Map()
  for (const r of auroreRules(ADJUST, mode)) {
    for (const [prop, v] of declarations(r.body)) {
      if (['--surf', 'background', 'background-color'].includes(prop)) out.set(`${r.sel.replace(/^:root\S*/, '')}|${prop}`, { sel: r.sel, value: v })
    }
  }
  return [...out.values()].filter((g) => GLASS.test(g.value))
}
// Every colour a glass surface can take over the glow, one per point of the layer
const glassOver = (field, value, t) => field.map((g) => over(rgba(value, t), g))
const worst = (fg, colours) => Math.min(...colours.map((c) => contrast(fg, hex(c))))

// color-mix(in srgb, a p, b): each channel weighted in sRGB (a transparent veil is read over the panel)
function mixHex(a, b, p) {
  const [x, y] = [hexToRgb(a), hexToRgb(b)]
  return `#${x.map((v, i) => Math.round(v * p + y[i] * (1 - p)).toString(16).padStart(2, '0')).join('')}`
}

function saturation(hex) {
  const [r, g, b] = hexToRgb(hex).map((v) => v / 255)
  const max = Math.max(r, g, b)
  const min = Math.min(r, g, b)
  const l = (max + min) / 2
  return max === min ? 0 : (max - min) / (1 - Math.abs(2 * l - 1))
}

// The controls of the console, whatever the palette: what the tokens above are measured for
describe('the controls', () => {
  // the last value a plain selector gets, the adjustments after the stylesheet they amend
  const last = (sel, prop) => [...MAQUETTE, ...ADJUST].filter((r) => !r.media && splitSelectors(r.sel).some((s) => s.replace(/^:root /, '') === sel))
    .flatMap((r) => declarations(r.body)).filter(([p]) => p === prop || (prop === 'border-color' && p === 'border')).map(([, v]) => v).pop()

  it('draw their edge with --control: buttons, icon buttons, fields, the page size', () => {
    for (const sel of ['.atl .btn', '.atl .icon-btn', '.atl .segmented', '.atl select']) expect(last(sel, 'border-color'), sel).toMatch(/var\(--control\)/)
    // no paler edge of its own
    expect(last('.atl .table-footer select', 'border-color')).toBeUndefined()
  })

  it('leave no theme a paler edge on its buttons', () => {
    const pale = [...MAQUETTE, ...ADJUST, ...FAMILY_RULES].filter((r) => /\.btn:not\(\.primary\)/.test(r.sel) && !/disabled/.test(r.sel))
      .flatMap((r) => declarations(r.body)).filter(([p, v]) => p === 'border-color' && !/var\(--(control|text)\)/.test(v))
    expect(pale).toEqual([])
  })

  it('stay readable when disabled: a colour measured above, never a veil over the whole button', () => {
    expect(last('.atl button:disabled', 'opacity')).toBe('1')
    expect(last('.atl button:disabled', 'color')).toBe('var(--control)')
    const veiled = [...MAQUETTE, ...ADJUST].filter((r) => /disabled/.test(r.sel) && declarations(r.body).some(([p, v]) => p === 'opacity' && Number(v) < 1))
    const undone = (r) => splitSelectors(r.sel).every((s) => last(s.replace(/^:root /, ''), 'opacity') === '1')
    expect(veiled.filter((r) => !undone(r)).map((r) => r.sel)).toEqual([])
  })
})

describe('contrast of the palettes', () => {
  for (const family of FAMILIES) {
    for (const mode of MODES) {
      const key = `${family}-${mode}`
      const t = tokens[key]
      describe(key, () => {
        for (const [fg, bg, min] of PAIRS) {
          it(`${fg} on ${bg} >= ${min}`, () => {
            expect(contrast(t[fg], t[bg])).toBeGreaterThanOrEqual(min)
          })
        }
        if (STEPPED.has(family)) {
          for (const [fg, bg, min] of ATELIER_STEPS) {
            it(`${fg} against ${bg} >= ${min}`, () => {
              expect(contrast(t[fg], t[bg])).toBeGreaterThanOrEqual(min)
            })
          }
        }
        if (family === 'aurore') {
          for (const [fg, bg, min] of AURORE_PAIRS) {
            it(`${fg} on ${bg} >= ${min}`, () => {
              expect(contrast(t[fg], t[bg])).toBeGreaterThanOrEqual(min)
            })
          }
          it('writes a technical value and a row\'s action 7:1, muted text 4.5:1, on their veil of the accent', () => {
            const veils = ['.code-value', '.btn-sm'].flatMap((cls) => valuesOf(auroreRules(ADJUST, mode), new RegExp(`\\${cls}$`), 'background'))
            expect(veils).toHaveLength(2)
            for (const veil of veils) {
              const m = veil.match(/^color-mix\(in srgb,\s*var\(--accent\) ([0-9.]+)%,\s*(?:var\(--panel\)|transparent)\)$/)
              expect(m, veil).not.toBeNull()
              const ground = mixHex(t.accent, t.panel, Number(m[1]) / 100)
              expect(contrast(t.text, ground)).toBeGreaterThanOrEqual(7)
              expect(contrast(t.muted, ground)).toBeGreaterThanOrEqual(4.5)
            }
          })
          // read on first use: a spot the field cannot read fails its tests, not the file
          let fieldCache
          const lazy = { get field() { return (fieldCache ??= glowField(t, mode)) } }
          const glass = glassSurfaces(mode)
          it('writes each key figure in a gradient whose two ends hold 4.5:1 on the card, at rest and hovered, and on the page', () => {
            const tones = figureGradients(mode)
            expect(Object.keys(tones).sort()).toEqual(['bad', 'good', 'plain', 'warn'])
            const grounds = [...['panel', 'hover'].map((s) => [hexToRgb(t[s])]), lazy.field, ...glass.map((g) => glassOver(lazy.field, g.value, t))]
            for (const [tone, ends] of Object.entries(tones)) {
              for (const end of [ends['--fig-a'] ?? tones.plain['--fig-a'], ends['--fig-b'] ?? tones.plain['--fig-b']]) {
                const fg = resolve(end, t)
                for (const g of grounds) expect(worst(fg, g), `${tone} ${end}`).toBeGreaterThanOrEqual(4.5)
              }
            }
          })
          it('keeps text 7:1, muted text and the accent 4.5:1 at the worst point of the glow', () => {
            expect(worst(t.text, lazy.field)).toBeGreaterThanOrEqual(7)
            expect(worst(t.muted, lazy.field)).toBeGreaterThanOrEqual(4.5)
            expect(worst(t.accent, lazy.field)).toBeGreaterThanOrEqual(4.5)
          })
          it('keeps text 7:1 and muted text 4.5:1 on each glass surface, over the worst point of the glow', () => {
            // the panels, the table, the dock and the bars, at rest and hovered
            expect(glass.map((g) => g.sel).join(' ')).toMatch(/\.panel/)
            expect(glass.map((g) => g.sel).join(' ')).toMatch(/\.masthead/)
            for (const g of glass) {
              const seen = glassOver(lazy.field, g.value, t)
              expect(worst(t.text, seen), `text on ${g.sel}`).toBeGreaterThanOrEqual(7)
              expect(worst(t.muted, seen), `muted on ${g.sel}`).toBeGreaterThanOrEqual(4.5)
            }
          })
          it('keeps text 7:1 and muted text 4.5:1 on a hovered row of a glass table, its tint over the glow', () => {
            const tints = auroreRules(ADJUST, mode).filter((r) => /tbody tr:not\(\.opened\):not\(\.checked\):hover$/.test(r.sel))
              .flatMap((r) => declarations(r.body)).filter(([p]) => p === 'background')
              .map(([, v]) => v.match(/^linear-gradient\(90deg,(color-mix\(.*?,transparent\)),transparent [0-9]+%\)$/)?.[1])
            expect(tints.length).toBeGreaterThan(0)
            const table = glass.filter((g) => /\.table-container/.test(g.sel))
            expect(table.length).toBeGreaterThan(0)
            for (const tint of tints) {
              for (const g of table) {
                const seen = glassOver(lazy.field, g.value, t).map((c) => over(rgba(tint, t), c))
                expect(worst(t.text, seen), tint).toBeGreaterThanOrEqual(7)
                expect(worst(t.muted, seen), tint).toBeGreaterThanOrEqual(4.5)
              }
            }
          })
          it('keeps text 7:1 and muted text 4.5:1 on the open row, at both ends of its tint', () => {
            const open = valuesOf(auroreRules(ADJUST, mode), /tbody tr\.opened$/, 'background').pop()
            const m = open.match(/^linear-gradient\(90deg, ?(color-mix\(.*\)), ?var\(--selected\) [0-9]+%\)$/)
            expect(m, open).not.toBeNull()
            for (const ground of [resolve(m[1], t), t.selected]) {
              expect(contrast(t.text, ground)).toBeGreaterThanOrEqual(7)
              expect(contrast(t.muted, ground)).toBeGreaterThanOrEqual(4.5)
              expect(contrast(t.accent, ground)).toBeGreaterThanOrEqual(4.5)
            }
          })
          // pills sit in the panels, the table, the dock and the bars; the tab counters on the page mix with --bg (opaque)
          it('writes the state pills 4.5:1 on their own tint, over each glass surface', () => {
            const tints = valuesOf(auroreRules(ADJUST, mode), /:is\(\.chip:not\(\.filter-chip\),\.badge,\.counter,\.queue-kind\)$/, 'background')
            expect(tints.length).toBeGreaterThan(0)
            const p = Number(tints.pop().match(/^color-mix\(in srgb, ?currentColor ([0-9.]+)%, ?transparent\)$/)[1]) / 100
            const grounds = glass.map((g) => glassOver(lazy.field, g.value, t))
            for (const tone of ['accent', 'good', 'warn', 'bad']) {
              for (const g of grounds) {
                expect(worst(t[tone], g.map((c) => over({ rgb: hexToRgb(t[tone]), a: p }, c))), tone).toBeGreaterThanOrEqual(4.5)
              }
            }
          })
          // a pill or a count on the selection (a checked or open row, the chain's box, the pressed queue chip)
          it('writes a pill or a count 4.5:1 on its tint over the selection ground', () => {
            const tints = valuesOf(auroreRules(ADJUST, mode), /:is\(tr\.checked,tr\.opened,\.chain-box,\.queue-chip\[aria-pressed=true\]\) :is\(\.badge,\.counter\)$/, 'background')
            const shared = valuesOf(auroreRules(ADJUST, mode), /:is\(\.chip:not\(\.filter-chip\),\.badge,\.counter,\.queue-kind\)$/, 'background')
            const value = (tints.length ? tints : shared).pop()
            const p = Number(value.match(/^color-mix\(in srgb, ?currentColor ([0-9.]+)%, ?transparent\)$/)[1]) / 100
            // the open row starts darker than the selection: its tint mixes the glow in
            const open = valuesOf(auroreRules(ADJUST, mode), /tbody tr\.opened$/, 'background').pop().match(/^linear-gradient\(90deg, ?(color-mix\(.*\)), ?var/)[1]
            for (const tone of ['accent', 'good', 'warn', 'bad']) {
              for (const seat of [t.selected, resolve(open, t)]) {
                const ground = over({ rgb: hexToRgb(t[tone]), a: p }, hexToRgb(seat))
                expect(contrast(t[tone], hex(ground)), `${tone} on ${seat}`).toBeGreaterThanOrEqual(4.5)
              }
            }
          })
          it('writes the brand word in one colour that holds 3:1 (large text) on the bar\'s glass', () => {
            const brand = auroreRules(ADJUST, mode).filter((r) => /\.brand strong$/.test(r.sel)).flatMap((r) => declarations(r.body))
            expect(brand.some(([p, v]) => /^background/.test(p) && /gradient/.test(v))).toBe(false)
            const colour = brand.filter(([p]) => p === 'color').map(([, v]) => v).pop()
            const ref = /^var\(--([a-z-]+)\)$/.exec(colour)
            expect(ref).not.toBeNull()
            const bar = glass.filter((g) => /\.masthead/.test(g.sel)).map((g) => glassOver(lazy.field, g.value, t))
            expect(bar.length).toBeGreaterThan(0)
            for (const g of bar) expect(worst(t[ref[1]], g), ref[1]).toBeGreaterThanOrEqual(3)
          })
        }
        // the comparison: a line that differs on a light ground, its shared list elements muted, "+" in the accent
        it('keeps text 7:1, muted text 4.5:1 and the accent 3:1 on a differing line of the comparison', () => {
          const ground = valuesOf(DETACHED, /\.compare-view \.compare-table tr\.different td$/, 'background').pop()
          expect(ground).toMatch(/^color-mix\(/)
          const g = resolve(ground, t)
          expect(contrast(t.text, g)).toBeGreaterThanOrEqual(7)
          expect(contrast(t.muted, g)).toBeGreaterThanOrEqual(4.5)
          expect(contrast(t.accent, g)).toBeGreaterThanOrEqual(3)
        })
        if (!NEUTRAL.has(family)) {
          it('tints the page and the raised surfaces instead of a neutral grey', () => {
            for (const s of ['bg', 'raised']) expect(saturation(t[s]), s).toBeGreaterThanOrEqual(0.25)
          })
        }
        if (mode === 'dark') {
          it('puts no pure white on pure black', () => {
            expect(t.text).not.toBe('#ffffff')
            for (const s of SURFACES) expect(t[s], s).not.toBe('#000000')
          })
        }
      })
    }
  }
})

// The five families of #485 (styles/families.css): what each draws beyond the shared tokens, measured as the
// approved mockup measured it (contrastes.js): its own surfaces, its primary button, Metal's brushing, the
// scan lines of Phosphore, Verre's glass over each point of its coloured ground before the blur.
const DECLS = paletteDecls()
const NEW_FAMILIES = ['sunset', 'metal', 'verre', 'encre', 'phosphore']
const RGBA = /rgba\(\s*(\d+),\s*(\d+),\s*(\d+),\s*([0-9.]+)\s*\)/g
const hexOf = (rgb) => `#${rgb.map((v) => Math.round(v).toString(16).padStart(2, '0')).join('')}`
const veil = (colour, a, ground) => mixHex(colour, ground, a)

function primaryRule(family) {
  const body = FAMILY_RULES.filter((r) => !r.media && splitSelectors(r.sel).includes(`:root[data-theme="${family}"] .atl .btn.primary`))
    .flatMap((r) => declarations(r.body))
  const colour = body.filter(([p]) => p === 'color').map(([, v]) => v).pop()
  const ground = body.filter(([p]) => p === 'background').map(([, v]) => v).pop()
  return { colour, ground }
}

describe('the five families of #485', () => {
  it('are all in the contrast lists', () => {
    expect(FAMILIES).toEqual(['atelier', 'aurore', ...NEW_FAMILIES])
  })
  for (const family of NEW_FAMILIES) {
    for (const mode of MODES) {
      const key = `${family}-${mode}`
      const t = tokens[key]
      const d = DECLS[key]
      describe(key, () => {
        it('writes its primary button in its own token, 4.5:1 on each end of its ground, the ends 3:1 on the surfaces', () => {
          const { colour, ground } = primaryRule(family)
          expect(colour, 'the primary text is a token, not the Atelier literal of maquette.css').toMatch(/^var\(--[a-z-]+\)$/)
          const text = resolve(colour, d)
          const stops = [...ground.matchAll(/var\(--([a-z-]+)\)/g)].map((m) => resolve(`var(--${m[1]})`, d))
          expect(stops.length).toBeGreaterThan(0)
          for (const stop of stops) {
            expect(contrast(text, stop), `${colour} on ${stop}`).toBeGreaterThanOrEqual(4.5)
            for (const s of ['bg', 'panel', 'raised', 'selected']) expect(contrast(stop, t[s]), `${stop} on ${s}`).toBeGreaterThanOrEqual(3)
          }
        })
        const own = Object.entries(d).filter(([k, v]) => k.startsWith('x-') && /^#[0-9a-f]{6}$/i.test(v))
        if (own.length) {
          it(`keeps text 7:1, muted 5.5:1 and the accent 4.5:1 on its own surfaces (${own.map(([k]) => k).join(', ')})`, () => {
            for (const [k, v] of own) {
              expect(contrast(t.text, v), k).toBeGreaterThanOrEqual(7)
              expect(contrast(t.muted, v), k).toBeGreaterThanOrEqual(5.5)
              expect(contrast(t.accent, v), k).toBeGreaterThanOrEqual(4.5)
            }
          })
        }
        if (family === 'sunset') {
          it('writes the current entry of the side menu 4.5:1 on its tint', () => {
            const tint = FAMILY_RULES.filter((r) => /^:root\[data-theme="sunset"\](\[data-mode="(\w+)"\])? \.atl \.side-link\[aria-current\]$/.test(r.sel) && !r.sel.includes(mode === 'light' ? '"dark"' : '"light"'))
              .flatMap((r) => declarations(r.body)).filter(([p]) => p === 'background').map(([, v]) => v).pop()
            const [, token, p] = tint.match(/^color-mix\(in srgb,var\(--([a-z-]+)\) (\d+)%,transparent\)$/)
            for (const c of ['accent', 'text']) expect(contrast(t[c], mixHex(d[token], t.panel, Number(p) / 100)), c).toBeGreaterThanOrEqual(4.5)
          })
        }
        if (d.brush) {
          it('keeps text 7:1 and muted 4.5:1 under the brushing, its light and its dark lines stacked at worst', () => {
            const lines = [...d.brush.matchAll(RGBA)].map((m) => ({ rgb: [m[1], m[2], m[3]].map(Number), a: Number(m[4]) }))
            const veils = ['#ffffff', '#000000'].map((c) => [c, lines.filter((l) => hexOf(l.rgb) === c).reduce((sum, l) => sum + l.a, 0)])
            expect(veils.every(([, a]) => a > 0)).toBe(true)
            const grounds = ['panel', 'raised', 'selected'].map((s) => t[s]).concat(own.map(([, v]) => v))
            for (const [c, a] of veils) {
              for (const g of grounds) {
                expect(contrast(t.text, veil(c, a, g)), `${c} ${a} on ${g}`).toBeGreaterThanOrEqual(7)
                expect(contrast(t.muted, veil(c, a, g)), `${c} ${a} on ${g}`).toBeGreaterThanOrEqual(4.5)
              }
            }
          })
        }
        const scan = d.scan && d.scan.match(/^rgba\(0, 0, 0, ([0-9.]+)\)$/)
        if (scan) {
          it('keeps text 7:1 and muted 4.5:1 on a scan line, text and ground darkened together', () => {
            const a = Number(scan[1])
            for (const s of ['bg', 'panel', 'selected']) {
              const g = veil('#000000', a, t[s])
              expect(contrast(veil('#000000', a, t.text), g), s).toBeGreaterThanOrEqual(7)
              expect(contrast(veil('#000000', a, t.muted), g), s).toBeGreaterThanOrEqual(4.5)
            }
          })
        }
        if (d['x-blob-1']) {
          it('holds every pair on the glass, each surface composed over the bare ground, each blob and each pair of blobs', () => {
            const blobs = ['x-blob-1', 'x-blob-2', 'x-blob-3'].map((k) => [...d[k].matchAll(RGBA)][0]).map((m) => [hexOf([m[1], m[2], m[3]].map(Number)), Number(m[4])])
            const pct = (k) => Number(d[k].replace('%', '')) / 100
            const samples = [t.bg, ...blobs.map(([c, a]) => veil(c, a, t.bg))]
            blobs.forEach(([c, a], i) => blobs.forEach(([c2, a2], j) => { if (j > i) samples.push(veil(c2, a2, veil(c, a, t.bg))) }))
            expect(samples).toHaveLength(7)
            for (const g of samples) {
              // the page's own text (title, tabs) sits on the bare ground
              expect(contrast(t.text, g)).toBeGreaterThanOrEqual(7)
              expect(contrast(t.muted, g)).toBeGreaterThanOrEqual(4.5)
              expect(contrast(t.accent, g)).toBeGreaterThanOrEqual(3)
              const seen = {
                panel: veil(t.panel, pct('glass-a'), g), raised: veil(t.raised, pct('glass-r'), g), masthead: veil(t.panel, pct('glass-m'), g),
                hover: veil(t.hover, pct('glass-a'), g), selected: veil(t.selected, pct('glass-a'), g),
              }
              for (const [k, v] of Object.entries(seen)) {
                expect(contrast(t.text, v), `text on ${k}`).toBeGreaterThanOrEqual(7)
                expect(contrast(t.muted, v), `muted on ${k}`).toBeGreaterThanOrEqual(4.5)
              }
              for (const k of ['panel', 'raised', 'masthead']) {
                expect(contrast(t.accent, seen[k]), `accent on ${k}`).toBeGreaterThanOrEqual(3)
                expect(contrast(t.control, seen[k]), `control on ${k}`).toBeGreaterThanOrEqual(3)
              }
              expect(contrast(t.accent, seen.selected)).toBeGreaterThanOrEqual(4.5)
              for (const tone of ['good', 'warn', 'bad']) expect(contrast(t[tone], seen.panel), tone).toBeGreaterThanOrEqual(3)
            }
          })
          it('falls back to opaque surfaces without blur or under reduced transparency', () => {
            const fallbacks = FAMILY_RULES.filter((r) => /prefers-reduced-transparency:reduce|@supports not/.test(r.media))
            expect(fallbacks.map((r) => r.media).join(' ')).toMatch(/@supports not[\s\S]*prefers-reduced-transparency/)
            for (const media of ['@supports not', 'prefers-reduced-transparency']) {
              const rules = fallbacks.filter((r) => r.media.includes(media))
              const vars = Object.fromEntries(rules.flatMap((r) => declarations(r.body)))
              expect(vars, media).toMatchObject({ '--glass-a': '100%', '--glass-r': '100%', '--glass-m': '100%' })
              // the opaque value outranks the token block: same weight, loaded after it
              expect(rules.some((r) => r.sel === ':root[data-theme="verre"][data-mode]'), media).toBe(true)
              expect(rules.some((r) => /body:before/.test(r.sel) && /display:none/.test(r.body)), media).toBe(true)
            }
            // opaque, nothing left to blur under reduced transparency
            const reduced = fallbacks.filter((r) => r.media.includes('prefers-reduced-transparency'))
            expect(reduced.some((r) => /\.masthead/.test(r.sel) && /\.panel/.test(r.sel) && /(^|;)backdrop-filter:none/.test(r.body))).toBe(true)
          })
          it('keeps the --control border (3:1) on its buttons, selects and fields, never the light rim alone', () => {
            const control = FAMILY_RULES.filter((r) => !r.media && /(^|;)border-color:var\(--control\)/.test(r.body) && r.sel.startsWith(':root[data-theme="verre"]'))
            const sel = control.map((r) => r.sel).join(' ')
            for (const kind of ['.btn:not(.primary)', 'select', 'input:not([type=checkbox])', 'textarea']) expect(sel, kind).toContain(kind)
          })
          // the scroll cost measured on a list of 200 rows, CPU slowed four times: the top bar and the cards only
          it('blurs the top bar and the cards only', () => {
            const blurred = FAMILY_RULES.filter((r) => !r.media && /(^|;)backdrop-filter:blur/.test(r.body))
              .flatMap((r) => splitSelectors(r.sel)).filter((sel) => sel.startsWith(':root[data-theme="verre"]'))
            expect(blurred.sort()).toEqual([':root[data-theme="verre"] .atl .masthead', ':root[data-theme="verre"] .atl .panel'])
          })
        }
      })
    }
  }
})
