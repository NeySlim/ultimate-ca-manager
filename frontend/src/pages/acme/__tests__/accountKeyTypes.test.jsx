/** The key type of an ACME CA account: the lists follow what the server accepts, and the ML-DSA note shows for ML-DSA alone. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, o) => (o?.name ? `${key}:${o.name}` : key), i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showConfirm: vi.fn() }), useMobile: () => ({ isMobile: false }),
}))
vi.mock('../../../hooks', () => ({
  useClipboard: () => ({ copy: vi.fn() }), usePermission: () => ({ canWrite: () => true, canDelete: () => true }),
}))
vi.mock('../DnsUpdateKeysPanel', () => ({ default: () => null }))
const api = vi.hoisted(() => ({ updateClientSettings: vi.fn(), createCaAccount: vi.fn() }))
vi.mock('../../../services', () => ({ policiesService: { getEffective: () => Promise.resolve({ data: {} }) }, acmeService: api }))

import ClientSettingsView from '../client/ClientSettingsView'
import CaAccountsView from '../client/CaAccountsView'
import { WithDockSlot } from '../../protocols/__tests__/withDockSlot'
import { apiContract } from '../../../test/apiContract'

const CLASSICAL = ['ES256', 'ES384', 'RS256']
const MLDSA = ['ML-DSA-44', 'ML-DSA-65', 'ML-DSA-87']
const SERVER = ['RS256', 'ES256', 'ES384', ...MLDSA]
const NOTE = 'acme.accountKeyMldsaSupport'
const list = () => screen.getByRole('combobox', { name: 'acme.accountKeyType' })
const values = () => [...list().options].map((o) => o.value)
const pick = (value) => fireEvent.change(list(), { target: { value } })

const settings = (extra) => ({ ...apiContract('settings_defaults').acme_client, ...extra })
const showSettings = (s) => render(<div className="atl"><ClientSettingsView settings={s} onSaved={vi.fn()} /></div>, { wrapper: MemoryRouter })
const showForm = (s, accounts = []) => render(<WithDockSlot>
  <CaAccountsView data={{ accounts, settings: s, loading: false, reload: vi.fn() }} creating={!accounts.length} onCreating={vi.fn()} />
</WithDockSlot>)

beforeEach(() => {
  api.updateClientSettings.mockReset().mockResolvedValue({})
  api.createCaAccount.mockReset().mockResolvedValue({})
})

describe.each([['the settings', showSettings], ['the account form', showForm]])('%s', (_name, show) => {
  it.each([
    ['everything', SERVER, [...CLASSICAL, ...MLDSA]],
    ['what a FIPS module approves', ['RS256', 'ES256', 'ES384', 'ML-DSA-65'], [...CLASSICAL, 'ML-DSA-65']],
    ['no ML-DSA', ['RS256', 'ES256', 'ES384'], CLASSICAL],
    ['a server that does not say', undefined, CLASSICAL],
  ])('offers what the server accepts: %s', (_case, account_key_types, offered) => {
    show(settings({ account_key_types }))
    expect(values()).toEqual(offered)
  })

  it('names ML-DSA as post-quantum', () => {
    show(settings({ account_key_types: SERVER }))
    expect([...list().options].slice(3).map((o) => o.textContent)).toEqual(MLDSA.map((n) => `acme.accountKeyPostQuantum:${n}`))
  })

  it('shows the note for ML-DSA alone', () => {
    show(settings({ account_key_types: SERVER }))
    expect(screen.queryByText(NOTE)).toBeNull()
    for (const value of MLDSA) {
      pick(value)
      expect(screen.getByText(NOTE)).toBeInTheDocument()
    }
    for (const value of CLASSICAL) {
      pick(value)
      expect(screen.queryByText(NOTE)).toBeNull()
    }
  })
})

it('keeps a saved type the server withdrew in the list, until another is saved', async () => {
  showSettings(settings({ account_key_type: 'ML-DSA-44', account_key_types: ['RS256', 'ES256', 'ES384'] }))
  expect(list()).toHaveValue('ML-DSA-44')
  pick('ES384')
  expect(values()).toEqual(CLASSICAL)
  fireEvent.click(document.getElementById('settings-save'))
  await waitFor(() => expect(api.updateClientSettings).toHaveBeenCalledWith({ account_key_type: 'ES384' }))
})

it('sends the type picked, and says nothing of it once a key is pasted', async () => {
  showForm(settings({ account_key_types: SERVER }))
  pick('ML-DSA-44')
  const fill = (name, value) => fireEvent.change(screen.getByLabelText(name, { exact: false }), { target: { value } })
  fill('acme.importAccountKey', 'PEM')
  expect(screen.queryByText(NOTE)).toBeNull()
  fill('acme.importAccountKey', '')
  fill('acme.caLabel', 'PQ')
  fill('acme.contactEmail', 'a@example.com')
  fireEvent.submit(list().closest('form'))
  await waitFor(() => expect(api.createCaAccount).toHaveBeenCalledWith(expect.objectContaining({ account_key_algorithm: 'ML-DSA-44' })))
})

it('names the ML-DSA key of an account being edited, without the note', async () => {
  showForm(settings({ account_key_types: CLASSICAL }), [{
    id: 1, label: 'PQ CA', directory_url: 'https://ca.example/dir', email: 'a@example.com', account_key_algorithm: 'ML-DSA-65', is_registered: true,
  }])
  fireEvent.click(screen.getByRole('button', { name: 'PQ CA' }))
  fireEvent.click(await screen.findByRole('button', { name: /common.edit/ }))
  expect(list()).toHaveValue('ML-DSA-65')
  expect(list()).toBeDisabled()
  expect(screen.queryByText(NOTE)).toBeNull()
})

it('shows an example of a key on several lines', () => {
  showForm(settings())
  expect(screen.getByLabelText('acme.importAccountKey', { exact: false }).placeholder.split('\n')).toEqual(
    ['-----BEGIN PRIVATE KEY-----', '...', '-----END PRIVATE KEY-----'])
})
