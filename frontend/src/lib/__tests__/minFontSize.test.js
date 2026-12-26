/**
 * The type scale (styles/atelier/scope.css): 14px to read, 13px to help, 12px for pills and counts, three titles.
 * No stylesheet writes a size of its own, and nothing is under 12px: the @theme and the text-[Npx] classes included.
 */
import { describe, it, expect } from 'vitest'
import fs from 'fs'
import path from 'path'
import postcss from 'postcss'
import { buildTailwindCss } from '../../test/tailwind'

const SRC = path.resolve(__dirname, '../..')
const MIN_PX = 12

const toPx = (n, unit) => (unit === 'px' ? n : n * 16)

function cssSizes(file) {
  const css = fs.readFileSync(path.join(SRC, file), 'utf8')
  // em/rem resolve against a 16px base; 0.92em on .font-mono gives 14.7px.
  return [...css.matchAll(/font-size:\s*([0-9.]+)(px|rem|em)\b/g)].map((m) => ({
    where: file,
    px: toPx(parseFloat(m[1]), m[2]),
    text: m[0],
  }))
}

function jsxFiles(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name)
    if (e.isDirectory()) return e.name === '__tests__' ? [] : jsxFiles(p)
    return e.name.endsWith('.jsx') && !e.name.endsWith('.test.jsx') ? [p] : []
  })
}

function arbitraryClassSizes() {
  return jsxFiles(SRC).flatMap((f) => {
    const src = fs.readFileSync(f, 'utf8')
    return [...src.matchAll(/\btext-\[([0-9.]+)(px|rem|em)\]/g)].map((m) => ({
      where: path.relative(SRC, f),
      px: toPx(parseFloat(m[1]), m[2]),
      text: m[0],
    }))
  })
}

// The text-* sizes the @theme blocks of index.css declare, as Tailwind builds their classes
async function tailwindSizes() {
  const css = fs.readFileSync(path.join(SRC, 'index.css'), 'utf8')
  const names = new Set()
  postcss.parse(css).walkAtRules('theme', (at) => at.walkDecls(/^--text-[a-z0-9]+$/, (d) => names.add(d.prop.slice(7))))
  const root = postcss.parse(await buildTailwindCss(path.join(SRC, 'index.css'), [...names].map((n) => `text-${n}`)))
  const sizes = []
  for (const name of names) {
    root.walkRules(`.text-${name}`, (rule) => rule.walkDecls('font-size', (d) => {
      const m = d.value.match(/^([0-9.]+)(px|rem)$/)
      sizes.push({ where: `@theme --text-${name}`, px: m ? toPx(parseFloat(m[1]), m[2]) : NaN, text: d.value })
    }))
  }
  return sizes
}

const styles = ['index.css', ...fs.readdirSync(path.join(SRC, 'styles'), { recursive: true }).filter((f) => f.endsWith('.css')).map((f) => `styles/${f}`),
  'components/shell/shell.css', 'components/shell/side-menu.css', 'components/settings/settings.css']
const SCALE = 'styles/atelier/scope.css'
const read = (file) => fs.readFileSync(path.join(SRC, file), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')

describe('the type scale', () => {
  const scale = Object.fromEntries([...read(SCALE).matchAll(/--fs-([\w-]+):(\d+)px/g)].map((m) => [m[1], Number(m[2])]))

  it('reads at 14px, helps at 13px, counts at 12px, under three titles', () => {
    expect(scale).toMatchObject({ text: 14, aid: 13, tag: 12 })
    expect(Object.keys(scale).filter((k) => /^h\d$/.test(k))).toEqual(['h1', 'h2', 'h3'])
    expect(scale.h1).toBeGreaterThan(scale.h2)
    expect(scale.h2).toBeGreaterThan(scale.h3)
    expect(scale.h3).toBeGreaterThan(scale.text)
    expect(read(SCALE)).toMatch(/\.atl\{[^}]*font-size:var\(--fs-text\)/)
  })

  it('is the only place that writes a size', () => {
    // preflight is Tailwind's reset; an em size follows the text it sits in
    const own = styles.filter((f) => f !== 'styles/preflight.css').flatMap((f) => [...read(f).matchAll(/font(?:-size)?:[^;}]*?\b[\d.]+(?:px|rem|pt)\b[^;}]*/g)].map((m) => `${f}: ${m[0]}`))
    expect(own).toEqual([])
    const names = styles.flatMap((f) => [...read(f).matchAll(/var\(--fs-([\w-]+)\)/g)].map((m) => m[1]))
    expect(names.length).toBeGreaterThan(300)
    expect(names.filter((n) => !(n in scale))).toEqual([])
  })

  it('keeps 12px for the pills, the counts, the keys and the axes of the charts', () => {
    const small = styles.flatMap((f) => [...read(f).matchAll(/([^{}]*)\{[^{}]*font-size:\s?var\(--fs-tag\)/g)].map((m) => m[1].trim()))
    expect(small.filter((s) => !/chip|badge|counter|kbd|avatar|count|flag|grade|queue-kind|setup-num|step span|horizon-|cal |scale|wk |cover i|scope-toggle|brand span|kofi/.test(s))).toEqual([])
  })
})

describe('minimum font size', async () => {
  const themeSizes = await tailwindSizes()
  const all = [...cssSizes('index.css'), ...cssSizes('styles/tokens.css'), ...themeSizes, ...arbitraryClassSizes()]

  it('builds the sizes the @theme adds', () => {
    expect(themeSizes.map((s) => s.where)).toEqual(expect.arrayContaining(['@theme --text-2xs', '@theme --text-3xs']))
  })

  it('reads every size as a number of pixels', () => {
    expect(all.filter((s) => !Number.isFinite(s.px))).toEqual([])
  })

  it('reads a non-trivial number of declarations', () => {
    expect(all.length).toBeGreaterThan(4)
  })

  it(`declares nothing below ${MIN_PX}px`, () => {
    const small = all.filter((s) => s.px < MIN_PX).map((s) => `${s.where}: ${s.text}`)
    expect(small).toEqual([])
  })
})
