/** The code signing page (#537): its first steps, the profiles, their keys, the journal, and what a read-only account sees. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'
import { enT } from '../../../test/enT'
import { pickPanelAction } from '../../../test/moreActions'
import { REFERENCE, REFID, answers, key, profile, signature, signingCertificate, unfinished, webCertificate } from './samples'

const m = vi.hoisted(() => ({
  signing: { getProfiles: vi.fn(), createProfile: vi.fn(), updateProfile: vi.fn(), deleteProfile: vi.fn(), createKey: vi.fn(), getSignatures: vi.fn(), getSignature: vi.fn() },
  certificates: vi.fn(), tsa: vi.fn(), account: { deleteApiKey: vi.fn() }, users: { getAll: vi.fn(), deleteApiKey: vi.fn() },
  notify: { showSuccess: vi.fn(), showError: vi.fn(), showConfirm: vi.fn(), showPrompt: vi.fn() }, proof: vi.fn(), copy: vi.fn(), csv: vi.fn(), permissions: ['*'],
}))
vi.mock('react-i18next', async () => {
  const { enT: t } = await vi.importActual('../../../test/enT')
  return { useTranslation: () => ({ t, i18n: { language: 'en' } }), initReactI18next: { type: '3rdParty', init: vi.fn() } }
})
vi.mock('../../../services', () => ({
  codeSigningService: m.signing, certificatesService: { getAll: m.certificates }, tsaService: { getConfig: m.tsa }, accountService: m.account, usersService: m.users,
}))
vi.mock('../../../contexts', () => ({ useNotification: () => m.notify, useMobile: () => ({ isMobile: false }) }))
vi.mock('../../../hooks', () => ({
  useClipboard: () => ({ copy: m.copy }),
  usePermission: () => ({ username: 'admin', canWrite: (r) => m.permissions.includes('*') || m.permissions.includes(`write:${r}`), hasPermission: (p) => m.permissions.includes('*') || m.permissions.includes(p) }),
}))
vi.mock('../../../hooks/useAccountProof', () => ({ useAccountProof: () => m.proof }))
vi.mock('../../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))
vi.mock('../../../lib/utils', async (original) => ({ ...(await original()), exportToCSV: m.csv }))

import CodeSigningPage from '../../CodeSigningPage'

const LOCALES = import.meta.glob('../../../i18n/locales/*.json', { eager: true, import: 'default' })

let where
const Where = () => { where = useLocation(); return null }
const open = async (path = '/code-signing') => {
  render(<MemoryRouter initialEntries={[path]}><div className="atl"><CodeSigningPage /></div><Where /></MemoryRouter>)
  await waitFor(() => expect(m.signing.getProfiles).toHaveBeenCalled())
}
const dock = () => document.getElementById('inspector')
const openDock = async (id = answers.profile.id) => { await open(`/code-signing?item=${id}`); await waitFor(() => expect(dock()).toBeTruthy()); return within(dock()) }
const dialog = () => within(document.querySelector('dialog[open]'))
const type = (label, value) => fireEvent.change(dialog().getByLabelText(label), { target: { value } })
const T = (k, o) => enT(`codeSigning.${k}`, o)

beforeEach(() => {
  vi.clearAllMocks()
  m.permissions = ['*']
  m.signing.getProfiles.mockResolvedValue({ data: [profile()] })
  m.signing.getSignatures.mockResolvedValue({ data: [signature()], meta: answers.signaturesMeta })
  m.signing.updateProfile.mockResolvedValue({ data: {} })
  m.signing.createProfile.mockResolvedValue({ data: profile({ id: 6 }) })
  m.signing.deleteProfile.mockResolvedValue({ data: {} })
  m.certificates.mockResolvedValue({ data: [signingCertificate(), webCertificate()], meta: { total: 2 } })
  m.tsa.mockResolvedValue({ data: answers.timestampOn })
  m.account.deleteApiKey.mockResolvedValue({})
  m.users.deleteApiKey.mockResolvedValue({})
  m.notify.showConfirm.mockResolvedValue(true)
  m.proof.mockResolvedValue({ password: 'pw' })
  m.copy.mockResolvedValue(true)
})

describe('the first steps', () => {
  beforeEach(() => m.signing.getProfiles.mockResolvedValue({ data: [] }))
  const step = async (id) => waitFor(() => { const el = document.getElementById(`code-signing-step-${id}`); expect(el).toBeTruthy(); return el })

  it('ticks what exists and leads to the rest', async () => {
    m.tsa.mockResolvedValue({ data: answers.timestampOff })
    await open()
    expect(await step('certificate')).toHaveClass('done')
    // The number is said once: by the circle, never again in the title
    expect(within(await step('timestamp')).getByRole('img', { name: T('steps.number', { number: 2 }) })).toHaveTextContent('2')
    expect(within(await step('timestamp')).getByRole('heading')).toHaveTextContent(/^\D+$/)
    expect(within(await step('certificate')).queryByRole('link')).toBeNull()
    expect(await step('timestamp')).toHaveAttribute('aria-current', 'step')
    expect(within(await step('timestamp')).getByRole('link')).toHaveAttribute('href', '/tsa-config?tab=config')
    fireEvent.click(within(await step('profile')).getByRole('button'))
    expect(document.querySelector('[data-testid="code-signing-form"], dialog[open]')).toBeTruthy()
  })

  it('a web certificate is no code signing certificate', async () => {
    m.certificates.mockResolvedValue({ data: [webCertificate()], meta: { total: 1 } })
    await open()
    expect(await step('certificate')).toHaveClass('todo')
    expect(within(await step('certificate')).getByRole('link')).toHaveAttribute('href', '/certificates')
  })

  it('what it may not read is unknown, not to do, and the next step is one it can take', async () => {
    m.tsa.mockRejectedValue(Object.assign(new Error('Insufficient permissions'), { status: 403 }))
    await open()
    expect(await step('timestamp')).toHaveTextContent(enT('overview.tiles.state.unknown'))
    expect(await step('timestamp')).not.toHaveTextContent(enT('shell.setup.stateTodo'))
    expect(within(await step('timestamp')).queryByRole('link')).toBeNull()
    expect(await step('profile')).toHaveAttribute('aria-current', 'step')
  })

  it('certificates that could not be read are unknown too', async () => {
    m.certificates.mockRejectedValue(Object.assign(new Error('Insufficient permissions'), { status: 403 }))
    await open()
    expect(await step('certificate')).toHaveTextContent(enT('overview.tiles.state.unknown'))
  })

  it('an account that only reads gets no step and asks nothing for them', async () => {
    m.permissions = ['read:code_signing']
    await open()
    expect(await screen.findByText(T('empty'))).toBeVisible()
    expect(document.querySelector('.setup-steps')).toBeNull()
    expect(m.certificates).not.toHaveBeenCalled()
    expect(m.tsa).not.toHaveBeenCalled()
  })
})

describe('the profiles', () => {
  it('lists the state, the quota and the keys in use, and says why one cannot sign', async () => {
    m.signing.getProfiles.mockResolvedValue({ data: [
      profile({ keys: [key(), key({ id: 32, usable: false })] }),
      profile({ id: 7, name: 'Nightly', certificate: { ...profile().certificate, problem: { reason: 'validity', message: 'server words' } } }),
      profile({ id: 8, name: 'Old', enabled: false }),
      profile({ id: 9, name: 'Stampless', warnings: [answers.timestampUnavailable] }),
    ] })
    await open()
    const row = async (name) => (await screen.findByRole('button', { name })).closest('tr')
    expect(await row('Releases')).toHaveTextContent(T('quotaUse', { count: 1, quota: 60 }))
    expect(within(await row('Releases')).getByText('1', { selector: 'td, td *' })).toBeTruthy()
    expect(await row('Releases')).toHaveTextContent(enT('common.active'))
    expect(await row('Nightly')).toHaveTextContent(T('cannotSign'))
    expect(await row('Nightly')).toHaveTextContent(T('reasons.validity'))
    expect(await row('Old')).toHaveTextContent(enT('common.disabled'))
    expect(await row('Stampless')).toHaveTextContent(T('warnings.timestamp_unavailable'))
  })

  it('a refusal the interface does not know keeps the words of the server', async () => {
    m.signing.getProfiles.mockResolvedValue({ data: [profile({ certificate: { ...profile().certificate, problem: { reason: 'new_reason', message: 'server words' } } })] })
    expect((await openDock()).getByText('server words')).toBeVisible()
  })

  it('disables in one gesture, without a question', async () => {
    fireEvent.click((await openDock()).getByRole('button', { name: enT('common.disable') }))
    await waitFor(() => expect(m.signing.updateProfile).toHaveBeenCalledWith(answers.profile.id, { enabled: false }))
    expect(m.notify.showConfirm).not.toHaveBeenCalled()
    await waitFor(() => expect(m.signing.getProfiles).toHaveBeenCalledTimes(2))
  })

  it('a deletion says that the private key can be exported again', async () => {
    await openDock()
    pickPanelAction(dock(), enT('common.delete'))
    await waitFor(() => expect(m.signing.deleteProfile).toHaveBeenCalledWith(answers.profile.id))
    expect(m.notify.showConfirm.mock.calls[0][0]).toContain('exported again')
  })

  it('leads to its signatures and shows its warnings in words', async () => {
    m.signing.getProfiles.mockResolvedValue({ data: [profile({ name: 'R & D', warnings: [{ code: 'key_exported', message: 'raw' }] })] })
    const panel = await openDock()
    expect(panel.getByText(T('seeSignatures'))).toHaveAttribute('href', '/code-signing?tab=signatures&profile=R+%26+D')
    expect(panel.getByRole('link', { name: T('keySignatures', { name: 'Release pipeline' }) })).toHaveAttribute('href', `/code-signing?tab=signatures&key=${REFERENCE}`)
    expect(panel.getByText(REFERENCE)).toBeVisible()
    expect(panel.getByText(T('itsSignatures')).parentElement).toHaveTextContent(new RegExp(`^${T('itsSignatures')}$`))
    expect(panel.getByText(T('warnings.key_exported'))).toBeVisible()
    expect(panel.queryByText('raw')).toBeNull()
  })

  it('a key UCM did not generate, or cannot tell, is never said to be imported', async () => {
    m.signing.getProfiles.mockResolvedValue({ data: [profile({ warnings: [{ code: 'key_imported', message: 'raw' }] })] })
    expect((await openDock()).getByText('UCM did not generate this private key, or cannot tell: a copy may exist elsewhere.')).toBeVisible()
    for (const [lang, { codeSigning }] of Object.entries(LOCALES)) expect(codeSigning.warnings.key_imported, lang).not.toMatch(/import|импорт|імпорт|インポート|导入/i)
  })

  it('revokes its own key by the account, a colleague\'s by the users', async () => {
    m.signing.getProfiles.mockResolvedValue({ data: [profile({ keys: [key(), key({ id: 32, name: 'Theirs', owner: 'bob', owner_id: 3 }), key({ id: 33, name: 'Gone', usable: false })] })] })
    const panel = await openDock()
    expect(panel.queryByRole('button', { name: `${enT('common.revoke')} Gone` })).toBeNull()
    fireEvent.click(panel.getByRole('button', { name: `${enT('common.revoke')} Release pipeline` }))
    await waitFor(() => expect(m.account.deleteApiKey).toHaveBeenCalledWith(key().id))
    fireEvent.click(panel.getByRole('button', { name: `${enT('common.revoke')} Theirs` }))
    await waitFor(() => expect(m.users.deleteApiKey).toHaveBeenCalledWith(3, 32))
    expect(m.account.deleteApiKey).toHaveBeenCalledTimes(1)
    expect(m.users.getAll).not.toHaveBeenCalled()
  })

  it('a colleague\'s key has no revocation without write:users, its own key keeps it', async () => {
    m.permissions = ['read:code_signing', 'write:code_signing']
    m.signing.getProfiles.mockResolvedValue({ data: [profile({ keys: [key(), key({ id: 32, name: 'Theirs', owner: 'bob', owner_id: 3 })] })] })
    const panel = await openDock()
    expect(panel.getByText('Theirs')).toBeVisible()
    expect(panel.queryByRole('button', { name: `${enT('common.revoke')} Theirs` })).toBeNull()
    expect(panel.getByRole('button', { name: `${enT('common.revoke')} Release pipeline` })).toBeVisible()
  })

  it('an account that only reads sees everything and is offered no action', async () => {
    m.permissions = ['read:code_signing']
    const panel = await openDock()
    expect(panel.getByText('Release pipeline')).toBeVisible()
    expect(document.querySelectorAll('[data-write=""]')).toHaveLength(0)
    expect(screen.queryByText(T('newProfile'))).toBeNull()
  })
})

describe('the form', () => {
  const openForm = async () => { await open(); fireEvent.click(await screen.findByText(T('newProfile'))); await waitFor(() => expect(m.certificates).toHaveBeenCalled()) }
  const submit = () => fireEvent.submit(document.querySelector('dialog[open] form'))

  it('offers the certificates that may sign, and sends the defaults of the folded options', async () => {
    await openForm()
    const select = dialog().getByLabelText(enT('common.certificate'))
    await waitFor(() => expect(within(select).getAllByRole('option').filter((o) => !o.disabled)).toHaveLength(1))
    expect(within(select).getByRole('option', { name: /ECDSA P-256/ })).toHaveValue(REFID)
    type(enT('common.name'), ' Releases ')
    fireEvent.change(select, { target: { value: REFID } })
    submit()
    await waitFor(() => expect(m.signing.createProfile).toHaveBeenCalledWith({
      name: 'Releases', certificate_refid: REFID, program_name: null, program_url: null, file_types: ['pe', 'msi'], digest_algorithms: ['sha256'], timestamp: true, hourly_quota: 60,
    }))
    await waitFor(() => expect(where.search).toBe('?item=6'))
  })

  it('says why the list is empty and where to issue one', async () => {
    m.certificates.mockResolvedValue({ data: [webCertificate()], meta: { total: 1 } })
    await openForm()
    expect(await dialog().findByText(T('noCertificate'))).toBeVisible()
    expect(dialog().getByRole('link')).toHaveAttribute('href', '/certificates')
  })

  describe('with more certificates than the screen opens', () => {
    const first = (rows) => m.certificates.mockImplementation(({ page }) => Promise.resolve({ data: page === 1 ? rows : [], meta: { total: 6000 } }))
    const notice = (loaded) => T('partialCertificates', { shown: loaded, total: 6000 })

    it('reads the newest first and says that one may be missing', async () => {
      first([signingCertificate(), webCertificate()])
      await openForm()
      expect(await dialog().findByText(notice(2))).toBeVisible()
      expect(m.certificates.mock.calls[0][0]).toMatchObject({ sort_by: 'created_at', sort_order: 'desc' })
      expect(m.certificates).toHaveBeenCalledTimes(50)
    })

    it('never says that none can sign, in the form nor in the first steps', async () => {
      first([webCertificate()])
      m.signing.getProfiles.mockResolvedValue({ data: [] })
      await open()
      await waitFor(() => expect(document.getElementById('code-signing-step-certificate')).toHaveTextContent(enT('overview.tiles.state.unknown')))
      fireEvent.click(document.getElementById('code-signing-go-profile'))
      expect(await dialog().findByText(notice(1))).toBeVisible()
      expect(dialog().queryByText(T('noCertificate'))).toBeNull()
    })
  })

  it.each([['one that may sign', signingCertificate()], ['none that may sign', webCertificate()]])('a page that fails, with %s read: only that the list is incomplete, and a new try reads it whole', async (_, read) => {
    const pages = (second) => m.certificates.mockImplementation(({ page }) => (page === 1 ? Promise.resolve({ data: [read], meta: { total: 101 } }) : second()))
    pages(() => Promise.reject(Object.assign(new Error('down'), { status: 500 })))
    await openForm()
    const notice = await dialog().findByRole('alert')
    expect(notice).toHaveTextContent(T('incompleteCertificates'))
    expect(dialog().queryByText(T('partialCertificates', { shown: 1, total: 101 }))).toBeNull()
    expect(dialog().queryByText(T('noCertificate'))).toBeNull()
    pages(() => Promise.resolve({ data: Array.from({ length: 100 }, (_, i) => signingCertificate({ id: 100 + i, refid: `late-${i}` })), meta: { total: 101 } }))
    fireEvent.click(within(notice).getByRole('button', { name: enT('table.retry') }))
    await waitFor(() => expect(dialog().getAllByRole('option').some((o) => o.value === 'late-0')).toBe(true))
    expect(dialog().queryByRole('alert')).toBeNull()
  })

  it('sends nothing while a field is wrong, and opens the options that hold it', async () => {
    await openForm()
    fireEvent.change(document.getElementById('cs-quota'), { target: { value: '0' } })
    submit()
    expect(await dialog().findByText(T('errors.name'))).toBeVisible()
    expect(dialog().getByText(T('errors.quota', { max: 3600 }))).toBeVisible()
    expect(document.getElementById('cs-options')).not.toHaveAttribute('hidden')
    expect(m.signing.createProfile).not.toHaveBeenCalled()
  })

  it('puts the refusal of the certificate under its field', async () => {
    m.signing.createProfile.mockRejectedValue(Object.assign(new Error('raw'), { data: { details: { reason: 'https_certificate' } } }))
    await openForm()
    type(enT('common.name'), 'Releases')
    await waitFor(() => expect(dialog().getAllByRole('option').some((o) => o.value === REFID)).toBe(true))
    fireEvent.change(dialog().getByLabelText(enT('common.certificate')), { target: { value: REFID } })
    submit()
    expect(await dialog().findByText(T('reasons.https_certificate'))).toBeVisible()
    expect(m.notify.showError).not.toHaveBeenCalled()
  })

  it('an edit keeps its certificate in the list even when it can no longer sign', async () => {
    m.certificates.mockResolvedValue({ data: [], meta: { total: 0 } })
    await openDock()
    pickPanelAction(dock(), enT('common.edit'))
    await waitFor(() => expect(dialog().getByLabelText(enT('common.certificate'))).toHaveValue(REFID))
    submit()
    await waitFor(() => expect(m.signing.updateProfile).toHaveBeenCalledWith(answers.profile.id, expect.objectContaining({ certificate_refid: REFID, program_name: 'Acme Studio' })))
    expect(m.signing.updateProfile.mock.calls[0][1]).not.toHaveProperty('enabled')
  })
})

describe('a new key', () => {
  const ask = async () => { fireEvent.click((await openDock()).getByRole('button', { name: T('newKey') })); type(enT('account.apiKeyName'), 'Release pipeline') }
  const submit = () => fireEvent.submit(document.querySelector('dialog[open] form'))

  it('asks for the proof, shows the key once and the step of the CI without it', async () => {
    m.signing.createKey.mockResolvedValue({ data: answers.createdKey })
    await ask()
    type(enT('account.allowedNetworks'), '192.0.2.0/24, 2001:db8::/32')
    submit()
    await waitFor(() => expect(m.signing.createKey).toHaveBeenCalledWith(answers.profile.id, { name: 'Release pipeline', expires_days: 90, allowed_networks: ['192.0.2.0/24', '2001:db8::/32'], password: 'pw' }))
    expect(await dialog().findByDisplayValue(answers.createdKey.key)).toBeVisible()
    const step = dialog().getByTestId('code-signing-ci-step').textContent
    expect(step).toContain(`${window.location.origin}/api/v2/code-signing/sign`)
    expect(step).toContain('profile: "Releases"')
    expect(step).not.toContain(answers.createdKey.key)
    expect(step).toContain('$UCM_KEY')
  })

  it('creates nothing without the proof, nor past a year', async () => {
    m.proof.mockResolvedValue(null)
    await ask()
    submit()
    await waitFor(() => expect(m.proof).toHaveBeenCalledTimes(1))
    type(enT('account.expiresInDays'), '400')
    submit()
    expect(await dialog().findByText(T('errors.days', { max: 365 }))).toBeVisible()
    expect(m.proof).toHaveBeenCalledTimes(1)
    expect(m.signing.createKey).not.toHaveBeenCalled()
  })
})

describe('the signatures', () => {
  const at = '/code-signing?tab=signatures'
  const asked = () => m.signing.getSignatures.mock.calls.at(-1)[0]

  it('asks the server with the filters of the address', async () => {
    await open(`${at}&certificate=AB%3ACD&since=2026-12-01`)
    await waitFor(() => expect(asked()).toEqual({ certificate: 'AB:CD', since: '2026-12-01', page: 1, per_page: 25 }))
    fireEvent.click(await screen.findByRole('button', { name: enT('table.removeFilter', { label: enT('table.filterChip', { label: T('filters.certificate'), value: 'AB:CD' }) }) }))
    await waitFor(() => expect(asked()).toEqual({ since: '2026-12-01', page: 1, per_page: 25 }))
  })

  it('searches a digest, and sends nothing that is not hexadecimal', async () => {
    await open(at)
    const field = await screen.findByLabelText(T('searchDigest'))
    fireEvent.change(field, { target: { value: 'AB'.repeat(32) } })
    await waitFor(() => expect(asked().digest).toBe('AB'.repeat(32)))
    const calls = m.signing.getSignatures.mock.calls.length
    fireEvent.change(field, { target: { value: 'setup.exe' } })
    expect(await screen.findByText(T('noDigest'))).toBeVisible()
    expect(m.signing.getSignatures.mock.calls).toHaveLength(calls)
  })

  it('marks the declared name as not verified and explains an unfinished line', async () => {
    m.signing.getSignatures.mockResolvedValue({ data: [unfinished()], meta: { total: 1 } })
    await open(at)
    expect(await screen.findByRole('columnheader', { name: new RegExp(T('declaredFile').replace(/[()]/g, '\\$&')) })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'setup.exe' }))
    await waitFor(() => expect(dock()).toBeTruthy())
    const panel = within(dock())
    expect(panel.getByText(T('notVerified'))).toBeVisible()
    expect(panel.getByText(T('pendingText'))).toBeVisible()
    expect(panel.getByText(REFERENCE)).toBeVisible()
    // Nobody knows whether it was timestamped
    expect(panel.getByText(T('timestamp')).closest('div')).toHaveTextContent(`${T('timestamp')}—`)
    expect(panel.queryByText(T('noTimestamp'))).toBeNull()
    expect(panel.getByRole('link', { name: 'Releases' })).toHaveAttribute('href', `/code-signing?item=${answers.profile.id}`)
  })

  it('a signature made without a timestamp says so', async () => {
    m.signing.getSignatures.mockResolvedValue({ data: [signature({ timestamp_serial: null, timestamp_time: null })], meta: { total: 1 } })
    await open(at)
    fireEvent.click(await screen.findByRole('button', { name: 'setup.exe' }))
    await waitFor(() => expect(dock()).toBeTruthy())
    expect(within(dock()).getByText(T('noTimestamp'))).toBeVisible()
  })

  it('a deleted profile keeps its name, without a link', async () => {
    m.signing.getProfiles.mockResolvedValue({ data: [] })
    await open(`${at}&item=${answers.signature.id}`)
    await waitFor(() => expect(dock()).toBeTruthy())
    expect(within(dock()).getAllByText('Releases')[0]).toBeVisible()
    expect(within(dock()).queryByRole('link', { name: 'Releases' })).toBeNull()
  })

  it('exports as filtered', async () => {
    await open(`${at}&profile=Releases`)
    fireEvent.click(await screen.findByRole('button', { name: enT('table.exportData') }))
    fireEvent.click(dialog().getByRole('button', { name: enT('table.exportCSV') }))
    await waitFor(() => expect(m.csv).toHaveBeenCalled())
    expect(asked()).toEqual({ profile: 'Releases', page: 1, per_page: 100 })
    expect(m.csv.mock.calls[0][0]).toHaveLength(1)
  })
})
