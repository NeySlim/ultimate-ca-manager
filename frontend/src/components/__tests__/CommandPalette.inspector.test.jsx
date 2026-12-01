/**
 * A certificate or CA picked in the palette opens the inspector, the same one
 * a list row opens; the other types still go to their page.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  openEntity: vi.fn(), navigate: vi.fn(), globalSearch: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, fallback) => (typeof fallback === 'string' ? fallback : key), i18n: { language: 'en' } }),
}))
vi.mock('react-router', () => ({ useNavigate: () => mocks.navigate }))
vi.mock('../../hooks/useOpenEntity', () => ({ useOpenEntity: () => mocks.openEntity }))
vi.mock('../../hooks', () => ({
  useAllRecentHistory: () => ({ allRecent: [], refreshHistory: vi.fn() }),
  useAllFavorites: () => ({ allFavorites: [], refreshFavorites: vi.fn() }),
}))
vi.mock('../../services', () => ({ searchService: { globalSearch: mocks.globalSearch } }))

import { CommandPalette } from '../CommandPalette'
import { apiContract } from '../../test/apiContract.js'

// GET /search as the server answers it (searchService gives its data)
const FOUND = apiContract('search_global')
const one = (key, values) => [{ ...FOUND[key][0], ...values }]

describe('CommandPalette results', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.globalSearch.mockResolvedValue({
      ...FOUND,
      certificates: one('certificates', { id: 7, name: 'web.example.com', subject: 'CN=web', status: 'valid' }),
      cas: one('cas', { id: 3, name: 'Root CA', subject: 'CN=Root' }),
      users: one('users', { id: 5, name: 'alice', username: 'alice', email: 'alice@example.com', role: 'operator' }),
      templates: one('templates', { id: 6, name: 'Code Signing', description: 'Signs code' }),
    })
  })

  const search = async () => {
    const onOpenChange = vi.fn()
    render(<CommandPalette open onOpenChange={onOpenChange} />)
    fireEvent.change(screen.getByPlaceholderText('commandPalette.searchPlaceholder'), { target: { value: 'ex' } })
    return onOpenChange
  }

  it('opens a certificate in the inspector', async () => {
    const onOpenChange = await search()
    fireEvent.click(await screen.findByText('web.example.com'))
    expect(mocks.openEntity).toHaveBeenCalledWith('certificate', 7, expect.any(Object))
    expect(mocks.navigate).not.toHaveBeenCalled()
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('opens a CA in the inspector', async () => {
    await search()
    fireEvent.click(await screen.findByText('Root CA'))
    await waitFor(() => expect(mocks.openEntity).toHaveBeenCalledWith('ca', 3, expect.any(Object)))
  })

  it('hints a user by its address', async () => {
    await search()
    const alice = await screen.findByText('alice')
    expect(alice.closest('.command-result').querySelector('.hint')).toHaveTextContent('alice@example.com')
  })

  it.each([['alice', '/users?item=5'], ['Code Signing', '/templates?item=6']])(
    'opens %s in its page\'s dock (the dock\'s ?item=)', async (name, to) => {
      await search()
      fireEvent.click(await screen.findByText(name))
      expect(mocks.navigate).toHaveBeenCalledWith(to)
      expect(mocks.openEntity).not.toHaveBeenCalled()
    })

  // As the mockup's commandResults(): the pages and actions a search names come before the records it finds,
  // and a record is hinted by its kind, never by a whole subject that would crowd out its name
  it('lists the pages and actions first, then the records, hinted by their kind', async () => {
    render(<CommandPalette open onOpenChange={vi.fn()} />)
    fireEvent.change(screen.getByPlaceholderText('commandPalette.searchPlaceholder'), { target: { value: 'cert' } })
    const cert = await screen.findByText('web.example.com')
    const results = [...document.querySelectorAll('.command-result')]
    const at = results.indexOf(cert.closest('.command-result'))
    expect(at).toBeGreaterThan(0)
    expect(results.slice(0, at).every((r) => !r.querySelector('.hint')?.textContent.startsWith('commandPalette.searchSections'))).toBe(true)
    expect(cert.closest('.command-result').querySelector('.hint')).toHaveTextContent('commandPalette.searchSections.certificates')
    expect(cert).toHaveAttribute('title', 'web.example.com')
  })
})
