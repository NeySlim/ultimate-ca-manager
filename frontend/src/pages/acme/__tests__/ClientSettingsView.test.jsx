/**
 * The settings of the ACME client: one draft saved in one request holding only what changed, the server's bounds
 * checked first, the DNS-01 resolvers, and the certificate key type offered where this server can use it.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn() }))
vi.mock('../../../contexts', () => ({ useNotification: () => notify, useMobile: () => ({ isMobile: false }) }))
vi.mock('../../../hooks', () => ({ useClipboard: () => ({ copy: vi.fn() }), usePermission: () => ({ canWrite: () => true }) }))

const getEffective = vi.fn()
const updateClientSettings = vi.fn()
vi.mock('../../../services', () => ({
  policiesService: { getEffective: (...a) => getEffective(...a) },
  acmeService: { updateClientSettings: (...a) => updateClientSettings(...a) },
}))

import ClientSettingsView from '../client/ClientSettingsView'
import { apiContract } from '../../../test/apiContract'

// What the server answers before any save
const SETTINGS = apiContract('settings_defaults').acme_client
const renderTab = ({ clientSettings = SETTINGS, onSaved = vi.fn() } = {}) => render(<div className="atl"><ClientSettingsView settings={clientSettings} onSaved={onSaved} /></div>, { wrapper: MemoryRouter })
const save = () => fireEvent.click(document.getElementById('settings-save'))

beforeEach(() => {
  vi.clearAllMocks()
  getEffective.mockResolvedValue({ data: {} })
  updateClientSettings.mockResolvedValue({})
})

describe('the ACME client settings', () => {
  it('saves only what changed, in one request, the days as a number', async () => {
    const onSaved = vi.fn()
    renderTab({ onSaved })
    fireEvent.change(screen.getByRole('textbox', { name: 'acme.renewalDays' }), { target: { value: '45' } })
    fireEvent.change(screen.getByRole('combobox', { name: 'acme.defaultEnvironment' }), { target: { value: 'production' } })
    save()
    await waitFor(() => expect(updateClientSettings).toHaveBeenCalledWith({ renewal_days: 45, environment: 'production' }))
    expect(onSaved).toHaveBeenCalled()
  })

  it.each([['acme.renewalDays', '61'], ['acme.dnsPropagationDelay', '301'], ['acme.dnsPropagationTimeout', '-1'], ['acme.tlsAlpnPort', '0']])(
    'refuses %s at %s before any request', (label, value) => {
      renderTab()
      const input = screen.getByRole('textbox', { name: label })
      fireEvent.change(input, { target: { value } })
      save()
      expect(input).toHaveAttribute('aria-invalid', 'true')
      expect(updateClientSettings).not.toHaveBeenCalled()
    })

  it('shows the environment options without a hard-coded (Test)/(Live) suffix', () => {
    renderTab()
    const select = screen.getByRole('combobox', { name: 'acme.defaultEnvironment' })
    const byValue = (value) => Array.from(select.options).find((o) => o.value === value)
    for (const value of ['staging', 'production']) {
      expect(byValue(value).textContent).not.toContain('(Test)')
      expect(byValue(value).textContent).not.toContain('(Live)')
    }
    expect(byValue('staging').textContent).toBe('acme.environmentStagingOption')
    expect(byValue('production').textContent).toBe('acme.environmentProductionOption')
  })

  it('puts the draft back on reset', () => {
    renderTab()
    const days = screen.getByRole('textbox', { name: 'acme.renewalDays' })
    fireEvent.change(days, { target: { value: '45' } })
    fireEvent.click(screen.getByRole('button', { name: 'sectioned.undo' }))
    expect(days).toHaveValue('30')
  })
})

describe('DNS-01 resolvers', () => {
  const resolvers = () => screen.queryByRole('textbox', { name: 'acme.dnsResolvers' })
  it('defaults to automatic, with the resolver list', () => {
    renderTab()
    expect(screen.getByRole('combobox', { name: 'acme.dnsResolverMode' })).toHaveValue('auto')
    expect(resolvers()).toBeInTheDocument()
  })

  it('hides the resolver list in system mode, and saves the mode', async () => {
    renderTab()
    fireEvent.change(screen.getByRole('combobox', { name: 'acme.dnsResolverMode' }), { target: { value: 'system' } })
    expect(resolvers()).not.toBeInTheDocument()
    save()
    await waitFor(() => expect(updateClientSettings).toHaveBeenCalledWith({ dns01_resolver_mode: 'system' }))
  })
})

describe('certificate key type', () => {
  const PQ = ['ML-DSA-44', 'ML-DSA-65', 'ML-DSA-87']
  const offered = () => Array.from(screen.getByRole('combobox', { name: 'acme.keyType' }).options).map((o) => o.value)

  it('offers the three ML-DSA levels', async () => {
    renderTab()
    await waitFor(() => expect(getEffective).toHaveBeenCalled())
    expect(offered()).toEqual(expect.arrayContaining(PQ))
  })

  it.each([['in FIPS mode', { fips: true }], ['on a build without it', { ml_dsa: false }]])('offers no ML-DSA %s', async (_n, effective) => {
    getEffective.mockResolvedValue({ data: effective })
    renderTab()
    await waitFor(() => expect(offered().filter((v) => PQ.includes(v))).toEqual([]))
    expect(offered()).toContain('EC-P256')
  })

  it.each([
    ['ML-DSA-65', { fips: true }, true], ['EC-BP256', { fips: true }, true],
    ['ML-DSA-65', { ml_dsa: false }, true], ['ML-DSA-65', {}, false], ['EC-P256', { fips: true }, false],
  ])('flags a saved %s the server no longer offers (%o): %s', async (keyType, effective, flagged) => {
    getEffective.mockResolvedValue({ data: effective })
    renderTab({ clientSettings: { ...SETTINGS, key_type: keyType } })
    await waitFor(() => expect(getEffective).toHaveBeenCalled())
    if (flagged) expect(await screen.findByText('acme.keyTypeUnavailable')).toBeInTheDocument()
    else {
      await new Promise((r) => setTimeout(r, 20))
      expect(screen.queryByText('acme.keyTypeUnavailable')).toBeNull()
    }
  })

  it.each([['picked', SETTINGS, 'ML-DSA-65'], ['saved', { ...SETTINGS, key_type: 'ML-DSA-65' }, null]])(
    'keeps in the list, and flags, the key %s that the server withdraws, until another is picked', async (_, clientSettings, picked) => {
      let answer
      getEffective.mockReturnValue(new Promise((resolve) => { answer = resolve }))
      renderTab({ clientSettings })
      const list = screen.getByRole('combobox', { name: 'acme.keyType' })
      if (picked) fireEvent.change(list, { target: { value: picked } })
      await waitFor(() => expect(answer).toBeTypeOf('function'))
      answer({ data: { fips: true } })
      expect(await screen.findByText('acme.keyTypeUnavailable')).toBeInTheDocument()
      expect(list).toHaveValue('ML-DSA-65')
      expect(list.selectedOptions[0]).toHaveTextContent('ML-DSA-65')
      fireEvent.change(list, { target: { value: 'EC-P384' } })
      expect(screen.queryByText('acme.keyTypeUnavailable')).toBeNull()
      expect(offered()).not.toContain('ML-DSA-65')
      save()
      await waitFor(() => expect(updateClientSettings).toHaveBeenCalledWith({ key_type: 'EC-P384' }))
    })
})
