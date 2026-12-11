/**
 * The custom range of the SSH issue form (#497): read once, the instants sent are the ones checked.
 */
import { describe, it, expect, afterAll, beforeAll } from 'vitest'
import { sshCustomRange } from '../sshValidity'

const savedTz = process.env.TZ
beforeAll(() => { process.env.TZ = 'Europe/Paris' })
afterAll(() => {
  if (savedTz === undefined) delete process.env.TZ
  else process.env.TZ = savedTz
})

describe('sshCustomRange', () => {
  it('gives the typed local times as UTC instants', () => {
    expect(sshCustomRange('2031-03-04T10:00', '2031-03-05T10:00')).toEqual({
      refused: false, valid_from: '2031-03-04T09:00:00.000Z', valid_to: '2031-03-05T09:00:00.000Z',
    })
  })

  it('leaves out a field left empty', () => {
    expect(sshCustomRange('', '2031-03-05T10:00')).toEqual({ refused: false, valid_from: undefined, valid_to: '2031-03-05T09:00:00.000Z' })
  })

  it('refuses a value unreadable or not before the no-expiry instant, in either field', () => {
    for (const [from, to] of [['', '10000-01-01T01:00'], ['10000-01-01T01:00', ''], ['2031-03-04T25:70', '2031-03-05T10:00'], ['', 'soon']]) {
      expect(sshCustomRange(from, to).refused, `${from} ${to}`).toBe(true)
    }
    expect(sshCustomRange('', '10000-01-01T00:30').refused).toBe(false)
  })
})
