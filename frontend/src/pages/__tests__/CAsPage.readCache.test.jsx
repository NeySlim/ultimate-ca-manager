/**
 * The authorities page opens on the list the tab last read and reads it again: a refusal of that
 * read takes the remembered authorities back and shows the failure.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { setLiveEvents, setReadAccount } from '../../lib/sharedRequest'
import { ca } from '../cas/__tests__/caFixtures'

const stable = vi.hoisted(() => ({
  i18n: {
    t: (key, opts) => (opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : opts?.name ? `${key} ${opts.name}` : key),
    i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} },
  },
  notify: { showSuccess: () => {}, showError: () => {}, showInfo: () => {}, showWarning: () => {}, showConfirm: () => Promise.resolve(false) },
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
const mobile = { isMobile: false, isDesktop: true, isTablet: false, isLargeScreen: true, screenWidth: 1600 }
vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify,
  useMobile: () => mobile,
  useInspector: () => ({ openEntity: vi.fn(), opened: [] }),
}))
vi.mock('../../contexts/InspectorContext', () => ({ useInspector: () => ({ openEntity: vi.fn(), opened: [] }) }))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => mobile }))
vi.mock('../../hooks/useOpenEntity', () => ({ useOpenEntity: () => vi.fn() }))
vi.mock('../../components/shell/useSetup', async (actual) => ({ ...(await actual()), useSetup: () => ({ visible: false }) }))
vi.mock('../../hooks', () => ({
  usePermission: () => ({ canWrite: () => false, canDelete: () => false, hasPermission: () => true, canRead: () => false }),
  useRecentHistory: () => ({ addToHistory: vi.fn(), history: [] }),
  useWebSocket: () => ({ muteToasts: vi.fn(), subscribe: vi.fn(() => vi.fn()), isConnected: true }),
}))
vi.mock('../cas/CASide', () => ({ CASide: () => null }))

import CAsPage from '../CAsPage'

const json = (body, status = 200) => ({
  ok: status >= 200 && status < 300,
  status,
  headers: new Headers({ 'content-type': 'application/json' }),
  json: () => Promise.resolve(body),
})

// The list route answers what `list` holds: rows, a response, or a promise the test settles
let list
function serve(url) {
  const path = String(url).split('?')[0]
  if (path === '/api/v2/cas') return Promise.resolve(list).then((rows) => (rows.status ? rows : json({ data: rows })))
  return Promise.resolve(json({ data: [] }))
}

function hold() {
  let settle
  const promise = new Promise((resolve) => { settle = resolve })
  return { promise, settle }
}

const open = () => render(<MemoryRouter initialEntries={['/cas']}><CAsPage /></MemoryRouter>)
const shown = () => screen.queryAllByText('Example Root').length > 0

describe('CAsPage and the read memory', () => {
  const originalFetch = global.fetch
  beforeEach(() => {
    window.localStorage.clear()
    global.fetch = vi.fn(serve)
    setReadAccount({ key: 'alice', grant: 'admin' })
    setLiveEvents(true)
    list = [ca(1, { name: 'Example Root' })]
  })
  afterEach(() => { global.fetch = originalFetch })

  it('opens on the remembered authorities, then a refusal takes them back', async () => {
    const first = open()
    await waitFor(() => expect(shown()).toBe(true))
    first.unmount()
    const answer = hold()
    list = answer.promise
    open()
    // Shown before the server answers
    expect(shown()).toBe(true)
    await act(async () => { answer.settle(json({ detail: 'Permission denied' }, 403)) })
    await waitFor(() => expect(document.getElementById('load-error-cas')).not.toBeNull())
    expect(shown()).toBe(false)
  })
})
