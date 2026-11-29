/**
 * The theme is a set of CSS variables declared in `styles/tokens.css` (selected
 * by data-theme / data-mode) and `index.css`, exposed to Tailwind by the `@theme` block of `index.css`. A class or a
 * `var(--x)` that names a token nobody declared produces no CSS at all: the
 * colour silently does not render, and nothing in the build complains.
 * `DESIGN_SYSTEM.md` documents the tokens this test accepts.
 */
import { describe, it, expect } from 'vitest'
import fs from 'fs'
import path from 'path'
import postcss from 'postcss'
import { buildTailwindCss } from '../../test/tailwind'

const SRC = path.resolve(__dirname, '../..')
const INDEX_CSS = fs.readFileSync(path.join(SRC, 'index.css'), 'utf8')

function sourceFiles(dir, exts, acc = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) {
      if (entry.name === '__tests__' || entry.name === 'node_modules') continue
      sourceFiles(full, exts, acc)
    } else if (exts.test(entry.name)) {
      acc.push(full)
    }
  }
  return acc
}

function collect(files, regex, pick) {
  const used = new Map()
  for (const file of files) {
    fs.readFileSync(file, 'utf8').split('\n').forEach((line, i) => {
      for (const m of line.matchAll(regex)) {
        const key = pick(m)
        if (key === null) continue
        if (!used.has(key)) used.set(key, [])
        used.get(key).push(`${path.relative(SRC, file)}:${i + 1}`)
      }
    })
  }
  return used
}

function report(used, declared) {
  return [...used.keys()]
    .filter((key) => !declared.has(key))
    .map((key) => `${key} — used at ${used.get(key).slice(0, 5).join(', ')}`)
}

/** `--x:` in tokens.css, index.css or an inline style. */
function declaredVariables(files) {
  const found = new Set()
  for (const file of files) {
    for (const m of fs.readFileSync(file, 'utf8').matchAll(/--([a-zA-Z0-9-]+)['"]?\s*:/g)) found.add(m[1])
  }
  // Tailwind's own gradient and ring internals
  found.add('tw-gradient-to').add('tw-gradient-from').add('tw-gradient-stops')
  // Set in a style attribute by the Atelier mockup's markup, which the copy of its stylesheet
  // (styles/atelier/maquette.css) reads; a zone drawing that markup sets it the same way
  found.add('weeks')
  return found
}

/** The class names a stylesheet's selectors name, unescaped. */
function selectorClasses(root) {
  const found = new Set()
  root.walkRules((rule) => {
    for (const m of rule.selector.matchAll(/\.((?:\\.|[a-zA-Z0-9_-])+)/g)) found.add(m[1].replace(/\\(.)/g, '$1'))
  })
  return found
}

/** Every class selector hand-written in index.css. */
function handWrittenClasses() {
  const found = new Set()
  for (const m of INDEX_CSS.matchAll(/\.((?:[a-zA-Z0-9_-]+\\:)*[a-zA-Z0-9_-]+)/g)) {
    found.add(m[1].replace(/\\/g, ''))
  }
  return found
}

const UTILITIES = '(?:bg|text|border(?:-[lrtbxy])?|ring-offset|ring|divide|from|via|to|outline|fill|stroke|placeholder|caret|decoration)'
const TOKEN = '(?:accent|status|bg|text|border)(?:-[a-z0-9]+)*'
// A colour utility whose colour is one of our token families, with its variants
// (`hover:`) and an optional Tailwind `/opacity` suffix.
const COLOR_CLASS = new RegExp(
  `(?<![a-zA-Z0-9_\\-\\[$])((?:[a-z][a-z0-9-]*:)*)(${UTILITIES}-${TOKEN})(/[0-9]+)?(?![a-zA-Z0-9_\\-\\[$])`,
  'g'
)

describe('design tokens', () => {
  const jsFiles = sourceFiles(SRC, /\.jsx?$/)
  const styleFiles = sourceFiles(SRC, /\.(jsx?|css)$/)

  // A `var(--x, fallback)` renders its fallback, so only the bare form is checked.
  const BARE_VAR = /var\(\s*--([a-zA-Z0-9-]+)\s*\)/g

  it('every var(--x) read in the source is declared by tokens.css or index.css', () => {
    const used = collect(styleFiles, BARE_VAR, (m) => m[1])
    const undeclared = report(used, declaredVariables(styleFiles))
    expect(
      undeclared,
      `These variables are never set; the colour they promise never renders:\n  ${undeclared.join('\n  ')}`
    ).toEqual([])
  })

  it('every token-coloured class resolves to a Tailwind colour or a hand-written rule', async () => {
    const candidates = [...collect(jsFiles, COLOR_CLASS, (m) => m[0]).keys()]
    // index.css as the build compiles it: Tailwind's classes for these names and the hand-written rules
    const built = selectorClasses(postcss.parse(await buildTailwindCss(path.join(SRC, 'index.css'), candidates)))
    const classes = handWrittenClasses()
    const used = collect(jsFiles, COLOR_CLASS, (m) => {
      const [whole, variants, base, opacity] = m
      if (/-op[0-9]+$/.test(base)) return null // covered by opacityClasses.test.js
      // `/NN` would mix in oklab where the -opNN helpers mix in srgb: the helpers are the one way to fade a token
      if (opacity) return whole
      if (built.has(whole) || classes.has(base) || classes.has(whole)) return null
      return variants + base
    })
    const unresolved = report(used, new Set())
    expect(
      unresolved,
      `These classes produce no CSS; use a declared token or an -opNN helper:\n  ${unresolved.join('\n  ')}`
    ).toEqual([])
  })

  it('scans a non-trivial amount of source, so the checks above cannot silently pass', () => {
    expect(declaredVariables(styleFiles).size).toBeGreaterThan(60)
    expect(handWrittenClasses().size).toBeGreaterThan(200)
    expect(collect(styleFiles, BARE_VAR, (m) => m[1]).size).toBeGreaterThan(50)
    // Colour utilities fall as components move to the mockup's rules; the floor asks that some are found
    expect(collect(jsFiles, COLOR_CLASS, (m) => m[2]).size).toBeGreaterThan(10)
  })
})

describe('compatibility aliases', () => {
  const TOKENS_CSS = fs.readFileSync(path.join(SRC, 'styles/tokens.css'), 'utf8')

  it('tokens.css declares every legacy colour name the Tailwind theme reads', () => {
    const wanted = new Set()
    for (const m of INDEX_CSS.matchAll(/^\s*--color-[a-z0-9-]+:\s*var\(--([a-z0-9-]+)\)/gm)) wanted.add(m[1])
    expect(wanted.size).toBeGreaterThan(10)
    const declared = new Set([...TOKENS_CSS.matchAll(/--([a-z0-9-]+)\s*:/g)].map((m) => m[1]))
    // border-hover reads --text-tertiary, status-* read the accent-* aliases
    const missing = [...wanted].filter((n) => !declared.has(n))
    expect(missing).toEqual([])
  })
})
