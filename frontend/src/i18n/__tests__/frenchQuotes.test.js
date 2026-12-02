/**
 * French guillemets hold their content with a no-break space (« + »), so a line never ends on « or starts on ».
 */
import { describe, expect, it } from 'vitest'
import fr from '../locales/fr.json'

const strings = (node, path = '') => (typeof node === 'string' ? [[path, node]]
  : node === null || typeof node !== 'object' ? []
  : Object.entries(node).flatMap(([k, v]) => strings(v, path ? `${path}.${k}` : k)))

describe('French guillemets', () => {
  it('no guillemet is parted from its content by a breaking space', () => {
    const loose = strings(fr).filter(([, v]) => /«[ \t]|[ \t]»/.test(v)).map(([p]) => p)
    expect(loose).toEqual([])
  })

  it('the comparison legend keeps « + » together', () => {
    expect(fr.compare.lead).toContain('« + »')
  })
})
