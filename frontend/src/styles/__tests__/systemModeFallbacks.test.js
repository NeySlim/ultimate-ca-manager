/**
 * A page drawn by the server for an account in System mode carries data-theme without
 * data-mode (#485): styles/tokens.system.css gives each family the palette of the browser's
 * own mode, generated from tokens.css, and is loaded right after it.
 */
import fs from 'fs'
import path from 'path'
import { describe, expect, it } from 'vitest'
import { systemModeFallbacks } from '../../../scripts/theme-system-fallbacks.js'
import { FAMILIES, MODES } from '../../lib/__tests__/themeTokensParser'

const STYLES = path.resolve(__dirname, '..')
const read = (name) => fs.readFileSync(path.join(STYLES, name), 'utf8')
const declarations = (body) => Object.fromEntries([...body.matchAll(/(--[a-z0-9-]+|color-scheme):\s*([^;]+);/g)].map((d) => [d[1], d[2].trim()]))

// The block of `selector` in a stylesheet, inside `@media (prefers-color-scheme: mode)` when given
function block(stylesheet, selector, mode) {
  const css = stylesheet.replace(/\/\*[\s\S]*?\*\//g, '')
  let scope = css
  if (mode) {
    const media = [...css.matchAll(/@media \(prefers-color-scheme: ([a-z]+)\) \{([\s\S]*?)\n\}/g)].filter((m) => m[1] === mode)
    scope = media.map((m) => m[2]).join('\n')
  }
  for (const b of scope.matchAll(/([^{}]+)\{([^}]*)\}/g)) {
    if (b[1].split(',').map((s) => s.trim()).includes(selector)) return declarations(b[2])
  }
  return null
}

describe('System mode fallbacks of the theme tokens', () => {
  const tokens = read('tokens.css')
  const fallbacks = read('tokens.system.css')

  it('is the generator\'s output for today\'s tokens.css (node scripts/theme-system-fallbacks.js)', () => {
    expect(fallbacks).toBe(systemModeFallbacks(tokens))
  })

  it.each(FAMILIES.flatMap((family) => MODES.map((mode) => [family, mode])))('%s without data-mode takes its %s palette in that browser mode', (family, mode) => {
    const source = block(tokens, `:root[data-theme="${family}"][data-mode="${mode}"]`)
    expect(source?.['--bg']).toBeTruthy()
    expect(block(fallbacks, `:root[data-theme="${family}"]:not([data-mode])`, mode)).toEqual(source)
    expect(block(fallbacks, `:root[data-theme="${family}"]:not([data-mode])`, mode === 'dark' ? 'light' : 'dark')).not.toEqual(source)
  })

  it('a page without data-theme nor data-mode is Atelier in the browser\'s mode, aliases included', () => {
    expect(block(fallbacks, ':root:not([data-theme]):not([data-mode])', 'light'))
      .toEqual(block(tokens, ':root[data-theme="atelier"][data-mode="light"]'))
    expect(block(fallbacks, ':root:not([data-mode])', 'light')).toEqual(block(tokens, ':root[data-mode="light"]'))
  })

  it('is loaded right after tokens.css', () => {
    const imports = [...read('../index.css').matchAll(/@import '([^']+)'/g)].map((m) => m[1])
    expect(imports.indexOf('./styles/tokens.system.css')).toBe(imports.indexOf('./styles/tokens.css') + 1)
  })
})
