/**
 * The read view of a template names its CA/Browser Forum validation type (#477).
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key) => key,
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

// A stable notification object keeps useCRUDPage from refetching in a loop
const notification = vi.hoisted(() => ({
  showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(),
  showConfirm: vi.fn().mockResolvedValue(false), showPrompt: vi.fn().mockResolvedValue(null),
}))

vi.mock('../../contexts', () => ({
  useNotification: () => notification,
  useMobile: () => ({ isMobile: false, isDesktop: true, isTouch: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
  useInspector: () => ({
    openEntity: vi.fn(), closeWindow: vi.fn(), windows: [],
    prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn(),
  }),
}))

vi.mock('../../hooks', async () => {
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  const crud = await vi.importActual('../../hooks/useCRUDPage')
  return {
    usePersistedState: persisted.usePersistedState,
    useCRUDPage: crud.useCRUDPage,
    usePermission: () => ({ canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true }),
    useRecentHistory: () => ({ addToHistory: vi.fn(), history: [] }),
    useFavorites: () => ({ favorites: [], toggleFavorite: vi.fn(), isFavorite: () => false }),
    useWebSocket: () => ({ muteToasts: vi.fn(), subscribe: vi.fn(() => vi.fn()), isConnected: false }),
  }
})

const TEMPLATES = vi.hoisted(() => [
  { id: 7, name: 'OV leaf', template_type: 'web_server', is_system: false, key_type: 'RSA-2048', digest: 'sha256', validity_days: 90,
    extensions_template: { extended_key_usage: ['serverAuth'], certificate_policies: ['1.2.3.4', '2.23.140.1.2.2'] } },
  { id: 8, name: 'Plain leaf', template_type: 'web_server', is_system: false, key_type: 'RSA-2048', digest: 'sha256', validity_days: 90,
    extensions_template: { certificate_policies: ['1.2.3.4'] } },
])

vi.mock('../../services', () => ({
  templatesService: {
    getAll: vi.fn().mockResolvedValue({ data: TEMPLATES }),
    getById: vi.fn().mockResolvedValue({ data: {} }),
    create: vi.fn(), update: vi.fn(), delete: vi.fn(),
  },
}))
vi.mock('../../services/eku.service', () => ({
  ekuService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
}))
import TemplatesPage from '../TemplatesPage'

async function extensionsOf(name) {
  window.localStorage.clear()
  render(<MemoryRouter><TemplatesPage /></MemoryRouter>)
  fireEvent.click(within(await screen.findByRole('table')).getByText(name))
  fireEvent.click(await screen.findByRole('tab', { name: 'templates.module.sections.extensions' }))
}

describe('TemplatesPage read view', () => {
  it('names the validation type', async () => {
    await extensionsOf('OV leaf')
    expect(await screen.findByText('templates.validation.types.ov')).toBeTruthy()
  })

  it('shows the type under its title alone, laid out like the neighbouring lists', async () => {
    await extensionsOf('OV leaf')
    const value = await screen.findByText('templates.validation.types.ov')
    expect(screen.queryByText('templates.validation.type')).toBeNull()
    expect(value.closest('ul.record-list')).toBeTruthy()
  })

  it('has no validation type section without one', async () => {
    await extensionsOf('Plain leaf')
    await screen.findByText('templates.qc.title')
    expect(screen.queryByText('templates.validation.title')).toBeNull()
  })
})
