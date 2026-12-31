/**
 * The deployment assistant: four steps saved by the routes the other views use, its entries, the
 * test verdicts, the deployment created or changed, the first delivery read until it lands, and the
 * renewal state read fresh with the one global switch it may offer.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const m = vi.hoisted(() => ({
  deploy: {
    getTargets: vi.fn(), getTarget: vi.fn(), createTarget: vi.fn(), updateTarget: vi.fn(), testTarget: vi.fn(),
    getBindings: vi.fn(), createBinding: vi.fn(), updateBinding: vi.fn(), deployNow: vi.fn(), getDeliveries: vi.fn(),
    deleteBinding: vi.fn(), reattachBinding: vi.fn(),
  },
  settings: { getAutoRenewalSettings: vi.fn(), updateAutoRenewalSettings: vi.fn() },
  certs: { getById: vi.fn(), getAll: vi.fn() },
  perms: ['*'],
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k, o) => (o && typeof o === 'object' ? [k, ...Object.values(o)].join('|') : k), i18n: { language: 'en' } }),
}))
vi.mock('../../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: false }) }))
vi.mock('../../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))
vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showConfirm: vi.fn() }),
  useMobile: () => ({ isMobile: false }),
}))
vi.mock('../../../hooks', () => ({
  usePermission: () => ({ hasPermission: (p) => m.perms.includes('*') || m.perms.includes(p) }),
}))
vi.mock('../../../services', () => ({
  deployService: m.deploy, settingsService: m.settings, certificatesService: m.certs,
  policiesService: { getEffective: () => Promise.resolve({ data: {} }) }, casService: {},
}))

import DeployWizard from '../DeployWizard'
import { CertDeploySection } from '../CertDeploySection'
import DeploySection from '../../../pages/settings/DeploySection'
import { CONNECTION_TEST_FAILED } from '../../../services/connectionTest'

const KEY = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGq0mVb3x1Y+u/9z= ucm-deploy'
const SSH = { id: 1, kind: 'ssh', name: 'web', enabled: true, username: 'deploy', host: 'web.example.net', port: 22, public_key: KEY }
const API = { id: 2, kind: 'http', name: 'fw', enabled: true, http_method: 'POST', url: 'https://fw.example.net/api' }
const DAY = 86400000
const CERT = {
  id: 42, cn: 'app.example.net', pem: '-----BEGIN CERTIFICATE-----', has_private_key: true, source: 'manual', windows_profile_id: null,
  status: 'valid', revoked: false, archived: false, no_expiry: false,
  valid_from: new Date(Date.now() - 100 * DAY).toISOString(), valid_to: new Date(Date.now() + 265 * DAY).toISOString(),
}
const BINDING = { id: 5, target_id: 1, certificate_id: 42, target_name: 'web', target_kind: 'ssh', cert_path: '/etc/ssl/app.pem', key_path: '', fullchain_path: '', include_root: false, chain_variant: 'auto', reload_command: '', enabled: true }
const AR_OFF = { enabled: false, days_before_expiry: 30, renewal_sources: ['manual', 'scep', 'acme', 'est'], min_lifetime_seconds: 129600 }

const verdict = (reason, message) => Object.assign(new Error(message), {
  status: 400, data: { type: CONNECTION_TEST_FAILED, details: { reason }, message },
})
const refusal = (status, message) => Object.assign(new Error(message), { status, data: { message } })

// bindings[certificateId:targetId] answers GET /deploy/bindings for a pair; mine: the certificate's own list
let pairs
let mine
const stepTitle = () => document.getElementById('deploy-wizard-step-title')?.textContent
const next = () => fireEvent.click(document.getElementById('deploy-wizard-next'))
const problem = () => screen.queryByTestId('deploy-wizard-problem')
const nextLabel = () => document.getElementById('deploy-wizard-next').textContent
const finishLabel = () => document.getElementById('deploy-wizard-finish').textContent

function open(props = {}) {
  const calls = { onClose: vi.fn(), onFinish: vi.fn(), onResume: vi.fn() }
  const view = render(
    <MemoryRouter>
      <DeployWizard certificate={CERT} resume={{}} {...calls} {...props} />
    </MemoryRouter>,
  )
  return { ...calls, ...view }
}

beforeEach(() => {
  vi.clearAllMocks()
  m.perms = ['*']
  pairs = {}
  mine = []
  m.deploy.getTargets.mockResolvedValue({ data: [SSH] })
  m.deploy.getBindings.mockImplementation(async ({ certificate_id: c, target_id: tg }) => ({
    data: tg ? (pairs[`${c}:${tg}`] || []) : mine,
  }))
  m.deploy.testTarget.mockResolvedValue({ data: { success: true, host_key_fingerprint: 'SHA256:abc', host_key_pinned_now: true } })
  m.deploy.getDeliveries.mockResolvedValue({ data: [] })
  m.settings.getAutoRenewalSettings.mockResolvedValue({ data: AR_OFF })
  m.settings.updateAutoRenewalSettings.mockResolvedValue({ data: { ...AR_OFF, enabled: true } })
  m.certs.getById.mockResolvedValue({ data: CERT })
  m.certs.getAll.mockResolvedValue({ data: [CERT, { ...CERT, id: 43, cn: 'other.example.net' }], meta: { total: 2 } })
})
afterEach(() => { vi.useRealTimers() })

// From the opening to the files step: the existing target, a passed test
async function toFiles(props) {
  const view = open(props)
  await screen.findByLabelText('deploy.target')
  next()
  await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepAccess'))
  next()
  await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepFiles'))
  return view
}

describe('3 entry rights', () => {
  const section = (certificate) => render(<MemoryRouter><CertDeploySection certificate={certificate} /></MemoryRouter>)

  it('3 entry rights: the inspector section offers the assistant with write:deploy, for an issued live certificate', async () => {
    const wizardButton = () => document.querySelector('[data-action="deploy-wizard"]')
    m.deploy.getBindings.mockResolvedValue({ data: [BINDING] })
    const { unmount } = section(CERT)
    await screen.findByText('web')
    expect(wizardButton()).toHaveTextContent('deploy.wizard.open')
    expect(wizardButton()).not.toBeDisabled()
    expect(wizardButton()).not.toHaveAttribute('data-write')
    unmount()
    for (const other of [{ revoked: true, status: 'revoked' }, { archived: true }, { status: 'expired', valid_to: new Date(Date.now() - DAY).toISOString() }, { pem: null }]) {
      const view = section({ ...CERT, ...other })
      await screen.findByText('web')
      expect(wizardButton(), JSON.stringify(other)).toBeNull()
      view.unmount()
    }
    m.perms = ['read:deploy']
    section(CERT)
    await screen.findByText('web')
    expect(wizardButton()).toBeNull()
  })

  it('3 entry rights: the section button is held while its deployments could not be read', async () => {
    m.deploy.getBindings.mockRejectedValue(new Error('down'))
    section(CERT)
    await waitFor(() => expect(document.querySelector('[data-action="deploy-wizard"]')).toBeDisabled())
  })

  it('3 entry rights: the Deployment page offers it beside Ajouter une cible, held until the list is read', async () => {
    let answer
    m.deploy.getTargets.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    const { unmount } = render(<MemoryRouter><DeploySection /></MemoryRouter>)
    expect(screen.getByRole('button', { name: 'deploy.wizard.openSettings' })).toBeDisabled()
    await act(async () => { answer({ data: [SSH] }) })
    const button = await screen.findByRole('button', { name: 'deploy.wizard.openSettings' })
    expect(button).not.toBeDisabled()
    expect(button.getAttribute('data-write')).not.toBe('')
    expect(button.parentElement).toContainElement(screen.getByRole('button', { name: 'deploy.addTarget' }))
    unmount()

    m.deploy.getTargets.mockRejectedValue(new Error('down'))
    const failed = render(<MemoryRouter><DeploySection /></MemoryRouter>)
    // Unread, the targets are not said to be none: the error, and nothing to start from
    expect(await screen.findByText('deploy.loadFailed')).toBeTruthy()
    expect(document.getElementById('empty-deploy')).toBeNull()
    expect(screen.queryByRole('button', { name: 'deploy.wizard.openSettings' })).toBeNull()
    failed.unmount()

    m.perms = ['read:deploy']
    m.deploy.getTargets.mockResolvedValue({ data: [] })
    render(<MemoryRouter><DeploySection /></MemoryRouter>)
    await screen.findByText('deploy.noTargets')
    expect(screen.queryByRole('button', { name: 'deploy.wizard.openSettings' })).toBeNull()
  })

  it('3 entry rights: the wizard opened from the settings asks the certificate, without a subtitle', async () => {
    render(<MemoryRouter><DeploySection /></MemoryRouter>)
    fireEvent.click(await screen.findByRole('button', { name: 'deploy.wizard.openSettings' }))
    const dialog = await screen.findByTestId('deploy-wizard')
    expect(dialog.querySelector('.modal-head h2')).toHaveTextContent('deploy.wizard.title')
    expect(dialog.querySelector('.modal-head p')).toBeNull()
  })
})

describe('4 target create then patch', () => {
  beforeEach(() => { m.deploy.getTargets.mockResolvedValue({ data: [] }) })

  const fill = (name) => {
    fireEvent.change(document.getElementById('deploy-wizard-name'), { target: { value: name } })
    fireEvent.change(document.getElementById('deploy-wizard-user'), { target: { value: 'deploy' } })
    fireEvent.change(document.getElementById('deploy-wizard-host'), { target: { value: 'web.example.net' } })
  }

  it('4 target create then patch: one POST, then PATCH of the same target, its kind fixed', async () => {
    m.deploy.createTarget.mockResolvedValue({ data: { ...SSH, id: 7, name: 'web' } })
    m.deploy.updateTarget.mockResolvedValue({ data: { ...SSH, id: 7, name: 'web-2' } })
    const { onResume } = open()
    await waitFor(() => expect(document.getElementById('deploy-wizard-name')).not.toBeNull())
    // Without any target the choice is « Créer » alone
    expect(screen.queryByText('deploy.wizard.modeExisting')).toBeNull()
    expect(screen.getByText('deploy.kind_http')).toBeInTheDocument()
    fill('web')
    next()
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepAccess'))
    expect(m.deploy.createTarget).toHaveBeenCalledTimes(1)
    expect(m.deploy.createTarget.mock.calls[0][0]).toEqual({ name: 'web', host: 'web.example.net', port: 22, username: 'deploy', enabled: true })
    expect(onResume).toHaveBeenCalledWith({ targetId: 7 })

    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.previous' }))
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepTarget'))
    expect(screen.queryByText('deploy.kind_http')).toBeNull()
    fireEvent.change(document.getElementById('deploy-wizard-name'), { target: { value: 'web-2' } })
    next()
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepAccess'))
    expect(m.deploy.createTarget).toHaveBeenCalledTimes(1)
    expect(m.deploy.updateTarget).toHaveBeenCalledWith(7, { name: 'web-2', host: 'web.example.net', port: 22, username: 'deploy', enabled: true })
    expect(m.deploy.updateTarget.mock.calls[0][1]).not.toHaveProperty('kind')
  })

  it('4 target create then patch: the 409 on the name stays in the step', async () => {
    m.deploy.createTarget.mockRejectedValue(refusal(409, 'A deploy target with this name already exists'))
    open()
    await waitFor(() => expect(document.getElementById('deploy-wizard-name')).not.toBeNull())
    fill('web')
    next()
    const alert = await within(await screen.findByTestId('deploy-wizard-problem')).findByRole('alert')
    expect(alert).toHaveTextContent('A deploy target with this name already exists')
    expect(stepTitle()).toBe('deploy.wizard.stepTarget')
  })
})

describe('5 public key command', () => {
  it('5 public key command: the key and the command to the byte for an SSH target, none for HTTP', async () => {
    open()
    await screen.findByLabelText('deploy.target')
    next()
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepAccess'))
    expect(screen.getByTestId('deploy-wizard-public-key').textContent).toBe(KEY)
    expect(screen.getByTestId('deploy-wizard-authorize-command').textContent).toBe(
      `mkdir -p ~/.ssh && chmod 700 ~/.ssh && printf '%s\\n' '${KEY}' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys`)
    expect(document.querySelector('.wizard-intro')).toHaveTextContent('deploy.wizard.intro1|deploy|web.example.net')
    expect(screen.getByTestId('deploy-wizard-test-scope')).toHaveTextContent('deploy.wizard.testScopeSsh')
  })

  it('5 public key command: an HTTP target shows no key', async () => {
    m.deploy.getTargets.mockResolvedValue({ data: [API] })
    open()
    await screen.findByLabelText('deploy.target')
    next()
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepAccess'))
    expect(screen.queryByTestId('deploy-wizard-public-key')).toBeNull()
    expect(screen.queryByTestId('deploy-wizard-authorize-command')).toBeNull()
    expect(screen.getByTestId('deploy-wizard-test-scope')).toHaveTextContent('deploy.wizard.testScopeHttp')
  })

  it('5 public key command: a key out of shape is shown alone', async () => {
    m.deploy.getTargets.mockResolvedValue({ data: [{ ...SSH, public_key: `${KEY}'; id '` }] })
    open()
    await screen.findByLabelText('deploy.target')
    next()
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepAccess'))
    expect(screen.getByTestId('deploy-wizard-public-key')).toBeInTheDocument()
    expect(screen.queryByTestId('deploy-wizard-authorize-command')).toBeNull()
  })
})

describe('6 test verdicts', () => {
  const toAccess = async () => {
    open()
    await screen.findByLabelText('deploy.target')
    next()
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepAccess'))
  }

  it('6 test verdicts: a passed test carries the host key fingerprint to the files step', async () => {
    await toAccess()
    next()
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepFiles'))
    const note = screen.getByText(/deploy.wizard.testOkSsh/).closest('.notice')
    expect(note).toHaveTextContent('deploy.wizard.testOkSsh|SHA256:abc deploy.wizard.compareFingerprint')
    expect(m.deploy.testTarget).toHaveBeenCalledWith(1)
  })

  it('6 test verdicts: auth says the key is likely not authorized, Corriger stays, Continuer passes', async () => {
    m.deploy.testTarget.mockRejectedValue(verdict('auth', 'Authentication failed'))
    await toAccess()
    next()
    const box = await screen.findByTestId('deploy-wizard-problem')
    expect(within(box).getByRole('alert')).toHaveTextContent('atelier.wizard.testFailed|Authentication failed')
    expect(within(box).getByRole('alert')).toHaveTextContent('deploy.wizard.authHint|deploy')
    fireEvent.click(within(box).getByRole('button', { name: 'atelier.wizard.fix' }))
    expect(problem()).toBeNull()
    expect(stepTitle()).toBe('deploy.wizard.stepAccess')
    next()
    fireEvent.click(await screen.findByRole('button', { name: 'atelier.wizard.continueAnyway' }))
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepFiles'))
    expect(m.deploy.testTarget).toHaveBeenCalledTimes(2)
  })

  it.each([
    ['host_key_mismatch', verdict('host_key_mismatch', 'Host key changed'), 'deploy.wizard.hostKeyReset|web'],
    ['secret_unreadable', verdict('secret_unreadable', 'Secret unreadable on this node'), 'Secret unreadable on this node'],
    ['FIPS refusal', refusal(400, 'Ed25519 is not allowed in FIPS mode'), 'Ed25519 is not allowed in FIPS mode'],
    ['missing target', refusal(404, 'Deploy target not found'), 'Deploy target not found'],
  ])('6 test verdicts: %s blocks without Continuer quand même', async (_, error, text) => {
    m.deploy.testTarget.mockRejectedValue(error)
    await toAccess()
    next()
    const box = await screen.findByTestId('deploy-wizard-problem')
    expect(within(box).getByRole('alert')).toHaveTextContent(text)
    expect(screen.queryByRole('button', { name: 'atelier.wizard.continueAnyway' })).toBeNull()
    expect(stepTitle()).toBe('deploy.wizard.stepAccess')
  })
})

describe('7 binding post or patch', () => {
  it('7 binding post or patch: no deployment yet, POST with the certificate and the target', async () => {
    m.deploy.createBinding.mockResolvedValue({ data: { ...BINDING, id: 9 }, message: 'Deploy binding created: initial deployment queued' })
    const { onResume } = await toFiles()
    const certPath = await waitFor(() => { const el = document.getElementById('deploy-wizard-cert-path'); expect(el).not.toBeNull(); return el })
    expect(screen.getByText('deploy.wizard.foldersHint')).toBeInTheDocument()
    fireEvent.change(certPath, { target: { value: '/etc/ssl/app.pem' } })
    next()
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepSend'))
    expect(m.deploy.createBinding).toHaveBeenCalledWith({ cert_path: '/etc/ssl/app.pem', include_root: false, reload_command: '', certificate_id: 42, target_id: 1 })
    expect(onResume).toHaveBeenCalledWith({ bindingId: 9 })
  })

  it('7 binding post or patch: an existing deployment fills the fields and sends only what changed', async () => {
    pairs['42:1'] = [BINDING]
    m.deploy.updateBinding.mockResolvedValue({ data: { ...BINDING, reload_command: 'systemctl reload nginx' } })
    await toFiles()
    await screen.findByText('deploy.wizard.bindingExists')
    expect(document.getElementById('deploy-wizard-cert-path')).toHaveValue('/etc/ssl/app.pem')
    expect(nextLabel()).toBe('atelier.wizard.next')
    fireEvent.change(document.getElementById('deploy-wizard-reload'), { target: { value: 'systemctl reload nginx' } })
    expect(nextLabel()).toBe('atelier.wizard.act.saveDeliver')
    next()
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepSend'))
    expect(m.deploy.updateBinding).toHaveBeenCalledWith(5, { reload_command: 'systemctl reload nginx' })
    expect(m.deploy.createBinding).not.toHaveBeenCalled()
  })

  it('7 binding post or patch: a PATCH with nothing queued says so, not the delivery before it', async () => {
    pairs['42:1'] = [{ ...BINDING, enabled: false }]
    m.deploy.updateBinding.mockResolvedValue({ data: { ...BINDING, enabled: false, reload_command: 'systemctl reload nginx' }, message: 'Deploy binding updated, no deployment queued' })
    m.deploy.getDeliveries.mockResolvedValue({ data: [{ id: 11, status: 'delivered', delivered_at: '2026-12-01T10:00:00Z', detail: {} }] })
    await toFiles()
    await screen.findByText('deploy.wizard.bindingExists')
    expect(screen.getByText('deploy.wizard.bindingDisabled')).toBeInTheDocument()
    fireEvent.change(document.getElementById('deploy-wizard-reload'), { target: { value: 'systemctl reload nginx' } })
    next()
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepSend'))
    const block = await screen.findByTestId('deploy-wizard-delivery')
    expect(block).toHaveTextContent('deploy.wizard.noneQueued')
    expect(block).not.toHaveTextContent('deploy.wizard.delivered|')
  })

  it('7 binding post or patch: an enabled deployment carries no disabled note', async () => {
    pairs['42:1'] = [BINDING]
    await toFiles()
    await screen.findByText('deploy.wizard.bindingExists')
    expect(screen.queryByText('deploy.wizard.bindingDisabled')).toBeNull()
  })

  it('7 binding post or patch: nothing changed, nothing sent (the PATCH would deliver at once)', async () => {
    pairs['42:1'] = [BINDING]
    await toFiles()
    await screen.findByText('deploy.wizard.bindingExists')
    next()
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepSend'))
    expect(m.deploy.updateBinding).not.toHaveBeenCalled()
    expect(m.deploy.createBinding).not.toHaveBeenCalled()
  })

  it('7 binding post or patch: a 409 reads the deployment back and turns to changing it, what was typed kept', async () => {
    m.deploy.createBinding.mockImplementation(async () => {
      pairs['42:1'] = [BINDING]
      throw refusal(409, 'This certificate is already bound to this target')
    })
    m.deploy.updateBinding.mockResolvedValue({ data: BINDING })
    await toFiles()
    const certPath = await waitFor(() => { const el = document.getElementById('deploy-wizard-cert-path'); expect(el).not.toBeNull(); return el })
    fireEvent.change(certPath, { target: { value: '/srv/tls/app.pem' } })
    next()
    await screen.findByText('deploy.wizard.bindingRaced')
    expect(stepTitle()).toBe('deploy.wizard.stepFiles')
    expect(document.getElementById('deploy-wizard-cert-path')).toHaveValue('/srv/tls/app.pem')
    next()
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepSend'))
    expect(m.deploy.createBinding).toHaveBeenCalledTimes(1)
    expect(m.deploy.updateBinding).toHaveBeenCalledWith(5, { cert_path: '/srv/tls/app.pem' })
  })

  it('7 binding post or patch: the refusal of a key path without a key stays in the step', async () => {
    m.deploy.createBinding.mockRejectedValue(refusal(400, 'This certificate has no private key in UCM: remove the key path'))
    await toFiles()
    const certPath = await waitFor(() => { const el = document.getElementById('deploy-wizard-cert-path'); expect(el).not.toBeNull(); return el })
    fireEvent.change(certPath, { target: { value: '/etc/ssl/app.pem' } })
    next()
    const box = await screen.findByTestId('deploy-wizard-problem')
    expect(within(box).getByRole('alert')).toHaveTextContent('This certificate has no private key in UCM: remove the key path')
    expect(stepTitle()).toBe('deploy.wizard.stepFiles')
  })

  it('7 binding post or patch: the key path is off when UCM holds no key', async () => {
    await toFiles({ certificate: { ...CERT, has_private_key: false } })
    await waitFor(() => expect(document.getElementById('deploy-wizard-key-path')).toBeDisabled())
    expect(screen.getByText('deploy.noKeyInUcm')).toBeInTheDocument()
  })
})

describe('8 settings entry picks certificate', () => {
  it('8 settings entry picks certificate: required, picked among valid and expiring, a change forgets the deployment', async () => {
    pairs['42:1'] = [BINDING]
    const { onResume } = await toFiles({ certificate: null })
    expect(screen.getByTestId('deploy-wizard-certificate')).toHaveTextContent('deploy.wizard.noCertificate')
    next()
    const box = await screen.findByTestId('deploy-wizard-problem')
    expect(within(box).getByRole('alert')).toHaveTextContent('deploy.wizard.certificateRequired')
    expect(m.deploy.createBinding).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'deploy.wizard.chooseCertificate' }))
    const picker = await screen.findByTestId('certificate-picker')
    await waitFor(() => expect(m.certs.getAll).toHaveBeenCalled())
    expect(m.certs.getAll.mock.calls[0][0].status).toEqual(['valid', 'expiring'])
    fireEvent.click(await within(picker).findByText('app.example.net'))
    await screen.findByText('deploy.wizard.bindingExists')
    expect(onResume).toHaveBeenCalledWith({ certificateId: 42, bindingId: null })

    fireEvent.click(screen.getByRole('button', { name: 'deploy.wizard.chooseCertificate' }))
    fireEvent.click(await within(await screen.findByTestId('certificate-picker')).findByText('other.example.net'))
    await waitFor(() => expect(screen.queryByText('deploy.wizard.bindingExists')).toBeNull())
    await waitFor(() => expect(document.getElementById('deploy-wizard-cert-path')).toHaveValue(''))
    expect(onResume).toHaveBeenCalledWith({ certificateId: 43, bindingId: null })
    expect(m.deploy.getBindings).toHaveBeenCalledWith({ certificate_id: 43, target_id: 1 })
  })
})

describe('9 first delivery', () => {
  const RESUMED = { step: 3, targetId: 1, bindingId: 5 }
  const flush = () => act(async () => { await vi.advanceTimersByTimeAsync(0) })
  const later = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
  const PENDING = { id: 11, status: 'pending', last_error: null }
  const DELIVERED = { id: 11, status: 'delivered', delivered_at: '2026-12-20T10:00:00Z', detail: { pushed: ['/etc/ssl/app.pem'], reload_exit: 0 } }

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] })
    mine = [BINDING]
  })

  it.each([['direct', 'warn'], ['upper', null]])('9 delivered with an incomplete chain (%s): said beside the success', async (position, tone) => {
    m.deploy.getDeliveries.mockResolvedValue({ data: [{ ...DELIVERED, detail: { ...DELIVERED.detail, chain_incomplete: { position, missing_issuer: 'CN=Example Root' } } }] })
    open({ resume: RESUMED })
    await flush()
    await flush()
    const said = screen.getByTitle('CN=Example Root')
    expect(said).toHaveTextContent(`export.chainGap.${position}`)
    expect(said.closest('.notice').classList.contains('warn')).toBe(tone === 'warn')
    expect(screen.getByTestId('deploy-wizard-delivery')).toHaveTextContent('deploy.wizard.delivered|')
  })

  it('9 first delivery: read every 3 s while pending, stopped once delivered', async () => {
    m.deploy.getDeliveries.mockResolvedValueOnce({ data: [PENDING] }).mockResolvedValue({ data: [DELIVERED] })
    open({ resume: RESUMED })
    await flush()
    await flush()
    expect(stepTitle()).toBe('deploy.wizard.stepSend')
    expect(screen.getByText('deploy.wizard.waiting')).toBeInTheDocument()
    expect(finishLabel()).toBe('atelier.wizard.act.closeWaiting')
    expect(m.deploy.getDeliveries).toHaveBeenCalledWith({ binding_id: 5, binding_type: 'certificate', limit: 5 })
    expect(m.deploy.getDeliveries).toHaveBeenCalledTimes(1)
    await later(3000)
    expect(m.deploy.getDeliveries).toHaveBeenCalledTimes(2)
    expect(screen.getByTestId('deploy-wizard-delivery')).toHaveTextContent('deploy.wizard.delivered|')
    expect(screen.getByTestId('deploy-wizard-delivery')).toHaveTextContent('/etc/ssl/app.pem')
    expect(screen.getByTestId('deploy-wizard-delivery')).toHaveTextContent('deploy.wizard.reloadExit|0')
    expect(finishLabel()).toBe('atelier.wizard.finish')
    await later(30000)
    expect(m.deploy.getDeliveries).toHaveBeenCalledTimes(2)
  })

  it('9 first delivery: no read after the dialog is gone', async () => {
    m.deploy.getDeliveries.mockResolvedValue({ data: [PENDING] })
    const { unmount } = open({ resume: RESUMED })
    await flush()
    await flush()
    expect(m.deploy.getDeliveries).toHaveBeenCalledTimes(1)
    unmount()
    await later(30000)
    expect(m.deploy.getDeliveries).toHaveBeenCalledTimes(1)
  })

  it('9 first delivery: past two minutes, says the scheduler seems stopped and offers Déployer maintenant', async () => {
    m.deploy.getDeliveries.mockResolvedValue({ data: [PENDING] })
    open({ resume: RESUMED })
    await flush()
    await flush()
    expect(screen.queryByRole('button', { name: 'deploy.deployNow' })).toBeNull()
    await later(121000)
    expect(screen.getByText('deploy.wizard.stalled')).toBeInTheDocument()
    expect(m.deploy.getDeliveries.mock.calls.length).toBeLessThanOrEqual(42)
    const calls = m.deploy.getDeliveries.mock.calls.length
    await later(30000)
    expect(m.deploy.getDeliveries).toHaveBeenCalledTimes(calls)
    expect(screen.getByRole('button', { name: 'deploy.deployNow' })).toHaveAttribute('data-write', '')
  })

  it('9 first delivery: a failed attempt says why and when the next one runs; Déployer maintenant posts, 502 shows the error', async () => {
    const at = new Date(Date.now() + 60000).toISOString()
    m.deploy.getDeliveries.mockResolvedValue({ data: [{ id: 11, status: 'pending', last_error: 'Permission denied', next_attempt_at: at, detail: { reload_stderr: 'nginx: bad' } }] })
    m.deploy.deployNow.mockRejectedValueOnce(refusal(502, 'Permission denied again'))
      .mockResolvedValueOnce({ data: { ...DELIVERED, id: 12 } })
    open({ resume: RESUMED })
    await flush()
    await flush()
    const block = screen.getByTestId('deploy-wizard-delivery')
    expect(block).toHaveTextContent('deploy.wizard.deliveryFailed|Permission denied')
    expect(block).toHaveTextContent('deploy.nextRetry|')
    expect(block).toHaveTextContent('nginx: bad')
    expect(finishLabel()).toBe('atelier.wizard.act.closeFailed')
    expect(m.deploy.getDeliveries).toHaveBeenCalledTimes(1)

    fireEvent.click(screen.getByRole('button', { name: 'deploy.deployNow' }))
    await flush()
    await flush()
    expect(m.deploy.deployNow).toHaveBeenCalledWith(5)
    expect(within(screen.getByTestId('deploy-wizard-problem')).getByRole('alert')).toHaveTextContent('deploy.wizard.deliveryFailed|Permission denied again')

    m.deploy.getDeliveries.mockResolvedValue({ data: [{ ...DELIVERED, id: 12 }] })
    fireEvent.click(screen.getByRole('button', { name: 'deploy.deployNow' }))
    await flush()
    await flush()
    expect(m.deploy.deployNow).toHaveBeenCalledTimes(2)
    expect(screen.getByTestId('deploy-wizard-delivery')).toHaveTextContent('deploy.wizard.delivered|')
  })

  it('9 first delivery: past a failed test, the fingerprint the first delivery pinned is read from the target', async () => {
    vi.useRealTimers()
    m.deploy.testTarget.mockRejectedValue(verdict('unreachable', 'Connection refused'))
    m.deploy.createBinding.mockResolvedValue({ data: { ...BINDING, id: 9 }, message: 'Deploy binding created: initial deployment queued' })
    m.deploy.getDeliveries.mockResolvedValue({ data: [DELIVERED] })
    m.deploy.getTarget.mockResolvedValue({ data: { ...SSH, host_key_fingerprint: 'SHA256:pinned' } })
    open()
    await screen.findByLabelText('deploy.target')
    next()
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepAccess'))
    next()
    fireEvent.click(await screen.findByRole('button', { name: 'atelier.wizard.continueAnyway' }))
    const certPath = await waitFor(() => { const el = document.getElementById('deploy-wizard-cert-path'); expect(el).not.toBeNull(); return el })
    fireEvent.change(certPath, { target: { value: '/etc/ssl/app.pem' } })
    next()
    await screen.findByText('deploy.wizard.pinnedAtDelivery|SHA256:pinned')
    expect(m.deploy.getTarget).toHaveBeenCalledWith(1)
  })

  it('9 first delivery: back to another target past a failed test, its own pinned fingerprint is read', async () => {
    vi.useRealTimers()
    const OTHER = { ...SSH, id: 3, name: 'db', host: 'db.example.net' }
    m.deploy.getTargets.mockResolvedValue({ data: [SSH, OTHER] })
    m.deploy.testTarget.mockRejectedValue(verdict('unreachable', 'Connection refused'))
    m.deploy.createBinding.mockImplementation(async (body) => ({ data: { ...BINDING, id: 9 + body.target_id, target_id: body.target_id }, message: 'Deploy binding created: initial deployment queued' }))
    m.deploy.getDeliveries.mockResolvedValue({ data: [DELIVERED] })
    m.deploy.getTarget.mockImplementation(async (id) => ({ data: { ...(id === 3 ? OTHER : SSH), host_key_fingerprint: `SHA256:pinned-${id}` } }))
    const deliverTo = async () => {
      next()
      await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepAccess'))
      next()
      fireEvent.click(await screen.findByRole('button', { name: 'atelier.wizard.continueAnyway' }))
      const certPath = await waitFor(() => { const el = document.getElementById('deploy-wizard-cert-path'); expect(el).not.toBeNull(); return el })
      fireEvent.change(certPath, { target: { value: '/etc/ssl/app.pem' } })
      next()
    }
    open()
    await screen.findByLabelText('deploy.target')
    await deliverTo()
    await screen.findByText('deploy.wizard.pinnedAtDelivery|SHA256:pinned-1')
    for (const title of ['deploy.wizard.stepFiles', 'deploy.wizard.stepAccess', 'deploy.wizard.stepTarget']) {
      fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.previous' }))
      await waitFor(() => expect(stepTitle()).toBe(title))
    }
    fireEvent.change(screen.getByLabelText('deploy.target'), { target: { value: '3' } })
    await deliverTo()
    await screen.findByText('deploy.wizard.pinnedAtDelivery|SHA256:pinned-3')
    expect(m.deploy.getTarget).toHaveBeenCalledWith(3)
  })

  it('9 first delivery: the same target chosen again after a mode switch has its pinned fingerprint read again', async () => {
    vi.useRealTimers()
    m.deploy.testTarget.mockRejectedValue(verdict('unreachable', 'Connection refused'))
    m.deploy.createBinding.mockImplementation(async (body) => ({ data: { ...BINDING, id: 9 + body.target_id, target_id: body.target_id }, message: 'Deploy binding created: initial deployment queued' }))
    m.deploy.getDeliveries.mockResolvedValue({ data: [DELIVERED] })
    m.deploy.getTarget.mockResolvedValue({ data: { ...SSH, host_key_fingerprint: 'SHA256:pinned-1' } })
    const deliverTo = async () => {
      next()
      await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepAccess'))
      next()
      fireEvent.click(await screen.findByRole('button', { name: 'atelier.wizard.continueAnyway' }))
      const certPath = await waitFor(() => { const el = document.getElementById('deploy-wizard-cert-path'); expect(el).not.toBeNull(); return el })
      fireEvent.change(certPath, { target: { value: '/etc/ssl/app.pem' } })
      next()
    }
    open()
    await screen.findByLabelText('deploy.target')
    await deliverTo()
    await screen.findByText('deploy.wizard.pinnedAtDelivery|SHA256:pinned-1')
    for (const title of ['deploy.wizard.stepFiles', 'deploy.wizard.stepAccess', 'deploy.wizard.stepTarget']) {
      fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.previous' }))
      await waitFor(() => expect(stepTitle()).toBe(title))
    }
    fireEvent.click(screen.getByRole('radio', { name: 'deploy.wizard.modeNew' }))
    fireEvent.click(screen.getByRole('radio', { name: 'deploy.wizard.modeExisting' }))
    await deliverTo()
    await screen.findByText('deploy.wizard.pinnedAtDelivery|SHA256:pinned-1')
    expect(m.deploy.getTarget).toHaveBeenCalledTimes(2)
  })

  it('9 first delivery: a deployment with nothing queued says so', async () => {
    vi.useRealTimers()
    m.deploy.createBinding.mockResolvedValue({ data: { ...BINDING, id: 9 }, message: 'Deploy binding created, no deployment queued (binding or target disabled)' })
    await toFiles()
    const certPath = await waitFor(() => { const el = document.getElementById('deploy-wizard-cert-path'); expect(el).not.toBeNull(); return el })
    fireEvent.change(certPath, { target: { value: '/etc/ssl/app.pem' } })
    expect(nextLabel()).toBe('atelier.wizard.act.queue')
    next()
    expect(await screen.findByText('deploy.wizard.noneQueued')).toBeInTheDocument()
    expect(finishLabel()).toBe('atelier.wizard.finish')
  })
})

describe('12 auto-renewal checkbox', () => {
  const RESUMED = { step: 3, targetId: 1, bindingId: 5 }
  beforeEach(() => { mine = [BINDING] })
  const box = () => document.getElementById('deploy-wizard-enable-renewal')
  const finish = () => fireEvent.click(document.getElementById('deploy-wizard-finish'))

  it('12 auto-renewal checkbox: offered unchecked where the global switch would renew it, sends {enabled: true} alone', async () => {
    const view = open({ resume: RESUMED })
    await waitFor(() => expect(box()).not.toBeNull())
    expect(box()).not.toBeChecked()
    expect(screen.getByText('deploy.wizard.enableRenewalHint')).toBeInTheDocument()
    expect(screen.getByTestId('deploy-wizard-renewal')).toHaveAttribute('data-reason', 'disabled')
    expect(document.getElementById('deploy-wizard-finish')).toHaveAttribute('data-write', 'false')
    fireEvent.click(box())
    expect(document.getElementById('deploy-wizard-finish')).toHaveAttribute('data-write', '')
    finish()
    await waitFor(() => expect(view.onFinish).toHaveBeenCalled())
    expect(m.settings.updateAutoRenewalSettings).toHaveBeenCalledTimes(1)
    expect(m.settings.updateAutoRenewalSettings.mock.calls[0]).toEqual([{ enabled: true }])
  })

  it('12 auto-renewal checkbox: says what becomes of the old certificates, and sends that choice when changed', async () => {
    const view = open({ resume: RESUMED })
    await waitFor(() => expect(box()).not.toBeNull())
    expect(screen.queryByTestId('old-certificate')).toBeNull()
    fireEvent.click(box())
    expect(screen.getByTestId('old-certificate-effect')).toHaveTextContent('previousVersions.effect.after_deployment_any')
    fireEvent.change(document.getElementById('deploy-wizard-old'), { target: { value: 'after_days' } })
    const days = document.getElementById('deploy-wizard-old_days')
    fireEvent.change(days, { target: { value: '0' } })
    finish()
    expect(m.settings.updateAutoRenewalSettings).not.toHaveBeenCalled()
    fireEvent.change(days, { target: { value: '30' } })
    finish()
    await waitFor(() => expect(view.onFinish).toHaveBeenCalled())
    expect(m.settings.updateAutoRenewalSettings.mock.calls).toEqual([[{ enabled: true, old_certificate: 'after_days', old_certificate_days: 30 }]])
  })

  it('12 auto-renewal checkbox: unchecked, or closed, sends nothing', async () => {
    const view = open({ resume: RESUMED })
    await waitFor(() => expect(box()).not.toBeNull())
    finish()
    await waitFor(() => expect(view.onFinish).toHaveBeenCalled())
    view.unmount()
    const closed = open({ resume: RESUMED })
    await waitFor(() => expect(box()).not.toBeNull())
    fireEvent.click(box())
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.close' }))
    expect(closed.onClose).toHaveBeenCalled()
    expect(m.settings.updateAutoRenewalSettings).not.toHaveBeenCalled()
  })

  it('12 auto-renewal checkbox: a refused PATCH keeps the dialog open with its message', async () => {
    m.settings.updateAutoRenewalSettings.mockRejectedValue(refusal(500, 'Failed to update auto-renewal settings'))
    const view = open({ resume: RESUMED })
    await waitFor(() => expect(box()).not.toBeNull())
    fireEvent.click(box())
    finish()
    const problemBox = await screen.findByTestId('deploy-wizard-problem')
    expect(within(problemBox).getByRole('alert')).toHaveTextContent('Failed to update auto-renewal settings')
    expect(view.onFinish).not.toHaveBeenCalled()
  })

  it('12 auto-renewal checkbox: none without write:settings, none when another reason holds', async () => {
    m.perms = ['read:deploy', 'write:deploy', 'read:settings']
    const view = open({ resume: RESUMED })
    await waitFor(() => expect(screen.getByTestId('deploy-wizard-renewal')).toHaveAttribute('data-reason', 'disabled'))
    expect(screen.getByTestId('deploy-wizard-renewal')).toHaveTextContent('deploy.wizard.coverage.disabled|')
    expect(box()).toBeNull()
    view.unmount()
    m.perms = ['*']
    for (const [settings, certificate, reason] of [
      [{ ...AR_OFF, enabled: true }, CERT, 'covered'],
      [AR_OFF, { ...CERT, source: 'scep' }, 'covered'],
      [{ ...AR_OFF, renewal_sources: ['manual'] }, { ...CERT, source: 'scep' }, 'source_excluded'],
      [AR_OFF, { ...CERT, has_private_key: false }, 'no_key'],
      [AR_OFF, { ...CERT, source: 'acme_client' }, 'acme_client'],
      [AR_OFF, { ...CERT, windows_profile_id: 3 }, 'windows'],
    ]) {
      m.settings.getAutoRenewalSettings.mockResolvedValue({ data: settings })
      const v = open({ resume: RESUMED, certificate })
      await waitFor(() => expect(screen.getByTestId('deploy-wizard-renewal')).toHaveAttribute('data-reason', reason === 'covered' && !settings.enabled ? 'disabled' : reason))
      if (settings.enabled || reason !== 'covered') expect(box(), reason).toBeNull()
      v.unmount()
    }
  })

  it('12 auto-renewal checkbox: a covered certificate names its date and its target', async () => {
    m.settings.getAutoRenewalSettings.mockResolvedValue({ data: { ...AR_OFF, enabled: true } })
    open({ resume: RESUMED })
    await waitFor(() => expect(screen.getByTestId('deploy-wizard-renewal')).toHaveAttribute('data-reason', 'covered'))
    expect(screen.getByTestId('deploy-wizard-renewal')).toHaveTextContent(/deploy\.wizard\.coverage\.covered\|.+\|web/)
  })
  it('12 auto-renewal checkbox: a window already open says the next pass, not a past date', async () => {
    m.settings.getAutoRenewalSettings.mockResolvedValue({ data: { ...AR_OFF, enabled: true } })
    const near = { ...CERT, valid_from: new Date(Date.now() - 345 * DAY).toISOString(), valid_to: new Date(Date.now() + 20 * DAY).toISOString() }
    open({ resume: RESUMED, certificate: near })
    await waitFor(() => expect(screen.getByTestId('deploy-wizard-renewal')).toHaveAttribute('data-reason', 'covered'))
    expect(screen.getByTestId('deploy-wizard-renewal')).toHaveTextContent('deploy.wizard.coverage.coveredDue|web')
  })
})

describe('13 renewal state read fresh', () => {
  it('13 renewal state read fresh: read on arrival at the last step, an unreadable state gives no checkbox', async () => {
    m.settings.getAutoRenewalSettings.mockRejectedValue(refusal(500, 'Internal error'))
    m.deploy.createBinding.mockResolvedValue({ data: { ...BINDING, id: 9 }, message: 'Deploy binding created: initial deployment queued' })
    await toFiles()
    expect(m.settings.getAutoRenewalSettings).not.toHaveBeenCalled()
    const certPath = await waitFor(() => { const el = document.getElementById('deploy-wizard-cert-path'); expect(el).not.toBeNull(); return el })
    fireEvent.change(certPath, { target: { value: '/etc/ssl/app.pem' } })
    next()
    await waitFor(() => expect(screen.getByTestId('deploy-wizard-renewal')).toHaveAttribute('data-reason', 'unknown'))
    expect(m.settings.getAutoRenewalSettings).toHaveBeenCalledTimes(1)
    expect(screen.getByTestId('deploy-wizard-renewal')).toHaveTextContent('deploy.wizard.coverage.unknown|Internal error')
    expect(document.getElementById('deploy-wizard-enable-renewal')).toBeNull()
  })
  it('13 renewal state read fresh: a server message already closed by a period is not given a second one', async () => {
    m.settings.getAutoRenewalSettings.mockRejectedValue(refusal(500, 'Internal error.'))
    mine = [BINDING]
    open({ resume: { step: 3, targetId: 1, bindingId: 5 } })
    await waitFor(() => expect(screen.getByTestId('deploy-wizard-renewal')).toHaveAttribute('data-reason', 'unknown'))
    // The key closes the sentence itself
    expect(screen.getByTestId('deploy-wizard-renewal').textContent).toBe('deploy.wizard.coverage.unknown|Internal error')
  })
})

describe('15 resume', () => {
  it('15 resume: closed then opened again, the step and the ids kept', async () => {
    let kept = {}
    const onResume = (patch) => { kept = { ...kept, ...patch } }
    const first = await toFiles({ onResume })
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.close' }))
    expect(first.onClose).toHaveBeenCalled()
    first.unmount()
    expect(kept).toMatchObject({ step: 2, targetId: 1 })
    open({ resume: kept })
    await waitFor(() => expect(stepTitle()).toBe('deploy.wizard.stepFiles'))
  })

  it('15 resume: after a reload, the target bound without a delivered push is chosen first', async () => {
    m.deploy.getTargets.mockResolvedValue({ data: [SSH, API] })
    mine = [
      { ...BINDING, target_id: 1, last_delivery: { status: 'delivered' } },
      { ...BINDING, id: 6, target_id: 2, last_delivery: { status: 'failed' } },
    ]
    open({ resume: {} })
    const select = await screen.findByLabelText('deploy.target')
    expect(select).toHaveValue('2')
    expect(stepTitle()).toBe('deploy.wizard.stepTarget')
    expect(within(select).getByRole('option', { name: /fw .*deploy.wizard.targetBound/ })).toBeInTheDocument()
  })

  it('15 resume: a kept target gone sends the wizard back to the first step', async () => {
    open({ resume: { step: 3, targetId: 99, bindingId: 5 } })
    await screen.findByLabelText('deploy.target')
    expect(stepTitle()).toBe('deploy.wizard.stepTarget')
  })
})
