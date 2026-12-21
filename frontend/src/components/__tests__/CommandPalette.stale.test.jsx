/**
 * The palette shows the answer to the query now in the field: a slower earlier one never
 * replaces it, and clearing the field while a request is in flight shows no results afterwards.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => {
  const translation = { t: (key) => key, i18n: { language: 'en', on: () => {}, off: () => {} } }
  return { useTranslation: () => translation }
})
vi.mock('../../hooks/useOpenEntity', () => ({ useOpenEntity: () => vi.fn() }))
vi.mock('../../hooks', () => ({
  useAllRecentHistory: () => ({ allRecent: [], refreshHistory: () => {} }),
  useAllFavorites: () => ({ allFavorites: [], refreshFavorites: () => {} }),
}))

const globalSearch = vi.fn()
vi.mock('../../services', () => ({ searchService: { globalSearch: (...a) => globalSearch(...a) } }))

import { CommandPalette } from '../CommandPalette'

const hit = (name) => ({ certificates: [{ id: 1, name }] })

describe('CommandPalette stale answers', () => {
  let calls
  beforeEach(() => {
    vi.useFakeTimers()
    calls = []
    globalSearch.mockReset()
    globalSearch.mockImplementation((query) => new Promise((resolve, reject) => calls.push({ query, resolve, reject })))
  })
  afterEach(() => vi.useRealTimers())

  const type = async (value) => {
    fireEvent.change(document.getElementById('command-search'), { target: { value } })
    await act(async () => { vi.advanceTimersByTime(350) })
  }
  const open = () => render(<MemoryRouter><CommandPalette open onOpenChange={vi.fn()} can={{ isAdmin: () => true, has: () => true, hasPermission: () => true }} /></MemoryRouter>)

  it('keeps the results of the latest query when an earlier one answers after it', async () => {
    open()
    await type('ab')
    await type('abc')
    expect(calls.map((c) => c.query)).toEqual(['ab', 'abc'])
    await act(async () => calls[1].resolve(hit('abc-result')))
    await act(async () => calls[0].resolve(hit('ab-result')))
    expect(screen.getAllByText('abc-result').length).toBeGreaterThan(0)
    expect(screen.queryByText('ab-result')).not.toBeInTheDocument()
  })

  it('shows no results when the field is cleared while a request is in flight', async () => {
    open()
    await type('ab')
    await type('')
    await act(async () => calls[0].resolve(hit('ab-result')))
    expect(screen.queryByText('ab-result')).not.toBeInTheDocument()
  })

  it('keeps the results of the latest query when an earlier one fails after it', async () => {
    open()
    await type('ab')
    await type('abc')
    await act(async () => calls[1].resolve(hit('abc-result')))
    await act(async () => calls[0].reject(new Error('slow and failed')))
    expect(screen.getAllByText('abc-result').length).toBeGreaterThan(0)
  })

  it('stays busy while the latest query is in flight, whatever an earlier one does', async () => {
    open()
    await type('ab')
    await type('abc')
    await act(async () => calls[0].resolve(hit('ab-result')))
    expect(document.getElementById('command-results')).toHaveAttribute('aria-busy', 'true')
    expect(screen.queryByText('ab-result')).not.toBeInTheDocument()
  })
})
