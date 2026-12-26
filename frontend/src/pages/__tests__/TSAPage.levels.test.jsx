/** Both signing-CA lists of the TSA page show each CA's level (#492). */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { levelT } from '../../lib/__tests__/enLevelT'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (key.startsWith('cas.level.') ? levelT(key, opts) : opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

vi.mock('../../contexts', () => ({
  useAuth: () => ({ user: { id: 1, username: 'op', role: 'operator' } }),
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn() }),
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
  useTheme: () => ({ theme: 'dark', setTheme: vi.fn(), resolvedTheme: 'dark', themes: ['light', 'dark'] }),
  useInspector: () => ({
    openEntity: vi.fn(), closeWindow: vi.fn(), windows: [],
    prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn(),
  }),
  AuthProvider: ({ children }) => children,
  ThemeProvider: ({ children }) => children,
  NotificationProvider: ({ children }) => children,
  MobileProvider: ({ children }) => children,
  InspectorProvider: ({ children }) => children,
}))

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ permissions: ['read:settings', 'write:settings', 'write:certificates', 'read:cas'] }),
}))

vi.mock('../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ subscribe: vi.fn(() => vi.fn()), isConnected: false }),
  WebSocketProvider: ({ children }) => children,
  EventType: {},
  ConnectionState: { DISCONNECTED: 'disconnected' },
}))

vi.mock('../../services/cas.service', () => ({
  casService: {
    getAll: vi.fn().mockResolvedValue({ data: [
      { id: 1, refid: 'r', name: 'Acme', is_root: true, type: 'root', has_private_key: true },
      { id: 2, refid: 'm', name: 'Acme', is_root: false, type: 'intermediate', parent_id: 1, has_private_key: true },
      { id: 3, refid: 'l', name: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, has_private_key: true },
    ] }),
  },
}))

vi.mock('../../services/tsa.service', () => ({
  tsaService: {
    getConfig: vi.fn(),
    updateConfig: vi.fn().mockResolvedValue({ data: {} }),
    getStats: vi.fn().mockResolvedValue({ data: { total: 0 } }),
    getSignerCandidates: vi.fn().mockResolvedValue({ data: [] }),
  },
}))

import TSAPage from '../TSAPage'
import { tsaService } from '../../services/tsa.service'
import './protocolViews'

async function openSettings(ca_refid) {
  tsaService.getConfig.mockResolvedValue({
    data: { enabled: true, ca_refid, policy_oid: '1.2.3.4.1', signer_cert_refid: '', signer: { configured: false } },
  })
  render(<MemoryRouter initialEntries={['/tsa-config?tab=config']}><TSAPage /></MemoryRouter>)
  await screen.findByText('tsa.signingCertDesc')
  // The settings picker is the configuration form's own select, in its .field with the hint
  return (await screen.findByRole('combobox', { name: 'tsa.signingCA' })).closest('.field')
}

const labels = (field) => within(field).getAllByRole('option').filter((o) => o.value !== '' && o.value !== '__hidden_cas__').map((o) => o.textContent)
const generationField = () => within(screen.getByRole('dialog')).getByLabelText('tsa.signingCA').closest('.field')
const EXPECTED = ['Acme (Root)', 'Acme (Intermediate, level 2, parent: Acme)', 'Leaf (Intermediate, level 3)']

describe('TSAPage CA lists show levels (#492)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    tsaService.getStats.mockResolvedValue({ data: { total: 0 } })
    tsaService.getSignerCandidates.mockResolvedValue({ data: [] })
  })

  it('labels the settings list', async () => {
    expect(labels(await openSettings('r'))).toEqual(EXPECTED)
  })

  it('labels the generation list', async () => {
    await openSettings('r')
    fireEvent.click(await screen.findByText('tsa.signerGenerate'))
    await screen.findByText('tsa.signerGenerateModalDesc')
    expect(labels(generationField())).toEqual(EXPECTED)
  })
})
