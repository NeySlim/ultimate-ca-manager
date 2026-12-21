/**
 * French puts a no-break space before « : » and « ; »: the forest wizard's GPO texts and the label
 * list of the Windows enrollment help use it throughout, never a plain space.
 */
import { describe, it, expect } from 'vitest'
import fr from '../locales/fr.json'
import frSettings from '../../data/help/fr/settings'

const PLAIN_BEFORE = / [:;]/
const KEYS = ['gpoAuto', 'gpoPolicy', 'stationErrors', 'gpoWhere']

describe('French spacing of the forest wizard', () => {
  it.each(KEYS)('%s has a no-break space before : and ;', (key) => {
    const text = fr.xcepWstep.forestWizard[key]
    expect(text).toMatch(/ [:;]/)
    expect(text).not.toMatch(PLAIN_BEFORE)
  })

  it('the help list of the labels of a French Windows has a no-break space before : and ;', () => {
    const lines = frSettings.helpGuides.content.split('\n')
    const start = lines.findIndex((l) => l.startsWith('Sur un Windows en français'))
    const end = lines.findIndex((l, i) => i > start && l === '')
    const block = lines.slice(start, end)
    expect(block.length).toBeGreaterThan(10)
    for (const line of block) expect(line).not.toMatch(PLAIN_BEFORE)
  })
})
