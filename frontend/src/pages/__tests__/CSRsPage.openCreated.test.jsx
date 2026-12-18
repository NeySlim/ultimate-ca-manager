/**
 * CSRsPage: a CSR/certificate just created is easy to find (#368).
 */
import { describe, it, expect, vi, beforeEach, beforeAll } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation, useSearchParams } from 'react-router'

beforeAll(() => {
  global.ResizeObserver = global.ResizeObserver || class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Element.prototype.hasPointerCapture = Element.prototype.hasPointerCapture || (() => false)
  Element.prototype.setPointerCapture = Element.prototype.setPointerCapture || (() => {})
  Element.prototype.releasePointerCapture = Element.prototype.releasePointerCapture || (() => {})
  Element.prototype.scrollIntoView = Element.prototype.scrollIntoView || (() => {})
})

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (key === 'cas.level.option' ? opts.name : opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

let mockIsMobile = false
let mockWriteCsrs = true
const openEntity = vi.fn()
const showWarning = vi.fn()
const navigate = vi.fn()

vi.mock('react-router', async () => {
  const actual = await vi.importActual('react-router')
  // The page's own moves are observed; the dock's URL writes (a location object, a step back) go through
  return { ...actual, useNavigate: () => { const real = actual.useNavigate(); return (to, o) => (typeof to === 'string' ? navigate(to, o) : real(to, o)) } }
})

vi.mock('../../contexts', () => ({
  useNotification: () => ({
    showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning,
    showConfirm: vi.fn().mockResolvedValue(false), showPrompt: vi.fn().mockResolvedValue(null),
  }),
  useMobile: () => ({
    isMobile: mockIsMobile, isTablet: false, isDesktop: !mockIsMobile, isTouch: false,
    isLargeScreen: !mockIsMobile, screenWidth: mockIsMobile ? 375 : 1440,
    sidebarOpen: true, setSidebarOpen: vi.fn(),
  }),
  useInspector: () => ({
    openEntity, closeWindow: vi.fn(), windows: [],
    prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn(),
  }),
}))

vi.mock('../../contexts/MobileContext', () => ({
  useMobile: () => ({
    isMobile: mockIsMobile, isTablet: false, isDesktop: !mockIsMobile, isTouch: false,
    isLargeScreen: !mockIsMobile, screenWidth: mockIsMobile ? 375 : 1440,
    sidebarOpen: true, setSidebarOpen: vi.fn(),
  }),
}))

vi.mock('../../hooks', async () => {
  const common = await vi.importActual('../../hooks/useCommon')
  return {
    useModals: common.useModals,
    usePermission: () => ({
      canWrite: (r) => r !== 'csrs' || mockWriteCsrs, canDelete: () => true, hasPermission: () => true, canRead: () => true,
      canAny: (p) => p !== 'write:csrs' || mockWriteCsrs, canOnCa: (p) => p !== 'write:csrs' || mockWriteCsrs,
    }),
  }
})

const getAll = vi.fn()
const getHistory = vi.fn()
const getById = vi.fn()
const upload = vi.fn()
const create = vi.fn()
const sign = vi.fn()
const signCSR = vi.fn()

vi.mock('../../services', () => ({
  csrsService: {
    getAll: (...a) => getAll(...a),
    getHistory: (...a) => getHistory(...a),
    getById: (...a) => getById(...a),
    upload: (...a) => upload(...a),
    create: (...a) => create(...a),
    sign: (...a) => sign(...a),
    delete: vi.fn().mockResolvedValue({ data: {} }),
    download: vi.fn(),
    downloadKey: vi.fn(),
    uploadKey: vi.fn(),
  },
  casService: {
    getAll: vi.fn().mockResolvedValue({ data: [
      { id: 1, refid: 'ca-1', descr: 'CA 1', has_private_key: true },
    ] }),
  },
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
  mscaService: {
    getEnabled: vi.fn().mockResolvedValue({ data: [] }),
    getTemplates: vi.fn().mockResolvedValue({ data: ['WebServer'] }),
    signCSR: (...a) => signCSR(...a),
    getPendingRequests: vi.fn().mockResolvedValue({ data: [] }),
  },
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
}))

vi.mock('../../components/SmartImport', () => ({
  SmartImportModal: ({ isOpen, onImportComplete }) =>
    isOpen ? <button onClick={() => onImportComplete(window.__importResult)}>do-import</button> : null,
}))

import CSRsPage from '../CSRsPage'
import { openRow } from '../../test/atelierRows'

const PENDING_CSR = { id: 11, common_name: 'pending.example.com', cn: 'pending.example.com', has_private_key: false }

const renderPage = (initialEntries = ['/csrs']) => render(
  <MemoryRouter initialEntries={initialEntries}><CSRsPage /></MemoryRouter>
)

describe('CSRsPage — finding a new CSR/certificate (#368)', () => {
  beforeEach(() => {
    mockIsMobile = false
    mockWriteCsrs = true
    openEntity.mockReset()
    navigate.mockReset()
    getAll.mockReset().mockResolvedValue({ data: [PENDING_CSR] })
    getHistory.mockReset().mockResolvedValue({ data: [] })
    getById.mockReset().mockResolvedValue({ data: { ...PENDING_CSR } })
    upload.mockReset()
    create.mockReset()
    sign.mockReset()
    signCSR.mockReset()
  })

  it('selects the CSR it has just generated', async () => {
    create.mockResolvedValue({ data: { id: 101, common_name: 'new-gen.example.com' } })
    getById.mockResolvedValueOnce({ data: { ...PENDING_CSR } })
      .mockResolvedValueOnce({ data: { id: 101, common_name: 'new-gen.example.com' } })
    renderPage()
    await waitFor(() => expect(getAll).toHaveBeenCalled())

    fireEvent.click(screen.getAllByText('csrs.generateCSR')[0])
    const cnInputs = await screen.findAllByPlaceholderText('example.com')
    fireEvent.change(cnInputs[0], { target: { value: 'new-gen.example.com' } })
    const genButtons = screen.getAllByText('csrs.generateCSR')
    fireEvent.click(genButtons[genButtons.length - 1])

    await waitFor(() => expect(create).toHaveBeenCalled())
    await waitFor(() => expect(getById).toHaveBeenCalledWith(101))
  })

  it('opens the upload form from ?action=upload when the page is already open (the palette), then leaves the URL', async () => {
    const Go = () => { const [, set] = useSearchParams(); return <button type="button" onClick={() => set('action=upload')}>palette-upload</button> }
    const Where = () => <output data-testid="where">{useLocation().search}</output>
    render(<MemoryRouter initialEntries={['/csrs']}><CSRsPage /><Go /><Where /></MemoryRouter>)
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    expect(screen.queryByText('csrs.pastePEM')).toBeNull()
    fireEvent.click(screen.getByText('palette-upload'))
    expect(await screen.findByText('csrs.pastePEM')).toBeTruthy()
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe(''))
  })

  it('leaves ?action=upload without a form for an account that may not upload', async () => {
    mockWriteCsrs = false
    const Where = () => <output data-testid="where">{useLocation().search}</output>
    render(<MemoryRouter initialEntries={['/csrs?action=upload']}><CSRsPage /><Where /></MemoryRouter>)
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe(''))
    expect(screen.queryByText('csrs.pastePEM')).toBeNull()
  })

  it('selects the CSR it has just uploaded (paste)', async () => {
    upload.mockResolvedValue({ data: { id: 102, common_name: 'pasted.example.com' } })
    getById.mockResolvedValueOnce({ data: { ...PENDING_CSR } })
      .mockResolvedValueOnce({ data: { id: 102, common_name: 'pasted.example.com' } })
    renderPage(['/csrs?action=upload'])
    await waitFor(() => expect(getAll).toHaveBeenCalled())

    fireEvent.click(await screen.findByText('csrs.pastePEM'))
    fireEvent.change(screen.getByPlaceholderText(/BEGIN CERTIFICATE REQUEST/), {
      target: { value: '-----BEGIN CERTIFICATE REQUEST-----\nfoo\n-----END CERTIFICATE REQUEST-----' },
    })
    fireEvent.click(screen.getByText('common.upload'))

    await waitFor(() => expect(upload).toHaveBeenCalled())
    await waitFor(() => expect(getById).toHaveBeenCalledWith(102))
  })

  const openSignModal = async () => {
    renderPage()
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    await openRow('pending.example.com')
    fireEvent.click(await screen.findByText('csrs.sign'))
    await screen.findByText('csrs.signCSRDescription')
  }


  // The sign dialog (on a phone the dock is a dialog too)
  const signDialog = () => screen.getAllByRole('dialog').find((d) => within(d).queryByText('csrs.signCSRDescription'))
  const clickSignSubmit = () => {
    fireEvent.click(within(signDialog()).getByRole('button', { name: 'common.signCSR' }))
  }

  const selectCA = async (user) => {
    await user.selectOptions(within(signDialog()).getByLabelText('common.certificateAuthority'), 'CA 1')
  }

  it('opens the certificate signed locally as a normal cert', async () => {
    const user = userEvent.setup()
    sign.mockResolvedValue({ data: { id: 201 } })
    await openSignModal()
    await selectCA(user)

    clickSignSubmit()
    await waitFor(() => expect(sign).toHaveBeenCalled())
    await waitFor(() => expect(openEntity).toHaveBeenCalledWith('certificate', 201))
  })

  it('opens the CA signed locally as an intermediate CA', async () => {
    const user = userEvent.setup()
    sign.mockResolvedValue({ data: { id: 202 } })
    await openSignModal()
    await selectCA(user)

    await user.selectOptions(within(signDialog()).getByLabelText('csrs.certTypeForSign'), 'certificates.certTypes.intermediateCA')

    clickSignSubmit()
    await waitFor(() => expect(sign).toHaveBeenCalled())
    await waitFor(() => expect(openEntity).toHaveBeenCalledWith('ca', 202))
  })

  it('signs for a duration in hours as validity_seconds, an authority in days or years only (#477)', async () => {
    const user = userEvent.setup()
    sign.mockResolvedValue({ data: { id: 203 } })
    await openSignModal()
    await selectCA(user)
    const dialog = signDialog()
    const unit = within(dialog).getByRole('combobox', { name: 'common.duration.unit' })
    fireEvent.change(unit, { target: { value: 'hours' } })
    fireEvent.change(within(dialog).getByLabelText('csrs.validityPeriod'), { target: { value: '8' } })
    clickSignSubmit()
    await waitFor(() => expect(sign).toHaveBeenCalled())
    expect(sign.mock.calls[0][2]).toEqual({ validity_seconds: 28800 })
    await waitFor(() => expect(openEntity).toHaveBeenCalledWith('certificate', 203))
  })

  it('offers an intermediate CA only days and years', async () => {
    const user = userEvent.setup()
    await openSignModal()
    await user.selectOptions(within(signDialog()).getByLabelText('csrs.certTypeForSign'), 'certificates.certTypes.intermediateCA')
    const unit = within(signDialog()).getByRole('combobox', { name: 'common.duration.unit' })
    expect([...unit.options].map((o) => o.value)).toEqual(['days', 'years'])
  })

  it('opens nothing when local signing is queued for approval', async () => {
    const user = userEvent.setup()
    // id present too: an approval response could carry one; must still open nothing
    sign.mockResolvedValue({ data: { approval_required: true, policy_name: 'P', id: 999 } })
    await openSignModal()
    await selectCA(user)

    clickSignSubmit()
    await waitFor(() => expect(sign).toHaveBeenCalled())
    expect(openEntity).not.toHaveBeenCalled()
  })

  it('tells the requester a queued signing was shortened by policy', async () => {
    const user = userEvent.setup()
    showWarning.mockReset()
    sign.mockResolvedValue({
      data: { approval_required: true, policy_name: 'P' },
      meta: { notices: ['Validity shortened to 5 days'] },
    })
    await openSignModal()
    await selectCA(user)

    clickSignSubmit()
    await waitFor(() => expect(showWarning).toHaveBeenCalledWith('Validity shortened to 5 days'))
  })

  it('sends the names added to the request (#389)', async () => {
    const user = userEvent.setup()
    sign.mockResolvedValue({ data: { id: 203 } })
    await openSignModal()
    await selectCA(user)

    const dialog = signDialog()
    fireEvent.click(within(dialog).getByText('certificates.addSan'))
    fireEvent.change(within(dialog).getByPlaceholderText('admin@example.com'), {
      target: { value: 'jane@example.com' },
    })
    clickSignSubmit()
    await waitFor(() => expect(sign).toHaveBeenCalled())
    expect(sign.mock.calls[0][5]).toEqual({ san_email: ['jane@example.com'] })
  })

  it('refuses a malformed added name before sending anything', async () => {
    const user = userEvent.setup()
    await openSignModal()
    await selectCA(user)

    const dialog = signDialog()
    fireEvent.click(within(dialog).getByText('certificates.addSan'))
    fireEvent.change(within(dialog).getByPlaceholderText('admin@example.com'), {
      target: { value: 'https://not-an-email.example' },
    })
    clickSignSubmit()
    await new Promise(r => setTimeout(r, 50))
    expect(sign).not.toHaveBeenCalled()
  })

  const openMscaSignModal = async () => {
    renderPage()
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    await openRow('pending.example.com')
    fireEvent.click(await screen.findByText('csrs.sign'))
    fireEvent.click(await screen.findByText('msca.signMicrosoft'))
  }

  it('opens the certificate when an MSCA signing comes back issued', async () => {
    const user = userEvent.setup()
    signCSR.mockResolvedValue({ data: { status: 'issued' } })
    // mscaConnections is loaded from getEnabled at loadData time — override for this test
    const { mscaService } = await import('../../services')
    mscaService.getEnabled.mockResolvedValue({ data: [
      { id: 5, name: 'MSCA1', server: 'srv.example.com', default_template: 'WebServer' },
    ] })

    await openMscaSignModal()
    await user.selectOptions(within(signDialog()).getByLabelText('msca.selectConnection'), '5')

    await waitFor(() => expect(within(signDialog()).getByRole('button', { name: 'common.signCSR' })).not.toBeDisabled())
    clickSignSubmit()

    await waitFor(() => expect(signCSR).toHaveBeenCalled())
    await waitFor(() => expect(openEntity).toHaveBeenCalledWith('certificate', 11))
  })

  it('opens nothing when an MSCA signing comes back pending', async () => {
    const user = userEvent.setup()
    signCSR.mockResolvedValue({ data: { status: 'pending' } })
    const { mscaService } = await import('../../services')
    mscaService.getEnabled.mockResolvedValue({ data: [
      { id: 5, name: 'MSCA1', server: 'srv.example.com', default_template: 'WebServer' },
    ] })

    await openMscaSignModal()
    await user.selectOptions(within(signDialog()).getByLabelText('msca.selectConnection'), '5')

    await waitFor(() => expect(within(signDialog()).getByRole('button', { name: 'common.signCSR' })).not.toBeDisabled())
    clickSignSubmit()

    await waitFor(() => expect(signCSR).toHaveBeenCalled())
    expect(openEntity).not.toHaveBeenCalled()
  })

  const openImport = () => {
    fireEvent.click(screen.getAllByText('common.import')[0])
  }

  it('smart import: exactly one CSR selects it', async () => {
    window.__importResult = { imported_ids: { csrs: [303] } }
    getById.mockResolvedValueOnce({ data: { ...PENDING_CSR } })
      .mockResolvedValueOnce({ data: { id: 303, common_name: 'imported.example.com' } })
    renderPage()
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    openImport()
    fireEvent.click(await screen.findByText('do-import'))
    await waitFor(() => expect(getById).toHaveBeenCalledWith(303))
  })

  it('smart import: exactly one certificate opens it', async () => {
    window.__importResult = { imported_ids: { certificates: [304] } }
    renderPage()
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    openImport()
    fireEvent.click(await screen.findByText('do-import'))
    await waitFor(() => expect(openEntity).toHaveBeenCalledWith('certificate', 304))
  })

  it('smart import: two objects opens nothing', async () => {
    window.__importResult = { imported_ids: { certificates: [305], cas: [306] } }
    renderPage()
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    openImport()
    fireEvent.click(await screen.findByText('do-import'))
    await waitFor(() => expect(getAll).toHaveBeenCalledTimes(2)) // reload after import
    expect(openEntity).not.toHaveBeenCalled()
    expect(getById).not.toHaveBeenCalledWith(305)
  })

  it('on mobile, signing locally opens the certificate in the full-screen inspector', async () => {
    mockIsMobile = true
    const user = userEvent.setup()
    sign.mockResolvedValue({ data: { id: 401 } })
    renderPage()
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    // The phone record opens the dock over the page
    await openRow('pending.example.com')
    fireEvent.click(await screen.findByText('csrs.sign'))
    await screen.findByText('csrs.signCSRDescription')
    await selectCA(user)

    clickSignSubmit()
    await waitFor(() => expect(sign).toHaveBeenCalled())
    await waitFor(() => expect(openEntity).toHaveBeenCalledWith('certificate', 401))
    expect(navigate).not.toHaveBeenCalled()
  })
})
