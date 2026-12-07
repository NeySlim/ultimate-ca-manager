/**
 * Writes src/styles/tokens.system.css from src/styles/tokens.css: each family x mode block again,
 * for a page that carries data-theme without data-mode (System mode drawn by the server), under the
 * browser's own prefers-color-scheme. Run `node scripts/theme-system-fallbacks.js` after editing tokens.css.
 */
import fs from 'fs'
import path from 'path'
import { fileURLToPath } from 'url'

const STYLES = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../src/styles')
const MODES = ['dark', 'light']

// The selectors standing for `selector` when data-mode is absent, or none
function fallbackSelectors(selector) {
  const palette = selector.match(/^:root\[data-theme="([a-z]+)"\]\[data-mode="([a-z]+)"\]$/)
  if (palette) {
    const [, family, mode] = palette
    const own = [`:root[data-theme="${family}"]:not([data-mode])`]
    // Atelier is also the page with no data-theme at all
    if (family === 'atelier') own.push(':root:not([data-theme]):not([data-mode])')
    return { mode, selectors: own }
  }
  const aliases = selector.match(/^:root\[data-mode="([a-z]+)"\]$/)
  return aliases ? { mode: aliases[1], selectors: [':root:not([data-mode])'] } : null
}

export function systemModeFallbacks(tokensCss) {
  const css = tokensCss.replace(/\/\*[\s\S]*?\*\//g, '')
  const byMode = Object.fromEntries(MODES.map((m) => [m, []]))
  for (const [, head, body] of css.matchAll(/([^{}]+)\{([^}]*)\}/g)) {
    const lines = body.split('\n').map((l) => l.trim()).filter(Boolean)
    for (const selector of head.split(',').map((s) => s.trim())) {
      const fallback = fallbackSelectors(selector)
      if (!fallback || !byMode[fallback.mode]) continue
      byMode[fallback.mode].push(`  ${fallback.selectors.join(',\n  ')} {\n${lines.map((l) => `    ${l}`).join('\n')}\n  }`)
    }
  }
  const header = '/*\n * Generated from tokens.css by scripts/theme-system-fallbacks.js: do not edit, run the script.\n'
    + ' * A page with data-theme and no data-mode (System mode drawn by the server) takes the browser\'s mode.\n */\n'
  return header + MODES.map((m) => `\n@media (prefers-color-scheme: ${m}) {\n${byMode[m].join('\n\n')}\n}\n`).join('')
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  const tokens = fs.readFileSync(path.join(STYLES, 'tokens.css'), 'utf8')
  fs.writeFileSync(path.join(STYLES, 'tokens.system.css'), systemModeFallbacks(tokens))
}
