/**
 * French guillemets hold their content with a no-break space (« + »), so a line never ends on « or starts on »:
 * in the interface's strings and in the built-in help.
 */
import { describe, expect, it } from 'vitest'
import fr from '../locales/fr.json'

const help = import.meta.glob('../../data/help/fr/*.js', { eager: true, import: 'default' })

const strings = (node, path = '') => (typeof node === 'string' ? [[path, node]]
  : node === null || typeof node !== 'object' ? []
  : Object.entries(node).flatMap(([k, v]) => strings(v, path ? `${path}.${k}` : k)))

const loose = (node) => strings(node).filter(([, v]) => /«[ \t]|[ \t]»/.test(v)).map(([p]) => p)

describe('French guillemets', () => {
  it('no guillemet is parted from its content by a breaking space', () => {
    expect(loose(fr)).toEqual([])
  })

  it('nor in the French built-in help', () => {
    expect(Object.keys(help).length).toBeGreaterThan(20)
    expect(Object.entries(help).flatMap(([file, mod]) => loose(mod).map((p) => `${file.split('/').pop()}: ${p}`))).toEqual([])
  })

  it('the comparison legend keeps « + » together', () => {
    expect(fr.compare.lead).toContain('«\u00a0+\u00a0»')
  })
})
