/**
 * CAsPage and the PKI setup: `?action=setup-pki` opens it then leaves the URL (the full form without
 * read:settings), the head button and the phone entry for write:cas with read:settings, the empty
 * page's action, all off until the list is read; and the full form it hands over, on its type and parent.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Routes, Route, useLocation } from 'react-router'
import { smallHierarchy } from '../cas/__tests__/caFixtures'

const stable = vi.hoisted(() => ({
  i18n: { t: (key) => key, i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} } },
  notify: { showSuccess: () => {}, showError: () => {}, showInfo: () => {}, showWarning: () => {}, showConfirm: () => Promise.resolve(false) },
  openEntity: vi.fn(),
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n, Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

let mockGlobal = []
const mobile = { isMobile: false, isDesktop: true, isTablet: false, isLargeScreen: true, screenWidth: 1600 }
vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify, useMobile: () => mobile, useInspector: () => ({ openEntity: stable.openEntity, opened: [] }),
}))
vi.mock('../../contexts/InspectorContext', () => ({ useInspector: () => ({ openEntity: stable.openEntity, opened: [] }) }))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => mobile }))
vi.mock('../../hooks/useOpenEntity', () => ({ useOpenEntity: () => stable.openEntity }))
vi.mock('../../components/shell/useSetup', async (actual) => ({ ...(await actual()), useSetup: () => ({ visible: false }) }))
vi.mock('../../hooks', () => ({
  usePermission: () => ({
    canWrite: (r) => mockGlobal.includes(`write:${r}`), canDelete: () => false, canRead: () => true,
    hasPermission: (p) => mockGlobal.includes(p),
  }),
  useRecentHistory: () => ({ addToHistory: vi.fn(), history: [] }),
  useWebSocket: () => ({ muteToasts: vi.fn(), subscribe: vi.fn(() => vi.fn()), isConnected: false }),
}))

const getAll = vi.fn()
vi.mock('../../services', () => ({
  casService: {
    getAll: (...a) => getAll(...a), getChainRepairStatus: () => Promise.resolve({ data: null }),
    getCrossFindings: () => Promise.resolve({ data: { findings: [] } }), getCrossCertificates: () => Promise.resolve({ data: [] }),
  },
  crlService: { getOcspStatus: () => Promise.resolve({ data: { enabled: true } }) },
}))
vi.mock('../../components/cas/ManageTemplatePinsModal', () => ({ ManageTemplatePinsModal: () => null }))
vi.mock('../../components/cas/RestorePrimaryModal', () => ({ RestorePrimaryModal: () => null }))
vi.mock('../cas/CASide', () => ({ CASide: ({ ca: shown }) => <aside data-testid="ca-side">{shown.name}</aside> }))
vi.mock('../certificates/IssueCertificateDialog', () => ({ IssueCertificateDialog: () => null }))
vi.mock('../cas/CreateCAModal', () => ({
  CreateCAModal: ({ open, initialType, initialParentId }) => (open
    ? <div data-testid="create-modal" data-type={initialType ?? ''} data-parent={initialParentId ?? ''} /> : null),
}))
vi.mock('../../components/SmartImport', () => ({ SmartImportModal: ({ isOpen }) => (isOpen ? <div data-testid="import-modal" /> : null) }))
// The assistant has its own tests: here it says what the page gave it and hands back its exits
vi.mock('../cas/PkiSetupWizard', async () => {
  const { useState } = await import('react')
  return { default: function Stub({ cas, resume, onClose, onFinish, onOpenFull, onOpenImport, onResume }) {
    // State of its own: lost if the page unmounts it
    const [typed, setTyped] = useState(0)
    return (
    <div data-testid="pki-wizard" data-count={cas.length} data-resume={JSON.stringify(resume)} data-typed={typed}>
      <button type="button" onClick={() => setTyped((n) => n + 1)}>wizard-type</button>
      <button type="button" onClick={() => onResume({ step: 2, rootId: 1 })}>wizard-resume</button>
      <button type="button" onClick={onClose}>wizard-close</button>
      <button type="button" onClick={() => onFinish(3)}>wizard-finish</button>
      <button type="button" onClick={() => onOpenFull({ type: 'intermediate', parentId: 1 })}>wizard-full</button>
      <button type="button" onClick={onOpenImport}>wizard-import</button>
    </div>
    )
  } }
})

import CAsPage from '../CAsPage'

const Where = () => <output data-testid="where">{useLocation().pathname}{useLocation().search}</output>
const renderAt = (url = '/cas') => render(
  <MemoryRouter initialEntries={[url]}>
    <Routes><Route path="/cas" element={<CAsPage />} /></Routes>
    <Where />
  </MemoryRouter>,
)
const where = () => screen.getByTestId('where').textContent
const loaded = () => waitFor(() => expect(screen.queryByRole('tree') || document.getElementById('empty-cas')).not.toBeNull())
const SETUP = ['write:cas', 'read:settings', 'read:certificates', 'write:certificates']

beforeEach(() => {
  mockGlobal = [...SETUP]
  mobile.isMobile = false
  getAll.mockReset()
  getAll.mockResolvedValue({ data: smallHierarchy() })
})

describe('CAsPage: opening the PKI setup', () => {
  it('opens it on ?action=setup-pki once the list is read, then leaves the URL', async () => {
    renderAt('/cas?action=setup-pki')
    await waitFor(() => expect(screen.getByTestId('pki-wizard')).toBeInTheDocument())
    expect(screen.getByTestId('pki-wizard').dataset.count).toBe(String(smallHierarchy().length))
    expect(where()).not.toContain('action=')
  })

  it('opens the full form instead without read:settings', async () => {
    mockGlobal = ['write:cas']
    renderAt('/cas?action=setup-pki')
    await waitFor(() => expect(screen.getByTestId('create-modal')).toBeInTheDocument())
    expect(screen.queryByTestId('pki-wizard')).toBeNull()
    expect(where()).not.toContain('action=')
  })

  it('shows the head button and the phone entry with write:cas and read:settings, not without', async () => {
    const view = renderAt()
    await loaded()
    fireEvent.click(screen.getByRole('button', { name: 'cas.pkiWizard.open' }))
    expect(screen.getByTestId('pki-wizard')).toBeInTheDocument()
    view.unmount()

    mobile.isMobile = true
    const phone = renderAt()
    await loaded()
    fireEvent.click(screen.getByRole('button', { name: /^atelier\.pageActions/ }))
    fireEvent.click(within(screen.getByTestId('action-menu')).getByRole('menuitem', { name: 'cas.pkiWizard.open' }))
    expect(screen.getByTestId('pki-wizard')).toBeInTheDocument()
    phone.unmount()

    mobile.isMobile = true
    mockGlobal = ['write:cas']
    renderAt()
    await loaded()
    expect(screen.queryByRole('button', { name: 'cas.pkiWizard.open' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /^atelier\.pageActions/ }))
    expect(within(screen.getByTestId('action-menu')).queryByRole('menuitem', { name: 'cas.pkiWizard.open' })).toBeNull()
  })

  it('keeps the head button off until the first read of the list is done, and off when it failed', async () => {
    let finish
    getAll.mockReturnValue(new Promise((resolve) => { finish = resolve }))
    const view = renderAt()
    expect(screen.getByRole('button', { name: 'cas.pkiWizard.open' })).toBeDisabled()
    finish({ data: smallHierarchy() })
    await loaded()
    expect(screen.getByRole('button', { name: 'cas.pkiWizard.open' })).toBeEnabled()
    view.unmount()

    getAll.mockRejectedValue(Object.assign(new Error('boom'), { status: 500 }))
    renderAt()
    await waitFor(() => expect(document.getElementById('load-error-cas')).not.toBeNull())
    expect(screen.getByRole('button', { name: 'cas.pkiWizard.open' })).toBeDisabled()
  })

  it('keeps the head button on while the list is read again: a press meanwhile opens the setup once it is read', async () => {
    renderAt()
    await loaded()
    let finish
    getAll.mockReturnValue(new Promise((resolve) => { finish = resolve }))
    act(() => { window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'ca' } })) })
    await waitFor(() => expect(getAll).toHaveBeenCalledTimes(2))
    const button = screen.getByRole('button', { name: 'cas.pkiWizard.open' })
    expect(button).toBeEnabled()
    fireEvent.click(button)
    expect(screen.queryByTestId('pki-wizard')).toBeNull()
    await act(async () => { finish({ data: smallHierarchy() }) })
    expect(screen.getByTestId('pki-wizard')).toBeInTheDocument()
  })

  it('turns the empty page action into Set up a PKI', async () => {
    getAll.mockResolvedValue({ data: [] })
    renderAt()
    await loaded()
    const block = document.getElementById('empty-cas')
    expect(within(block).queryByRole('button', { name: 'common.createCA' })).toBeNull()
    fireEvent.click(within(block).getByRole('button', { name: 'cas.pkiWizard.open' }))
    expect(screen.getByTestId('pki-wizard')).toBeInTheDocument()
  })

  it('keeps Create a CA on the empty page for a CA writer without read:settings', async () => {
    mockGlobal = ['write:cas']
    getAll.mockResolvedValue({ data: [] })
    renderAt()
    await loaded()
    expect(within(document.getElementById('empty-cas')).getByRole('button', { name: 'common.createCA' })).toBeInTheDocument()
  })
})

describe('CAsPage: what the PKI setup hands back', () => {
  it('opens the full form on the type and parent it names', async () => {
    renderAt()
    await loaded()
    fireEvent.click(screen.getByRole('button', { name: 'cas.pkiWizard.open' }))
    fireEvent.click(screen.getByRole('button', { name: 'wizard-full' }))
    const form = screen.getByTestId('create-modal')
    expect(form.dataset.type).toBe('intermediate')
    expect(form.dataset.parent).toBe('1')
    expect(screen.queryByTestId('pki-wizard')).toBeNull()
  })

  it('keeps the resume state across a closing, and reads the list again', async () => {
    renderAt()
    await loaded()
    fireEvent.click(screen.getByRole('button', { name: 'cas.pkiWizard.open' }))
    fireEvent.click(screen.getByRole('button', { name: 'wizard-resume' }))
    fireEvent.click(screen.getByRole('button', { name: 'wizard-close' }))
    await waitFor(() => expect(getAll).toHaveBeenCalledTimes(2))
    fireEvent.click(screen.getByRole('button', { name: 'cas.pkiWizard.open' }))
    expect(JSON.parse(screen.getByTestId('pki-wizard').dataset.resume)).toEqual({ step: 2, rootId: 1 })
  })

  it('Terminer selects the issuing CA and starts the next opening afresh', async () => {
    renderAt()
    await loaded()
    fireEvent.click(screen.getByRole('button', { name: 'cas.pkiWizard.open' }))
    fireEvent.click(screen.getByRole('button', { name: 'wizard-resume' }))
    fireEvent.click(screen.getByRole('button', { name: 'wizard-finish' }))
    await waitFor(() => expect(where()).toContain('authority=3'))
    fireEvent.click(screen.getByRole('button', { name: 'cas.pkiWizard.open' }))
    expect(JSON.parse(screen.getByTestId('pki-wizard').dataset.resume)).toEqual({})
  })

  it('keeps the dialog mounted, what was typed with it, while the page reads its list again', async () => {
    renderAt()
    await loaded()
    fireEvent.click(screen.getByRole('button', { name: 'cas.pkiWizard.open' }))
    fireEvent.click(screen.getByRole('button', { name: 'wizard-type' }))
    let finish
    getAll.mockReturnValue(new Promise((resolve) => { finish = resolve }))
    window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'ca' } }))
    await waitFor(() => expect(getAll).toHaveBeenCalledTimes(2))
    expect(screen.getByTestId('pki-wizard').dataset.typed).toBe('1')
    finish({ data: smallHierarchy() })
    await waitFor(() => expect(screen.getByRole('tree')).toBeInTheDocument())
    expect(screen.getByTestId('pki-wizard').dataset.typed).toBe('1')
  })

  it('hands the import over to Smart Import', async () => {
    renderAt()
    await loaded()
    fireEvent.click(screen.getByRole('button', { name: 'cas.pkiWizard.open' }))
    fireEvent.click(screen.getByRole('button', { name: 'wizard-import' }))
    expect(screen.getByTestId('import-modal')).toBeInTheDocument()
  })
})
