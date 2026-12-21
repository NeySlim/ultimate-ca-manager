/**
 * The SSH CA form on an HSM key: every provider is listed with its state; one that is not
 * connected says why, can be tested on the spot, and blocks the creation until it connects.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, o) => (o && o.error !== undefined ? `${key}:${o.error}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ i18nKey, components }) => <span data-i18n={i18nKey}>{i18nKey}{components?.link}</span>,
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

const access = vi.hoisted(() => ({ hsm: true, hsmWrite: true }))
vi.mock('../../hooks', async () => {
  const actual = await vi.importActual('../../hooks')
  return {
    ...actual,
    usePermission: () => ({
      canWrite: () => true, canDelete: () => true, hasPermission: (p) => p !== 'write:hsm' || access.hsmWrite,
      canRead: (resource) => resource !== 'hsm' || access.hsm,
    }),
  }
})

const getAll = vi.fn()
const create = vi.fn()
const getEffective = vi.fn()
const getProviders = vi.fn()
const getSigningKeys = vi.fn()
const testProvider = vi.fn()
vi.mock('../../services', () => ({
  sshCasService: { getAll: (...a) => getAll(...a), create: (...a) => create(...a), importCA: vi.fn() },
  policiesService: { getEffective: (...a) => getEffective(...a) },
  hsmService: {
    getProviders: (...a) => getProviders(...a),
    getSigningKeys: (...a) => getSigningKeys(...a),
    testProvider: (...a) => testProvider(...a),
  },
}))

import SSHCAsPage from '../SSHCAsPage'

const UNTESTED = { id: 4, name: 'fresh', provider_type: 'pkcs11', status: 'unknown', enabled: false, error_message: null }
const FAILED = { id: 5, name: 'broken', provider_type: 'pkcs11', status: 'error', enabled: false, error_message: 'PIN incorrect' }
const CONNECTED = { id: 6, name: 'live', provider_type: 'pkcs11', status: 'connected', enabled: true, error_message: null }
const KEYS = [{ id: 11, label: 'piv-sign', algorithm: 'EC-P384', key_type: 'asymmetric', purpose: 'signing' }]

const select = (labelKey) => {
  const label = [...document.querySelectorAll('form label')].find((l) => l.textContent.trim() === labelKey)
  return label ? document.getElementById(label.htmlFor) : null
}
const submit = () => document.querySelector('form button[type="submit"]')

async function openOnHsm(providers) {
  getProviders.mockResolvedValue({ data: providers })
  render(<MemoryRouter><SSHCAsPage /></MemoryRouter>)
  await waitFor(() => expect(getAll).toHaveBeenCalled())
  fireEvent.click(screen.getAllByText('sshCas.createCA')[0])
  fireEvent.change(await screen.findByPlaceholderText('sshCas.modal.descriptionPlaceholder'), { target: { value: 'New SSH CA' } })
  fireEvent.click(screen.getByText('cas.create.keyStorageHsm'))
  await waitFor(() => expect(getProviders).toHaveBeenCalled())
}

async function pickKey() {
  await waitFor(() => expect(select('cas.create.hsmExistingKey')?.disabled).toBe(false))
  await userEvent.selectOptions(select('cas.create.hsmExistingKey'), '11')
}

describe('SSH CA form, HSM provider states', () => {
  beforeEach(() => {
    window.localStorage.clear()
    vi.clearAllMocks()
    access.hsmWrite = true
    getAll.mockResolvedValue({ data: [] })
    getEffective.mockResolvedValue({ data: { allowed_key_types: null } })
    getSigningKeys.mockResolvedValue({ data: KEYS })
  })

  it('lists a never tested provider with its state, says why and keeps the creation off', async () => {
    await openOnHsm([UNTESTED])
    await waitFor(() => expect(select('cas.create.hsmProvider').value).toBe('4'))
    expect([...select('cas.create.hsmProvider').options].map((o) => o.textContent)).toContain('cas.create.hsmProviderNotTestedOption')
    expect(screen.getByText('cas.create.hsmProviderUntested')).toBeInTheDocument()
    await pickKey()
    expect(submit().disabled).toBe(true)
  })

  it('tests the provider on the spot and enables the creation once it connects', async () => {
    await openOnHsm([UNTESTED])
    await pickKey()
    testProvider.mockResolvedValue({ data: { success: true } })
    getProviders.mockResolvedValue({ data: [{ ...UNTESTED, status: 'connected', enabled: true }] })
    const button = screen.getByText('common.testConnection').closest('button')
    button.focus()
    fireEvent.click(button)
    await waitFor(() => expect(testProvider).toHaveBeenCalledWith(4))
    await waitFor(() => expect(submit().disabled).toBe(false))
    expect(screen.queryByText('cas.create.hsmProviderUntested')).toBeNull()
    // The button is gone: the focus goes back to the provider selector, not to the page
    await waitFor(() => expect(document.activeElement).toBe(select('cas.create.hsmProvider')))
  })

  it('shows the message of the last failed test', async () => {
    await openOnHsm([FAILED])
    expect(await screen.findByText('cas.create.hsmProviderLastTestFailed:PIN incorrect')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('cas.create.hsmProviderLastTestFailed:PIN incorrect')
    expect([...select('cas.create.hsmProvider').options].map((o) => o.textContent)).toContain('cas.create.hsmProviderTestFailedOption')
  })

  it('without write:hsm, no test button but who to ask', async () => {
    access.hsmWrite = false
    await openOnHsm([UNTESTED])
    expect(await screen.findByText('cas.create.hsmAskAdmin')).toBeInTheDocument()
    expect(screen.queryByText('common.testConnection')).toBeNull()
  })

  it('picks the first connected provider first', async () => {
    await openOnHsm([UNTESTED, CONNECTED])
    await waitFor(() => expect(select('cas.create.hsmProvider').value).toBe('6'))
    expect(screen.queryByText('cas.create.hsmProviderUntested')).toBeNull()
  })

  it('says no provider is configured, with the way to HSM Management', async () => {
    await openOnHsm([])
    await waitFor(() => expect(document.querySelector('[data-i18n="cas.create.hsmNoProviderConfigured"]')).toBeTruthy())
    expect(document.querySelector('[data-i18n="cas.create.hsmNoProviderConfigured"] a').getAttribute('href')).toBe('/hsm')
  })
})
