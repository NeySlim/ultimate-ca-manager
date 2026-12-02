/**
 * The CAs of a scope named alike (#464): a renewed CA keeps its name, so homonyms are told apart by
 * their expiry, and by their id when that is the same too (the CA list sends no serial number).
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key, opts) => (opts ? `${key} ${JSON.stringify(opts)}` : key) }) }))

import { CaScopePicker } from '../CaScopePicker'

const names = () => within(screen.getByRole('group', { name: 'CAs' })).getAllByRole('checkbox').map((b) => b.closest('label').textContent)

describe('CaScopePicker', () => {
  it('keeps a unique name as it is', () => {
    render(<CaScopePicker label="CAs" cas={[{ id: 1, descr: 'Root A', valid_to: '2030-06-01T00:00:00Z' }, { id: 2, descr: 'Root B', valid_to: '2031-06-01T00:00:00Z' }]} />)
    expect(names()).toEqual(['Root A', 'Root B'])
  })

  it('tells homonyms apart by their expiry', () => {
    render(<CaScopePicker label="CAs" cas={[{ id: 1, descr: 'Prod Root', valid_to: '2030-06-01T00:00:00Z' }, { id: 2, descr: 'Prod Root', valid_to: '2034-06-01T00:00:00Z' }]} />)
    const [a, b] = names()
    expect(a).toMatch(/^Prod Root .*2030/)
    expect(b).toMatch(/^Prod Root .*2034/)
  })

  it('adds the id when the expiry is the same too', () => {
    const at = '2030-06-01T00:00:00Z'
    render(<CaScopePicker label="CAs" cas={[{ id: 4, descr: 'Twin', valid_to: at }, { id: 7, descr: 'Twin', valid_to: at }]} />)
    const [a, b] = names()
    expect(a).toMatch(/^Twin .*2030.* · #4$/)
    expect(b).toMatch(/^Twin .*2030.* · #7$/)
  })

  it('adds the id to a homonym without expiry', () => {
    render(<CaScopePicker label="CAs" cas={[{ id: 4, descr: 'Twin' }, { id: 7, descr: 'Twin' }]} />)
    expect(names()).toEqual(['Twin · #4', 'Twin · #7'])
  })
})
