/**
 * SSHCAsPage in FIPS mode (#399): a new SSH CA defaults to ECDSA P-256 and
 * Ed25519 is not offered; outside FIPS mode the default stays Ed25519.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key) => key,
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

// One object, as the provider's memoized value: new functions on each render reload the list without end
const notify = vi.hoisted(() => ({
    showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(),
    showConfirm: vi.fn().mockResolvedValue(false),
  }))
vi.mock('../../contexts', () => ({
  useNotification: () => notify,
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
}))

vi.mock('../../hooks', async () => {
  const actual = await vi.importActual('../../hooks')
  return {
    ...actual,
    usePermission: () => ({
      canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true,
    }),
  }
})

const getAll = vi.fn()
const create = vi.fn()
const getEffective = vi.fn()
vi.mock('../../services', () => ({
  sshCasService: { getAll: (...a) => getAll(...a), create: (...a) => create(...a), importCA: vi.fn() },
  policiesService: { getEffective: (...a) => getEffective(...a) },
}))

import SSHCAsPage from '../SSHCAsPage'
import { clickOnceShown } from '../../test/clickOnceShown'

async function createCa() {
  render(<MemoryRouter><SSHCAsPage /></MemoryRouter>)
  await waitFor(() => expect(getAll).toHaveBeenCalled())
  fireEvent.click(screen.getAllByText('sshCas.createCA')[0])
  fireEvent.change(await screen.findByPlaceholderText('sshCas.modal.descriptionPlaceholder'), {
    target: { value: 'New SSH CA' },
  })
  await waitFor(() => expect(getEffective).toHaveBeenCalled())
  return document.querySelector('form')
}

describe('SSHCAsPage key algorithm in FIPS mode (#399)', () => {
  beforeEach(() => {
    window.localStorage.clear()
    vi.clearAllMocks()
    getAll.mockResolvedValue({ data: [] })
    create.mockResolvedValue({ data: { id: 5, descr: 'New SSH CA', ca_type: 'user', cert_count: 0 } })
  })

  it('creates an ECDSA P-256 CA by default and offers no Ed25519', async () => {
    getEffective.mockResolvedValue({ data: { fips: true } })
    const form = await createCa()
    await waitFor(() => expect(form.textContent).toContain('ECDSA P-256'))
    expect(form.textContent).not.toContain('Ed25519')
    fireEvent.click(form.querySelector('button[type="submit"]'))
    await waitFor(() => expect(create).toHaveBeenCalled())
    expect(create.mock.calls[0][0].key_type).toBe('ecdsa-p256')
  })

  it('keeps Ed25519 in FIPS mode when the server module approves it', async () => {
    getEffective.mockResolvedValue({ data: { fips: true, fips_key_types: ['RSA-2048', 'EC-P256', 'ED25519'] } })
    const form = await createCa()
    await waitFor(() => expect(getEffective).toHaveBeenCalled())
    expect(form.textContent).toContain('Ed25519')
    fireEvent.click(form.querySelector('button[type="submit"]'))
    await waitFor(() => expect(create).toHaveBeenCalled())
    expect(create.mock.calls[0][0].key_type).toBe('ed25519')
  })

  it('keeps Ed25519 as the default outside FIPS mode', async () => {
    getEffective.mockResolvedValue({ data: { allowed_key_types: null } })
    const form = await createCa()
    fireEvent.click(form.querySelector('button[type="submit"]'))
    await waitFor(() => expect(create).toHaveBeenCalled())
    expect(create.mock.calls[0][0].key_type).toBe('ed25519')
  })
})

describe('SSHCAsPage RSA key size', () => {
  beforeEach(() => {
    window.localStorage.clear()
    vi.clearAllMocks()
    getAll.mockResolvedValue({ data: [] })
    create.mockResolvedValue({ data: { id: 6, descr: 'New SSH CA', ca_type: 'user', cert_count: 0 } })
    getEffective.mockResolvedValue({ data: {} })
  })

  it('offers no size the server ignored: RSA CAs are 4096-bit', async () => {
    const form = await createCa()
    fireEvent.change(screen.getByLabelText('sshCas.keyAlgorithm'), { target: { value: 'rsa' } })
    expect(screen.getByLabelText('sshCas.keyAlgorithm').selectedOptions[0].textContent).toBe('RSA 4096')
    expect(screen.queryByText('sshCas.keySize')).toBeNull()
    fireEvent.click(form.querySelector('button[type="submit"]'))
    await waitFor(() => expect(create).toHaveBeenCalled())
    expect(create.mock.calls[0][0].key_type).toBe('rsa')
    expect(create.mock.calls[0][0]).not.toHaveProperty('key_size')
  })

  it('creates the ECDSA CA shown as soon as FIPS mode is known', async () => {
    let answer
    getEffective.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    const form = await createCa()
    const clicked = clickOnceShown(() => !form.textContent.includes('Ed25519'), () => form.querySelector('button[type="submit"]'))
    answer({ data: { fips: true } })
    await clicked
    await waitFor(() => expect(create).toHaveBeenCalled())
    expect(create.mock.calls[0][0].key_type).toBe('ecdsa-p256')
  })
})
