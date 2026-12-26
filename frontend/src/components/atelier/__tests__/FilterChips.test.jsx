/** The states of a list as rounded pills beside its search: only those that split the list, one pressed at a time. */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k) => k, i18n: { language: 'en' } }) }))
import { FilterChips } from '../FilterChips'

const views = (valid, revoked, blocked = 0) => [
  { id: 'all', label: 'All', count: valid + revoked + blocked }, { id: 'valid', label: 'Valid', count: valid },
  { id: 'revoked', label: 'Revoked', count: revoked, warn: true }, { id: 'blocked', label: 'Blocked', count: blocked },
]
const names = () => screen.queryAllByRole('button').map((b) => b.textContent)

describe('FilterChips', () => {
  it('is a named group of pressed buttons, never tabs', () => {
    const onChange = vi.fn()
    render(<FilterChips label="Status" views={views(1200, 2)} active="valid" onChange={onChange} />)
    expect(screen.getByRole('group', { name: 'Status' })).toBeInTheDocument()
    expect(screen.queryByRole('tab')).toBeNull()
    expect(screen.getByRole('button', { name: /^Valid/ })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: /^All/ })).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(screen.getByRole('button', { name: /^Revoked/ }))
    expect(onChange).toHaveBeenCalledWith('revoked')
  })

  it('leaves out a state nothing is in, unless it is the one shown', () => {
    const { rerender } = render(<FilterChips label="Status" views={views(1200, 2)} active="all" />)
    expect(names()).toEqual(['All1,202', 'Valid1,200', 'Revoked2'])
    rerender(<FilterChips label="Status" views={views(1200, 2)} active="blocked" />)
    expect(names()).toEqual(['All1,202', 'Valid1,200', 'Revoked2', 'Blocked0'])
  })

  it('draws nothing when every row is in the same state: the filter would change nothing', () => {
    const { rerender, container } = render(<FilterChips label="Status" views={views(43, 0)} active="all" />)
    expect(container).toBeEmptyDOMElement()
    rerender(<FilterChips label="Status" views={views(43, 0)} active="valid" />)
    expect(names()).toEqual(['All43', 'Valid43'])
  })

  it('keeps the states whose number is not known', () => {
    render(<FilterChips label="Status" views={[{ id: '', label: 'All' }, { id: 'valid', label: 'Valid' }]} active="" />)
    expect(names()).toEqual(['All', 'Valid'])
  })

  it('holds its place while the counts are read, a bar for the number', () => {
    const { container } = render(<FilterChips label="Status" views={views(0, 0)} active="all" busy />)
    expect(names()).toEqual(['All'])
    expect(container.querySelectorAll('.chip-count .sk')).toHaveLength(1)
  })

  it('shows every value of a choice, an empty one too: none of them is « all »', () => {
    const lists = [{ id: 'pending', label: 'Pending', count: 0 }, { id: 'signed', label: 'Signed', count: 3 }]
    const { rerender } = render(<FilterChips label="Lists" views={lists} active="pending" choice />)
    expect(names()).toEqual(['Pending0', 'Signed3'])
    rerender(<FilterChips label="Lists" views={[lists[1], lists[0]]} active="signed" choice />)
    expect(names()).toEqual(['Signed3', 'Pending0'])
  })
})
