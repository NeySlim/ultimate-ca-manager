/**
 * CreateCAModal on an HSM key: every provider is listed with its state; one that is not
 * connected says why, can be tested on the spot, and blocks the creation until it connects.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const mocks = vi.hoisted(() => ({
  create: vi.fn(),
  getProviders: vi.fn(),
  testProvider: vi.fn(),
  getEffective: vi.fn(),
  getProfiles: vi.fn(),
  getSettings: vi.fn(),
  getSigningKeys: vi.fn(),
  perms: { hsmWrite: true },
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, o) => (o && o.error !== undefined ? `${key}:${o.error}` : key) }),
  Trans: ({ i18nKey, components }) => <span data-i18n={i18nKey}>{i18nKey}{components?.link}</span>,
}))

vi.mock('../../../services', () => ({
  casService: { create: mocks.create },
  hsmService: { getProviders: mocks.getProviders, getSigningKeys: mocks.getSigningKeys, testProvider: mocks.testProvider },
  policiesService: { getEffective: mocks.getEffective },
  systemService: { getComplianceProfiles: mocks.getProfiles },
  settingsService: { getAll: mocks.getSettings },
}))

vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }),
}))

vi.mock('../../../hooks', () => ({
  useWebSocket: () => ({ muteToasts: vi.fn() }),
  usePermission: () => ({ hasPermission: (p) => p !== 'write:hsm' || mocks.perms.hsmWrite }),
}))

vi.mock('../../../lib/utils', () => ({
  extractData: (r) => r?.data ?? r,
  cn: (...a) => a.filter(Boolean).join(' '),
  downloadBlob: vi.fn(),
}))

import { CreateCAModal } from '../CreateCAModal'
import { duplicateCA } from '../../../lib/duplicateCertificate'

const UNTESTED = { id: 4, name: 'fresh', provider_type: 'pkcs11', status: 'unknown', enabled: false, error_message: null }
const FAILED = { id: 5, name: 'broken', provider_type: 'openbao', status: 'error', enabled: false, error_message: 'PIN incorrect' }
const CONNECTED = { id: 6, name: 'live', provider_type: 'pkcs11', status: 'connected', enabled: true, error_message: null }

async function openOnHsm(providers) {
  mocks.getProviders.mockResolvedValue({ data: providers })
  render(<MemoryRouter><CreateCAModal open onClose={vi.fn()} cas={[]} onSuccess={vi.fn()} /></MemoryRouter>)
  fireEvent.change(screen.getByLabelText('common.commonName (CN)'), { target: { value: 'HSM CA' } })
  await waitFor(() => expect(mocks.getProviders).toHaveBeenCalled())
  fireEvent.click(screen.getByLabelText('cas.create.keyStorageHsm'))
  if (providers.length) fireEvent.change(await screen.findByLabelText('cas.create.hsmKeyLabel'), { target: { value: 'k1' } })
}

const createButton = () => screen.getByText('common.createCA').closest('button')
const providerSelect = () => screen.getByLabelText('cas.create.hsmProvider')

describe('CreateCAModal, HSM provider states', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.perms.hsmWrite = true
    mocks.getEffective.mockResolvedValue({ data: { allowed_key_types: null, allowed_digests: null } })
    mocks.getProfiles.mockResolvedValue({ data: [] })
    mocks.getSettings.mockResolvedValue({ data: { compliance_profile_default: '' } })
    mocks.getSigningKeys.mockResolvedValue({ data: [] })
  })

  it('lists a never tested provider with its state, says why and keeps the creation off', async () => {
    await openOnHsm([UNTESTED])
    const options = [...providerSelect().options].filter((o) => o.value)
    expect(options.map((o) => o.textContent)).toEqual(['cas.create.hsmProviderNotTestedOption'])
    expect(providerSelect().value).toBe('4')
    expect(screen.getByText('cas.create.hsmProviderUntested')).toBeTruthy()
    expect(createButton().disabled).toBe(true)
  })

  it('tests the provider on the spot and enables the creation once it connects', async () => {
    await openOnHsm([UNTESTED])
    mocks.testProvider.mockResolvedValue({ data: { success: true } })
    mocks.getProviders.mockResolvedValue({ data: [{ ...UNTESTED, status: 'connected', enabled: true }] })
    const button = screen.getByText('common.testConnection').closest('button')
    button.focus()
    fireEvent.click(button)
    await waitFor(() => expect(mocks.testProvider).toHaveBeenCalledWith(4))
    await waitFor(() => expect(createButton().disabled).toBe(false))
    expect(screen.queryByText('cas.create.hsmProviderUntested')).toBeNull()
    expect(providerSelect().value).toBe('4')
    // The button is gone: the focus goes back to the provider selector, not to the page
    await waitFor(() => expect(document.activeElement).toBe(providerSelect()))
  })

  it('shows the message of the last failed test, and the new one after a failed retest', async () => {
    await openOnHsm([FAILED])
    expect([...providerSelect().options].map((o) => o.textContent)).toContain('cas.create.hsmProviderTestFailedOption')
    expect(screen.getByText('cas.create.hsmProviderLastTestFailed:PIN incorrect')).toBeTruthy()
    mocks.testProvider.mockRejectedValue(Object.assign(new Error('Token absent'), { data: { type: 'urn:ucm:problem:connection-test-failed' } }))
    mocks.getProviders.mockResolvedValue({ data: [{ ...FAILED, error_message: 'Token absent' }] })
    fireEvent.click(screen.getByText('common.testConnection'))
    expect(await screen.findByText('cas.create.hsmProviderLastTestFailed:Token absent')).toBeTruthy()
    // The outcome is in a live region, announced when it changes
    expect(screen.getByRole('status')).toHaveTextContent('cas.create.hsmProviderLastTestFailed:Token absent')
    expect(createButton().disabled).toBe(true)
  })

  it('without write:hsm, no test button but who to ask', async () => {
    mocks.perms.hsmWrite = false
    await openOnHsm([UNTESTED])
    expect(screen.queryByText('common.testConnection')).toBeNull()
    expect(screen.getByText('cas.create.hsmAskAdmin')).toBeTruthy()
  })

  it('picks the first connected provider first', async () => {
    await openOnHsm([UNTESTED, CONNECTED])
    expect(providerSelect().value).toBe('6')
    expect(screen.queryByText('cas.create.hsmProviderUntested')).toBeNull()
    expect(createButton().disabled).toBe(false)
  })

  it('says no provider is configured, with the way to HSM Management', async () => {
    await openOnHsm([])
    const line = document.querySelector('[data-i18n="cas.create.hsmNoProviderConfigured"]')
    expect(line).toBeTruthy()
    expect(line.querySelector('a').getAttribute('href')).toBe('/hsm')
    expect(createButton().disabled).toBe(true)
  })

  it('a duplicate whose provider is not connected stays on it, says why and keeps the creation off', async () => {
    mocks.getProviders.mockResolvedValue({ data: [UNTESTED] })
    const source = {
      id: 12, name: 'HSM Root', type: 'root', is_root: true, subject: 'O=Example,CN=HSM Root', issuer: 'O=Example,CN=HSM Root',
      imported_from: 'generated', key_type: 'EC-P256', valid_from: '2026-01-01T00:00:00Z', valid_to: '2030-12-31T00:00:00Z',
      hash_algorithm: 'SHA-256', uses_hsm: true, hsm_provider_id: 4, hsm_provider_name: 'fresh',
    }
    render(<MemoryRouter><CreateCAModal open onClose={vi.fn()} cas={[]} onSuccess={vi.fn()}
      initialData={duplicateCA(source).initialData} /></MemoryRouter>)
    await waitFor(() => expect(screen.getByLabelText('cas.create.keyStorageHsm')).toBeChecked())
    expect(providerSelect().value).toBe('4')
    expect(screen.getByText('cas.create.hsmProviderUntested')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('common.commonName (CN)'), { target: { value: 'HSM Root 2' } })
    fireEvent.change(screen.getByLabelText('cas.create.hsmKeyLabel'), { target: { value: 'k2' } })
    expect(createButton().disabled).toBe(true)
  })
})
