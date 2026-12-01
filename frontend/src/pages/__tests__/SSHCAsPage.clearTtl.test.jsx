/**
 * SSHCAsPage: emptying the default or maximum validity of a CA sends null, so the server clears it;
 * the edit form shows the key type of the CA and the panel keeps it once saved.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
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
const update = vi.fn()
const getEffective = vi.fn()
vi.mock('../../services', () => ({
  sshCasService: { getAll: (...a) => getAll(...a), create: (...a) => create(...a), update: (...a) => update(...a), importCA: vi.fn() },
  policiesService: { getEffective: (...a) => getEffective(...a) },
}))

import { apiContract } from '../../test/apiContract'
import SSHCAsPage from '../SSHCAsPage'

// The server's answers (contracts/api/ssh_cas_*.json): an ECDSA P-384 CA, not the form's default
const [LISTED] = apiContract('ssh_cas_list')
const CA = { ...LISTED, id: 1, descr: 'Users CA', default_ttl: 28800, max_ttl: 86400, default_extensions: [] }
const SAVED = { ...apiContract('ssh_cas_detail'), id: 1, descr: 'Users CA', default_ttl: 28800, max_ttl: 86400 }

async function editCa() {
  render(<MemoryRouter><SSHCAsPage /></MemoryRouter>)
  await waitFor(() => expect(getAll).toHaveBeenCalled())
  fireEvent.click((await screen.findAllByText('Users CA'))[0])
  // Edit is in the panel's « ⋯ » menu
  fireEvent.click(await waitFor(() => { const b = document.querySelector('aside#inspector [data-ssh-ca-menu]'); expect(b).not.toBeNull(); return b }))
  fireEvent.click(await waitFor(() => { const b = document.querySelector('[data-action="cert-edit"]'); expect(b).not.toBeNull(); return b }))
  await waitFor(() => expect(getEffective).toHaveBeenCalled())
  return document.querySelector('form')
}

describe('SSHCAsPage durations', () => {
  beforeEach(() => {
    window.localStorage.clear()
    vi.clearAllMocks()
    getAll.mockResolvedValue({ data: [CA] })
    getEffective.mockResolvedValue({ data: { allowed_key_types: null } })
    update.mockResolvedValue({ data: SAVED })
  })

  it('sends null for a field emptied on edit', async () => {
    const form = await editCa()
    const inputs = [...form.querySelectorAll('input')].filter((i) => i.value === '28800' || i.value === '86400')
    expect(inputs).toHaveLength(2)
    inputs.forEach((i) => fireEvent.change(i, { target: { value: '' } }))
    fireEvent.click(form.querySelector('button[type="submit"]'))
    await waitFor(() => expect(update).toHaveBeenCalled())
    const sent = update.mock.calls[0][1]
    expect(sent.default_ttl).toBeNull()
    expect(sent.max_ttl).toBeNull()
  })

  it('keeps a value that is still there', async () => {
    const form = await editCa()
    fireEvent.click(form.querySelector('button[type="submit"]'))
    await waitFor(() => expect(update).toHaveBeenCalled())
    expect(update.mock.calls[0][1].default_ttl).toBe(28800)
  })

  it('shows the key type of the CA, sends none, and the panel keeps it once saved', async () => {
    expect(CA.key_type).toBe('ecdsa-p384')
    const form = await editCa()
    const algorithm = [...form.querySelectorAll('select')].find((el) => [...el.options].some((o) => o.value === 'ecdsa-p384'))
    expect(algorithm.value).toBe('ecdsa-p384')
    fireEvent.click(form.querySelector('button[type="submit"]'))
    await waitFor(() => expect(update).toHaveBeenCalled())
    const sent = update.mock.calls[0][1]
    expect(sent).not.toHaveProperty('key_type')
    expect(sent).not.toHaveProperty('hsm_key_id')
    await waitFor(() => expect(document.querySelector('form')).toBeNull())
    const keyRow = within(document.querySelector('aside#inspector')).getByText('sshCas.keyType', { selector: 'dt' }).closest('div.row')
    expect(keyRow).toHaveTextContent('ecdsa-p384')
  })

  it('shows in the panel the validity the server saved, not the text typed', async () => {
    update.mockResolvedValue({ data: { ...SAVED, default_ttl: 43200 } })
    const form = await editCa()
    const ttl = [...form.querySelectorAll('input')].find((i) => i.value === '28800')
    fireEvent.change(ttl, { target: { value: '12h' } })
    fireEvent.click(form.querySelector('button[type="submit"]'))
    await waitFor(() => expect(update.mock.calls[0][1].default_ttl).toBe('12h'))
    await waitFor(() => expect(document.querySelector('form')).toBeNull())
    const dock = document.querySelector('aside#inspector')
    fireEvent.click(within(dock).getByRole('tab', { name: 'sshCas.configuration' }))
    expect(within(dock).getByText('sshCas.defaultTtl', { selector: 'dt' }).closest('div.row')).toHaveTextContent('43200')
  })
})

