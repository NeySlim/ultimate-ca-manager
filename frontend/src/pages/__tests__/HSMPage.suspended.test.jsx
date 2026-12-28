/**
 * A module that refused its PIN: the page says so, asks it nothing more, and spends one attempt only
 * once someone has read that the module counts it.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { pickAction } from '../../test/moreActions'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts ? `${key} ${JSON.stringify(opts)}` : key),
    i18n: { language: 'fr', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ i18nKey }) => i18nKey,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

const notify = vi.hoisted(() => ({
  showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(),
  showConfirm: vi.fn().mockResolvedValue(true),
}))
const perms = vi.hoisted(() => ({ write: true, del: true }))
vi.mock('../../contexts', () => ({ useNotification: () => notify, useMobile: () => ({ isMobile: false }) }))
vi.mock('../../hooks', async () => {
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  return {
    usePersistedState: persisted.usePersistedState,
    usePermission: () => ({ canWrite: () => perms.write, canDelete: () => perms.del, hasPermission: () => true, canRead: () => true }),
    useClipboard: () => ({ copy: vi.fn(), isCopied: () => false }),
  }
})
vi.mock('../../lib/policyAlgorithms', () => ({ useFipsMode: () => false, useKeyPlatform: () => ({ fips: false, fipsKeys: null }) }))
vi.mock('../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))

const svc = vi.hoisted(() => ({
  getProviders: vi.fn(), getStatus: vi.fn(), getKeys: vi.fn(), getProvider: vi.fn(), testProvider: vi.fn(), deleteKey: vi.fn(), deleteProvider: vi.fn(),
  updateProvider: vi.fn(), retryProvider: vi.fn(), syncKeys: vi.fn(), createProvider: vi.fn(),
}))
vi.mock('../../services', () => ({ hsmService: svc }))

import { apiContract } from '../../test/apiContract'
import { renderAtUrl } from '../../test/dockUrl'
import HSMPage from '../HSMPage'

const [ROW] = apiContract('hsm_providers_list')
const SUSPENDED = { ...ROW, id: 1, name: 'Partition 1', type: 'pkcs11', provider_type: 'pkcs11', status: 'error', key_count: 2,
  suspended: true, failure_cause: 'credentials_refused', failing_since: '2026-12-28T08:00:00Z', error_message: 'internal words' }
const HEALTHY = { ...SUSPENDED, status: 'connected', suspended: false, failure_cause: null, failing_since: null, error_message: null }
const failed = (reason) => Object.assign(new Error('server words'), {
  status: 400, data: { type: 'urn:ucm:problem:connection-test-failed', details: { reason } } })

const served = (provider) => {
  svc.getProviders.mockResolvedValue({ data: [provider] })
  svc.getProvider.mockResolvedValue({ data: { ...provider, call_timeout: 20 } })
}
beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  perms.write = true
  svc.getStatus.mockResolvedValue({ data: { ready: true } })
  svc.getKeys.mockResolvedValue({ data: [] })
  notify.showConfirm.mockResolvedValue(true)
  served(SUSPENDED)
})
const openDock = async () => {
  renderAtUrl(<HSMPage />, '/hsm?item=1')
  return screen.findByRole('complementary')
}

describe('a suspended provider', () => {
  it('names the cause and its date, and offers neither a test nor a sync', async () => {
    const dock = await openDock()
    const notice = dock.querySelector('#hsm-error')
    expect(notice).toHaveClass('bad')
    expect(notice).toHaveTextContent('hsm.failure.credentials_refused')
    expect(notice).toHaveTextContent('hsm.suspendedWhat')
    expect(notice).toHaveTextContent('hsm.failingSince')
    expect(notice).not.toHaveTextContent('internal words')
    expect(within(dock).getAllByText('hsm.states.suspended').length).toBeGreaterThan(0)
    expect(dock.querySelector('#hsm-test')).toBeNull()
    expect(dock.querySelector('#hsm-sync')).toBeNull()
  })

  it('retries once, after a confirmation that says the attempt counts', async () => {
    svc.retryProvider.mockImplementation(async () => { served(HEALTHY); return { data: { success: true, message: 'ok' } } })
    const dock = await openDock()
    fireEvent.click(dock.querySelector('#hsm-retry'))
    await waitFor(() => expect(svc.retryProvider).toHaveBeenCalledWith(1))
    expect(notify.showConfirm).toHaveBeenCalledWith('hsm.retryConfirm', expect.objectContaining({ confirmText: 'hsm.retryOnce' }))
    await waitFor(() => expect(dock.querySelector('#hsm-error')).toBeNull())
    expect(dock.querySelector('#hsm-test')).toBeTruthy()
    expect(svc.retryProvider).toHaveBeenCalledTimes(1)
  })

  it('makes no attempt when the confirmation is declined', async () => {
    notify.showConfirm.mockResolvedValue(false)
    const dock = await openDock()
    fireEvent.click(dock.querySelector('#hsm-retry'))
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalled())
    await waitFor(() => expect(dock.querySelector('#hsm-retry')).toBeEnabled())
    expect(svc.retryProvider).not.toHaveBeenCalled()
  })

  it('offers no retry to an account that only reads', async () => {
    perms.write = false
    const dock = await openDock()
    expect(dock.querySelector('#hsm-error')).toBeTruthy()
    expect(dock.querySelector('#hsm-retry')).toBeNull()
    expect(dock.querySelector('#hsm-test')).toBeNull()
  })
})

describe('a test that fails', () => {
  it.each(['credentials_refused', 'timeout', 'unreachable'])('says %s in words and shows the new state', async (reason) => {
    served(HEALTHY)
    svc.testProvider.mockImplementation(async () => {
      served({ ...SUSPENDED, suspended: reason === 'credentials_refused', failure_cause: reason })
      throw failed(reason)
    })
    const dock = await openDock()
    fireEvent.click(dock.querySelector('#hsm-test'))
    await waitFor(() => expect(notify.showError).toHaveBeenCalledWith(`hsm.failure.${reason}`))
    await waitFor(() => expect(dock.querySelector('#hsm-error')).toHaveTextContent(`hsm.failure.${reason}`))
  })
})

describe('the time limit of a call', () => {
  it('is shown with the configuration and saved from the form', async () => {
    served(HEALTHY)
    const dock = await openDock()
    fireEvent.click(within(dock).getByRole('tab', { name: 'common.config' }))
    await waitFor(() => expect(within(dock).getByText('hsm.callTimeout', { selector: 'dt' }).closest('div.row')).toHaveTextContent('20'))
    pickAction(within(dock).getByRole('button', { name: /^inspector\.moreActions/ }), 'common.edit')
    const field = await screen.findByLabelText('hsm.callTimeout')
    expect(field).toHaveValue(20)
    fireEvent.change(field, { target: { value: '45' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(svc.updateProvider).toHaveBeenCalled())
    expect(svc.updateProvider.mock.calls[0][1].config.call_timeout).toBe(45)
    fireEvent.click(await screen.findByRole('tab', { name: 'common.config' }))
  })

  it('left blank, is the default of the server', async () => {
    served(HEALTHY)
    const dock = await openDock()
    pickAction(within(dock).getByRole('button', { name: /^inspector\.moreActions/ }), 'common.edit')
    fireEvent.change(await screen.findByLabelText('hsm.callTimeout'), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(svc.updateProvider).toHaveBeenCalled())
    expect(svc.updateProvider.mock.calls[0][1].config).not.toHaveProperty('call_timeout')
  })
})

describe('the keys of a suspended provider nobody read', () => {
  const SECTION = '/hsm?item=1&section=keys'
  it('does not ask for a test it withholds, nor offers to make a key', async () => {
    served({ ...SUSPENDED, key_count: 0 })
    renderAtUrl(<HSMPage />, SECTION)
    const dock = await screen.findByRole('complementary')
    expect(await within(dock).findByText('hsm.keysSuspendedHint')).toBeInTheDocument()
    expect(dock).not.toHaveTextContent('hsm.keysUnreadHint')
    expect(dock.querySelector('#hsm-generate')).toBeNull()
  })

  it('says how to read them when the module may be asked, and offers to make one', async () => {
    served({ ...HEALTHY, status: 'unknown', key_count: 0 })
    renderAtUrl(<HSMPage />, SECTION)
    const dock = await screen.findByRole('complementary')
    expect(await within(dock).findByText('hsm.keysUnreadHint')).toBeInTheDocument()
    expect(dock.querySelector('#hsm-generate')).toBeTruthy()
  })
})
