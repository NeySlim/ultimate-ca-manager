/**
 * The palette's certificates found by GET /search carry their state as the certificate lists show
 * it: a revoked or an expired one has its badge, a valid one none.
 */
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { apiContract } from '../../test/apiContract'

const mocks = vi.hoisted(() => ({ navigate: vi.fn(), globalSearch: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, fallback) => (typeof fallback === 'string' ? fallback : key), i18n: { language: 'en' } }),
}))
vi.mock('react-router', () => ({ useNavigate: () => mocks.navigate }))
vi.mock('../../hooks/useOpenEntity', () => ({ useOpenEntity: () => vi.fn() }))
vi.mock('../../hooks', () => ({
  useAllRecentHistory: () => ({ allRecent: [], refreshHistory: vi.fn() }),
  useAllFavorites: () => ({ allFavorites: [], refreshFavorites: vi.fn() }),
}))
vi.mock('../../services', () => ({ searchService: { globalSearch: mocks.globalSearch } }))

import { CommandPalette } from '../CommandPalette'

const row = (name) => screen.getByText(name).closest('.command-result')

describe('CommandPalette: the state of a certificate found', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    const found = apiContract('search_global_states')
    found.certificates = found.certificates.map((c) => ({ ...c, name: `${c.status}.example.com` }))
    mocks.globalSearch.mockResolvedValue(found)
  })

  it('badges a revoked and an expired certificate as the lists do, a valid one not', async () => {
    render(<CommandPalette open onOpenChange={vi.fn()} />)
    fireEvent.change(screen.getByPlaceholderText('commandPalette.searchPlaceholder'), { target: { value: 'example' } })
    await screen.findByText('revoked.example.com')
    expect(row('revoked.example.com').querySelector('.badge.muted')?.textContent).toBe('common.revoked')
    expect(row('expired.example.com').querySelector('.badge.bad')?.textContent).toBe('common.expired')
    expect(row('valid.example.com').querySelector('.badge')).toBeNull()
  })
})
