/**
 * Every form that offers a list of keys sends the key it shows, from the moment the policies are known: they may
 * withdraw the one picked before (FIPS mode). Each form is played against the HTTP client alone. A new one is
 * found by the list it draws and fails here until it is played too.
 */
import { readFileSync, readdirSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { clickOnceShown } from '../clickOnceShown'

const http = vi.hoisted(() => ({ get: null, sent: [] }))
vi.mock('../../services/apiClient', () => {
  const write = (url, body) => { http.sent.push(body); return Promise.resolve({ data: { id: 9 } }) }
  const apiClient = { get: (...a) => http.get(...a), post: write, put: write, patch: write, delete: () => Promise.resolve({}) }
  const createCRUDService = (path) => ({
    getAll: () => http.get(path), getById: (id) => http.get(`${path}/${id}`), create: (body) => write(path, body), update: (id, body) => write(`${path}/${id}`, body),
  })
  return { apiClient, createCRUDService, buildQueryString: () => '', holdSignOut: () => () => {} }
})
const stable = vi.hoisted(() => ({
  i18n: { t: (key) => key, i18n: { language: 'en', on: () => {}, off: () => {} } },
  notify: { showSuccess() {}, showError() {}, showInfo() {}, showWarning() {}, showConfirm: async () => true },
  mobile: { isMobile: false, isDesktop: true, screenWidth: 1440 },
  ws: { muteToasts() {}, subscribe: () => () => {}, isConnected: false },
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n, Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init() {} },
}))
vi.mock('../../contexts', () => ({ useNotification: () => stable.notify, useMobile: () => stable.mobile, useInspector: () => ({ openEntity() {}, windows: [], prefs: {} }) }))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => stable.mobile }))
vi.mock('../../hooks', async () => ({
  ...(await vi.importActual('../../hooks')),
  usePermission: () => ({ canWrite: () => true, canDelete: () => true, canRead: () => true, hasPermission: () => true }),
  useWebSocket: () => stable.ws,
}))

import CSRsPage from '../../pages/CSRsPage'
import SSHCAsPage from '../../pages/SSHCAsPage'
import SSHCertificatesPage from '../../pages/SSHCertificatesPage'
import { TemplateForm } from '../../pages/TemplatesPage'
import ChangeOrderKeyDialog from '../../pages/acme/ChangeOrderKeyDialog'
import CreateAccountForm from '../../pages/acme/CreateAccountForm'
import RequestCertificateForm from '../../pages/acme/RequestCertificateForm'
import ClientSettingsView from '../../pages/acme/client/ClientSettingsView'
import { CreateCAModal } from '../../pages/cas/CreateCAModal'
import PkiSetupWizard from '../../pages/cas/PkiSetupWizard'
import { IssueCertificateForm } from '../../pages/certificates/IssueCertificateForm'
import { KeyModal } from '../../pages/hsm/HsmModals'
import SignerForm from '../../pages/tsa/SignerForm'

const send = (body) => { http.sent.push(body); return Promise.resolve({}) }
const show = (form) => render(<MemoryRouter><div className="atl">{form}</div></MemoryRouter>)
const press = async (text) => fireEvent.click((await screen.findAllByText(text))[0])
const fill = (el, value) => fireEvent.change(el, { target: { value } })
const list = (label) => () => screen.getByLabelText(label)
const last = (text) => () => screen.getAllByText(text).at(-1)
const submit = () => document.querySelector('form button[type="submit"]')
const CA = { id: 3, refid: 'r3', descr: 'Services CA', has_private_key: true, status: 'Active' }

/** open: the form filled but for its key; keys: its list; picked: the key FIPS mode withdraws; button: what sends; then: a second step. */
const FORMS = {
  'pages/hsm/HsmModals.jsx': {
    open: () => { show(<KeyModal provider={{ id: 1, provider_type: 'pkcs11' }} onSave={send} onClose={() => {}} />); fill(document.querySelector('form input'), 'k') },
    keys: list('common.keyType'), picked: 'pq', button: last('common.generate'),
  },
  'pages/SSHCAsPage.jsx': {
    open: async () => { show(<SSHCAsPage />); await press('sshCas.createCA'); fill(await screen.findByPlaceholderText('sshCas.modal.descriptionPlaceholder'), 'ca') },
    keys: list('sshCas.keyAlgorithm'), picked: 'ed25519', button: submit,
  },
  'pages/SSHCertificatesPage.jsx': {
    open: async () => {
      show(<SSHCertificatesPage />); await press('sshCertificates.issueCertificate'); await press('sshCertificates.generateKeyPair')
      fill(document.querySelector('form input'), 'alice')
    },
    keys: list('common.keyAlgorithm'), picked: 'ed25519', button: submit,
  },
  'pages/CSRsPage.jsx': {
    open: async () => { show(<CSRsPage />); await press('csrs.generateCSR'); await screen.findByLabelText('common.keyType'); fill(document.getElementById('csr-gen-cn'), 'pq.example') },
    keys: list('common.keyType'), picked: 'ML-DSA-65', button: last('csrs.generateCSR'),
  },
  'pages/tsa/SignerForm.jsx': {
    open: () => show(<SignerForm cas={[CA]} caRefid="r3" onClose={() => {}} onIssued={() => {}} />),
    keys: list('tsa.signerGenerateKeyType'), picked: 'ML-DSA-65', button: submit,
  },
  'pages/TemplatesPage.jsx': {
    open: () => { show(<TemplateForm template={null} onSubmit={send} onCancel={() => {}} />); fill(screen.getByPlaceholderText('templates.namePlaceholder'), 'New') },
    keys: list('common.keyType'), picked: 'ML-DSA-65', button: last('common.create'),
  },
  'pages/acme/RequestCertificateForm.jsx': {
    open: () => {
      show(<RequestCertificateForm onSubmit={send} onPreflight={() => {}} onCancel={() => {}} dnsProviders={[]} defaultEnvironment="staging" defaultEmail="a@example.com" />)
      fill(screen.getByLabelText(/^acme\.domains/), 'example.com')
    },
    keys: list('acme.keyType'), picked: 'ML-DSA-65', button: last('acme.requestCertificate'),
  },
  'pages/acme/ChangeOrderKeyDialog.jsx': {
    open: () => show(<ChangeOrderKeyDialog order={{ key_type: 'EC-BP256', key_source: 'generate' }} name="o" onSubmit={send} onClose={() => {}} />),
    keys: list('acme.keyType'), picked: 'ML-DSA-65', button: last('acme.sendToCa'),
  },
  'pages/acme/client/ClientSettingsView.jsx': {
    open: () => show(<ClientSettingsView settings={{ key_type: 'RSA-2048', renewal_days: 30, dns_propagation_timeout: 60, dns_propagation_delay: 0, tls_alpn_port: 443 }} onSaved={() => {}} />),
    keys: list('acme.keyType'), picked: 'ML-DSA-65', button: () => document.getElementById('settings-save'),
  },
  'pages/cas/CreateCAModal.jsx': {
    open: () => { show(<CreateCAModal open onClose={() => {}} cas={[]} onSuccess={() => {}} />); fill(screen.getByLabelText('common.commonName (CN)'), 'Root') },
    keys: list('common.keyAlgorithm'), picked: 'ML-DSA', button: last('common.createCA'),
  },
  'pages/cas/PkiSetupWizard.jsx': {
    open: async () => {
      show(<PkiSetupWizard cas={[]} onResume={() => {}} onClose={() => {}} onFinish={() => {}} onOpenFull={() => {}} onOpenImport={() => {}} />)
      await screen.findByText('cas.pkiWizard.addressCurrent')
      fireEvent.click(screen.getByRole('button', { name: /^atelier\.wizard\.(next|act\.\w+)$/ }))
      fill(await screen.findByLabelText('common.commonName (CN)'), 'Root')
    },
    keys: list('common.keyAlgorithm'), picked: 'ML-DSA-65', button: () => screen.getByRole('button', { name: /^atelier\.wizard\.act\.createRoot$/ }),
  },
  'pages/certificates/IssueCertificateForm.jsx': {
    open: () => {
      show(<IssueCertificateForm cas={[CA]} t={stable.i18n.t} onSubmit={send} onCancel={() => {}} initialData={{ ca_id: 3 }} />)
      fill(screen.getByLabelText('common.commonName (CN)'), 'pq.example')
    },
    keys: list('certificates.issueForm.keyAlgorithm'), picked: 'ML-DSA-65', button: () => screen.getByRole('button', { name: /toReview/ }),
    then: async () => fireEvent.click(await screen.findByTestId('issue-submit')),
  },
}
// Lists no policy can take a key from
const SAFE = {
  'pages/PoliciesPage.jsx': 'boxes of allowed keys: it writes the policy, and sends no key',
  'pages/acme/CreateAccountForm.jsx': 'RSA and NIST curves only, which every FIPS module approves: checked below',
}
const WITHDRAWN = /ml-?dsa|ed25519/i

describe('a form that offers a list of keys', () => {
  let answer
  beforeEach(() => {
    cleanup()
    localStorage.clear()
    http.sent = []
    const policies = new Promise((resolve) => { answer = () => resolve({ data: { fips: true } }) })
    http.get = (url) => {
      if (String(url).startsWith('/policies/effective')) return policies
      if (String(url).includes('public-endpoints')) return Promise.resolve({ data: { protocol: { base_url: 'http://pki.example', effective_url: 'http://pki.example' } } })
      return Promise.resolve({ data: String(url).endsWith('ssh/cas') ? [{ id: 5, name: 'Users CA', ca_type: 'user' }] : [] })
    }
  })

  it('is played here, whichever file draws it', () => {
    const src = resolve(__dirname, '../..')
    const found = readdirSync(src, { recursive: true }).map(String)
      .filter((f) => f.endsWith('.jsx') && !f.includes('__tests__'))
      .filter((f) => /\b(listAlgorithms|groupedOptions|sshKeyOptions|allowedCaKeys|ISSUE_KEY_CHOICES|useKeyPlatform|useEffectiveAlgorithms)\b/.test(readFileSync(join(src, f), 'utf8')))
      .map((f) => relative(src, join(src, f)))
    expect(found.sort()).toEqual([...Object.keys(FORMS), ...Object.keys(SAFE)].sort())
  })

  it.each(Object.keys(FORMS))('sends the key it shows as soon as FIPS mode is known: %s', async (file) => {
    const { open, keys, picked, button, then } = FORMS[file]
    await open()
    const options = () => [...keys().options].map((o) => o.value)
    await waitFor(() => expect(options()).toContain(picked))
    fill(keys(), picked)
    expect(keys().value).toBe(picked)
    const before = options().length
    http.sent = []
    let shown
    const clicked = clickOnceShown(() => options().length < before, () => { shown = keys().value; return button() })
    answer()
    await clicked
    await then?.()
    await waitFor(() => expect(http.sent).not.toEqual([]))
    // A form may keep the key it had, shown as such; else nothing of it leaves
    if (shown === picked) expect(JSON.stringify(http.sent)).toMatch(WITHDRAWN)
    else expect(JSON.stringify(http.sent)).not.toMatch(WITHDRAWN)
  })

  it('loses no key to FIPS mode: the ACME account', async () => {
    show(<CreateAccountForm onSubmit={send} onCancel={() => {}} />)
    const options = () => [...screen.getByLabelText('common.keyType').options].map((o) => o.value)
    const before = options()
    answer()
    await new Promise((r) => setTimeout(r, 20))
    expect(options()).toEqual(before)
  })
})
