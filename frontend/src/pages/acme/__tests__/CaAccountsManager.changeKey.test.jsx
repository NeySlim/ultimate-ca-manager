/** Replacing the key of a registered CA account: who sees the action, what is sent, and what a refusal leaves on screen. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

const told = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showConfirm: vi.fn() }))
const rights = vi.hoisted(() => ({ canDelete: true }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, o) => (o?.name ? `${key}:${o.name}` : key), i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts', () => ({ useNotification: () => told, useMobile: () => ({ isMobile: false }) }))
vi.mock('../../../hooks', () => ({
  useClipboard: () => ({ copy: vi.fn() }), usePermission: () => ({ canWrite: () => true, canDelete: () => rights.canDelete }),
}))
vi.mock('../DnsUpdateKeysPanel', () => ({ default: () => null }))
const api = vi.hoisted(() => ({ changeCaAccountKey: vi.fn(), registerCaAccount: vi.fn() }))
vi.mock('../../../services', () => ({ acmeService: api }))

import CaAccountsView from '../client/CaAccountsView'
import { WithDockSlot } from '../../protocols/__tests__/withDockSlot'

const account = (extra = {}) => ({
  id: 7, label: 'Actalis', directory_url: 'https://ca.example/dir', email: 'a@example.com', account_key_algorithm: 'ES384',
  key_change_pending: null, is_default: true, is_registered: true, account_url: 'https://ca.example/acct/1', ...extra,
})
const TYPES = ['RS256', 'ES256', 'ES384', 'ML-DSA-65']
const reload = vi.fn()

const open = async (acct = account(), types = TYPES) => {
  const user = userEvent.setup()
  render(<WithDockSlot><CaAccountsView data={{ accounts: [acct], settings: { account_key_types: types }, loading: false, reload }} /></WithDockSlot>)
  await user.click(screen.getByRole('button', { name: 'Actalis' }))
  return user
}
const menu = async (user) => user.click(await screen.findByRole('button', { name: 'inspector.moreActions:Actalis' }))
const action = () => screen.queryByRole('menuitem', { name: 'acme.changeKey' })
const dialog = () => screen.queryByRole('dialog')
const start = async (...args) => {
  const user = await open(...args)
  await menu(user)
  await user.click(action())
  return user
}
const send = (user) => user.click(within(dialog()).getByRole('button', { name: 'acme.changeKey' }))

beforeEach(() => {
  vi.clearAllMocks()
  rights.canDelete = true
  api.changeCaAccountKey.mockResolvedValue({ data: {} })
})

describe('the action', () => {
  it('needs the right of the deactivation', async () => {
    rights.canDelete = false
    await menu(await open(account({ is_default: false })))
    expect(screen.getByRole('menuitem', { name: 'acme.setDefault' })).toBeInTheDocument()
    expect(action()).toBeNull()
  })

  it('is not offered before the registration', async () => {
    await menu(await open(account({ is_registered: false, account_url: null })))
    expect(screen.getByRole('menuitem', { name: 'common.delete' })).toBeInTheDocument()
    expect(action()).toBeNull()
  })
})

describe('the dialog', () => {
  it('starts on the present type, offers what the server accepts and says what happens', async () => {
    await start()
    const list = within(dialog()).getByRole('combobox', { name: 'acme.newKeyType' })
    expect(list).toHaveValue('ES384')
    expect([...list.options].map((o) => o.value)).toEqual(['ES256', 'ES384', 'RS256', 'ML-DSA-65'])
    expect(within(dialog()).getByText('acme.changeKeyText')).toBeInTheDocument()
  })

  it('sends the type chosen, then closes and reads the accounts again', async () => {
    const user = await start()
    await user.selectOptions(within(dialog()).getByRole('combobox'), 'ML-DSA-65')
    expect(within(dialog()).getByText('acme.accountKeyMldsaSupport')).toBeInTheDocument()
    await send(user)
    await waitFor(() => expect(dialog()).toBeNull())
    expect(api.changeCaAccountKey).toHaveBeenCalledExactlyOnceWith(7, 'ML-DSA-65')
    expect(told.showSuccess).toHaveBeenCalledWith('acme.caAccountKeyChanged')
    expect(reload).toHaveBeenCalled()
  })

  it('stays open on a refusal, shows why and reads the accounts again', async () => {
    api.changeCaAccountKey.mockRejectedValue(Object.assign(new Error('2 order(s) of this account await'), { status: 409 }))
    const user = await start()
    await send(user)
    await waitFor(() => expect(told.showError).toHaveBeenCalledWith(expect.stringContaining('2 order(s)')))
    expect(dialog()).toBeInTheDocument()
    expect(reload).toHaveBeenCalled()
  })
})

it('says that a change awaits the CA, and nothing otherwise', async () => {
  await open(account({ key_change_pending: 'RS256' }))
  expect(await screen.findByText('acme.keyChangePending:RS256')).toBeInTheDocument()
})

it('offers to register a registered account only while its key changes', async () => {
  api.registerCaAccount.mockResolvedValue({ message: 'ok' })
  const user = await open(account({ key_change_pending: 'RS256' }))
  await user.click(await screen.findByRole('button', { name: 'acme.registerAccount' }))
  expect(api.registerCaAccount).toHaveBeenCalledWith(7, 'a@example.com')
})

it.each(['en', 'fr', 'es', 'de', 'it', 'pt', 'ru', 'uk', 'zh', 'ja'])('names the button that ends the change (%s)', async (lang) => {
  const { acme } = (await import(`../../../i18n/locales/${lang}.json`)).default
  expect(acme.keyChangePending).toContain('{{name}}')
  expect(acme.keyChangePending).toContain(acme.registerAccount)
})

it('says nothing of a change when none is under way', async () => {
  await open()
  expect(await screen.findByText('acme.accountUrl')).toBeInTheDocument()
  expect(screen.queryByText('acme.keyChange')).toBeNull()
  expect(screen.queryByRole('button', { name: 'acme.registerAccount' })).toBeNull()
})
