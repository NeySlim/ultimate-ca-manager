/**
 * The CAs of a scope named alike (#464): a renewed CA keeps its name, so homonyms are told apart by
 * their expiry, and by a fragment of their serial number when that is the same too.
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

  it('adds a fragment of the serial number when the expiry is the same too', () => {
    const at = '2030-06-01T00:00:00Z'
    render(<CaScopePicker label="CAs" cas={[{ id: 1, descr: 'Twin', valid_to: at, serial_number: '0A1B2C3D4E5F' }, { id: 2, descr: 'Twin', valid_to: at, serial_number: '99887766' }]} />)
    const [a, b] = names()
    expect(a).toContain('2C3D4E5F')
    expect(b).toContain('99887766')
    expect(a).not.toEqual(b)
  })
})
