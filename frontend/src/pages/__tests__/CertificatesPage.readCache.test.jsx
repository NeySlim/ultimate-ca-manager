/**
 * The certificates list opens on what the tab last read for the same query, and reads it again at
 * every opening: the server's answer replaces it, a refusal takes it back, and a write of the tab
 * (a revocation) leaves nothing older to show on the way back to the list.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { certificatesService } from '../../services'
import { setLiveEvents, setReadAccount } from '../../lib/sharedRequest'

const stable = vi.hoisted(() => ({
  i18n: {
    t: (key, opts) => (opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : opts?.name ? `${key}:${opts.name}` : key),
    i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} },
  },
  notify: {
    showSuccess: () => {}, showError: () => {}, showInfo: () => {}, showWarning: () => {},
    showConfirm: () => Promise.resolve(false), showPrompt: () => Promise.resolve(null),
  },
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify,
  useMobile: () => ({ isMobile: false, isDesktop: true, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
  useInspector: () => ({
    openEntity: vi.fn(), closeWindow: vi.fn(), windows: [],
    prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn(),
  }),
}))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: false }) }))
vi.mock('../../hooks', async () => {
  const actual = await vi.importActual('../../hooks/usePersistedState')
  return {
    usePersistedState: actual.usePersistedState,
    usePermission: () => ({ canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true }),
    useRecentHistory: () => ({ addToHistory: vi.fn(), history: [] }),
    useFavorites: () => ({ favorites: [], toggleFavorite: vi.fn(), isFavorite: () => false }),
    useWebSocket: () => ({ muteToasts: vi.fn(), subscribe: vi.fn(() => vi.fn()), isConnected: true }),
  }
})

// The authorities the page hands to its issue form, which stays reachable after a failed read
vi.mock('../certificates/IssueCertificateDialog', () => ({
  IssueCertificateDialog: ({ cas }) => <output data-testid="issue-cas">{cas.map((ca) => ca.descr).join(',')}</output>,
}))

import CertificatesPage from '../CertificatesPage'

const cert = (status) => ({ id: 42, cn: 'host.example.com', common_name: 'host.example.com', status, caref: 'ca-1' })
const json = (body, status = 200) => ({
  ok: status >= 200 && status < 300,
  status,
  headers: new Headers({ 'content-type': 'application/json' }),
  json: () => Promise.resolve(body),
})

// The list route answers what `list` holds: a value, or a promise the test settles
let list
function serve(url, config = {}) {
  const path = String(url).split('?')[0]
  if (config.method === 'POST') return Promise.resolve(json({ data: {} }))
  if (path === '/api/v2/certificates') return Promise.resolve(list).then((rows) => (rows.status ? rows : json({ data: rows, meta: { total: rows.length } })))
  if (path === '/api/v2/cas') return Promise.resolve(json({ data: [{ id: 1, refid: 'ca-1', descr: 'CA 1' }] }))
  if (path === '/api/v2/certificates/stats') return Promise.resolve(json({ data: { valid: 1, expiring: 0, expired: 0, revoked: 0, total: 1 } }))
  return Promise.resolve(json({ data: [] }))
}

function hold() {
  let settle
  const promise = new Promise((resolve) => { settle = resolve })
  return { promise, settle }
}

const listCalls = () => global.fetch.mock.calls.filter(([url, config]) => String(url).startsWith('/api/v2/certificates?') && (config?.method || 'GET') === 'GET').length
const open = () => render(<MemoryRouter initialEntries={['/certificates']}><CertificatesPage /></MemoryRouter>)
const row = () => screen.queryByRole('row', { name: /host\.example\.com/ })

describe('CertificatesPage and the read memory', () => {
  const originalFetch = global.fetch
  beforeEach(() => {
    window.localStorage.clear()
    global.fetch = vi.fn(serve)
    setReadAccount({ key: 'alice', grant: 'admin' })
    setLiveEvents(true)
    list = [cert('valid')]
  })
  afterEach(() => { global.fetch = originalFetch })

  async function visitedOnce() {
    const first = open()
    await waitFor(() => expect(row()).toHaveTextContent(/valid/))
    first.unmount()
  }

  it('shows its rows while certificates are issued without a pause: a change heard during a read never drops its answer', async () => {
    const change = () => act(async () => { window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'certificate' } })) })
    const answer = hold()
    list = answer.promise
    open()
    await waitFor(() => expect(listCalls()).toBe(1))
    list = hold().promise
    await change()
    await change()
    expect(listCalls()).toBe(1)
    await act(async () => { answer.settle([cert('valid')]) })
    await waitFor(() => expect(row()).toHaveTextContent(/valid/))
    // What changed meanwhile is read once
    await waitFor(() => expect(listCalls()).toBe(2))
  })

  it('opens on what it read last time, and still reads again; the answer replaces it', async () => {
    await visitedOnce()
    const answer = hold()
    list = answer.promise
    const before = listCalls()
    open()
    // Shown before the server answers
    expect(row()).toBeInTheDocument()
    await waitFor(() => expect(listCalls()).toBe(before + 1))
    await act(async () => { answer.settle([{ ...cert('valid'), cn: 'renamed.example.com', common_name: 'renamed.example.com' }]) })
    await waitFor(() => expect(screen.getByRole('row', { name: /renamed\.example\.com/ })).toBeInTheDocument())
  })

  it('a revocation, another module, then back to the list: the old state is never shown', async () => {
    await visitedOnce()
    await certificatesService.revoke(42, 'keyCompromise')
    const answer = hold()
    list = answer.promise
    open()
    expect(row()).toBeNull()
    await act(async () => { answer.settle([cert('revoked')]) })
    await waitFor(() => expect(row()).toHaveTextContent(/revoked/))
  })

  it('a refusal of the new read takes back what memory showed', async () => {
    await visitedOnce()
    const answer = hold()
    list = answer.promise
    open()
    expect(row()).toBeInTheDocument()
    await act(async () => { answer.settle(json({ detail: 'Permission denied' }, 403)) })
    await waitFor(() => expect(row()).toBeNull())
  })

  it('a refusal of the new read also takes back the remembered authorities', async () => {
    await visitedOnce()
    const answer = hold()
    list = answer.promise
    open()
    expect(screen.getByTestId('issue-cas')).toHaveTextContent('CA 1')
    await act(async () => { answer.settle(json({ detail: 'Permission denied' }, 403)) })
    await waitFor(() => expect(row()).toBeNull())
    expect(screen.getByTestId('issue-cas')).toBeEmptyDOMElement()
  })

  it('keeps the selection made on the remembered rows when the answer replaces them', async () => {
    await visitedOnce()
    const answer = hold()
    list = answer.promise
    open()
    const box = screen.getByRole('checkbox', { name: /host\.example\.com/ })
    fireEvent.click(box)
    expect(box).toBeChecked()
    await act(async () => { answer.settle([cert('valid')]) })
    await waitFor(() => expect(listCalls()).toBeGreaterThan(0))
    expect(screen.getByRole('checkbox', { name: /host\.example\.com/ })).toBeChecked()
  })
})
