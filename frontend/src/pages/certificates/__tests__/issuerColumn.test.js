/** Beside the detail panel the issuer folds before its name is cut short: the panel says it whole. */
import { describe, it, expect } from 'vitest'
import { BOUNDS, layoutColumns } from '../../../components/atelier/columnShare'
import { certificateColumns } from '../certificateRows'

const columns = certificateColumns((k) => k).filter((c) => !c.defaultHidden)
const measures = Object.fromEntries(Object.entries({ name: 330, description: 260, status: 96, ca: 240, source: 84, expiry: 118, key: 96 })
  .map(([id, natural]) => [id, { natural, header: 70 }]))

describe('the issuer of the certificates list', () => {
  it('keeps a readable width or folds, whatever the room beside the panel', () => {
    for (let room = 460; room <= 1200; room += 20) {
      const { folded, widths } = layoutColumns(columns, measures, room, { sortKey: 'days' })
      if (!folded.includes('ca')) expect(widths.ca, `${room} px`).toBeGreaterThanOrEqual(BOUNDS.textComfort)
    }
  })

  it('goes after the description, the key and the source, never the state nor the expiry before it', () => {
    const { folded } = layoutColumns(columns, measures, 580, { sortKey: 'name' })
    expect(folded).toEqual(['description', 'key', 'source', 'ca'])
  })
})
