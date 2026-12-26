/**
 * The panel beside a list has one name in each language: « detail panel », never « inspector »,
 * in the interface as in its help.
 */
import { describe, it, expect } from 'vitest'
import { helpContent } from '../../data/helpContent'
import { helpGuides } from '../../data/helpGuides'

const locales = import.meta.glob('../locales/*.json', { eager: true, import: 'default' })
const help = import.meta.glob('../../data/help/*/*.js', { eager: true, import: 'default' })
// zh: the SSL checker is a tool of its own
const INSPECTOR = /inspector|inspecteur|inspektor|ispettore|inspetor|инспектор|інспектор|インスペクター|(?<!SSL )检查器/i
const words = (node) => (typeof node === 'string' ? [node] : node && typeof node === 'object' ? Object.values(node).flatMap(words) : [])
const PAGES = [
  ...Object.entries(locales), ['help en', { helpContent, helpGuides }],
  ...Object.entries(help).filter(([f]) => !f.endsWith('/zh/certTools.js')),
]

describe('the detail panel', () => {
  it.each(PAGES)('%s: is never called an inspector', (_file, content) => {
    expect(words(content).filter((w) => INSPECTOR.test(w) && !/证书检查器/.test(w)).map((w) => w.slice(0, 120))).toEqual([])
  })
})
