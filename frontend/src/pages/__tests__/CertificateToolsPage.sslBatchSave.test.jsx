/**
 * The certificates of a checked host list saved at once (#480): a ZIP of one PEM per host, and an
 * import announced in full before anything is sent, each certificate once, one after the other.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { unzipSync, strFromU8 } from 'fflate'
import en from '../../i18n/locales/en.json'
import { apiContract } from '../../test/apiContract'

const i18n = vi.hoisted(() => ({ en: null }))
vi.mock('react-i18next', () => {
  const lookup = (key) => key.split('.').reduce((node, part) => (node == null ? node : node[part]), i18n.en)
  const t = (key, opts) => {
    const vars = typeof opts === 'object' && opts ? opts : {}
    let template = lookup(key)
    if (template == null && vars.count !== undefined) template = lookup(`${key}_${vars.count === 1 ? 'one' : 'other'}`)
    if (typeof template !== 'string') return key
    return template.replace(/\{\{(\w+)\}\}/g, (_m, name) => (vars[name] ?? `{{${name}}}`))
  }
  return { useTranslation: () => ({ t, i18n: { language: 'en' } }), Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init: () => {} } }
})
i18n.en = en

const perms = vi.hoisted(() => ({ granted: [] }))
const calls = vi.hoisted(() => ({ check: null, download: null, importCert: null, addTrusted: null, success: null, error: null }))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: calls.success, showError: calls.error }),
  useMobile: () => ({ isMobile: false, isTablet: false, isDesktop: true }),
}))
vi.mock('../../hooks', () => ({ useClipboard: () => ({ copy: vi.fn() }) }))
vi.mock('../../hooks/usePermission', () => ({ usePermission: () => ({ hasPermission: (p) => perms.granted.includes(p) }) }))
vi.mock('../../lib/utils', async (importOriginal) => ({ ...(await importOriginal()), downloadBlob: (...args) => calls.download(...args) }))
vi.mock('../../services', () => ({
  toolsService: { checkSsl: (...args) => calls.check(...args) },
  certificatesService: { import: (...args) => calls.importCert(...args) },
  truststoreService: { add: (...args) => calls.addTrusted(...args) },
}))

import CertificateToolsPage from '../CertificateToolsPage'

const CHECK = apiContract('tools_check_ssl')
const [LEAF, INTER, ROOT] = CHECK.chain
const t = en.tools
const fakePem = (tag) => `-----BEGIN CERTIFICATE-----\n${btoa(tag)}\n-----END CERTIFICATE-----\n`
const leafOf = (cn) => ({ ...LEAF, subject: { commonName: cn }, pem: fakePem(cn), fingerprints: { sha256: `fp-${cn}` } })
// Each host its own certificate; shared.example.com and www.example.com serve the same one
const leafFor = (hostname) => leafOf(['shared.example.com', 'www.example.com'].includes(hostname) ? 'www.example.com' : hostname)
const answerFor = (hostname, port) => {
  const leaf = leafFor(hostname)
  return { data: { ...CHECK, hostname, port, subject: leaf.subject, pem: leaf.pem, chain: [leaf, INTER, ROOT] } }
}
const stored = () => Object.assign(new Error('Certificate with subject "x" already exists (ID: 7)'), {
  status: 409, data: { detail: 'Certificate with subject "x" already exists (ID: 7)', details: { code: 'already_stored' } },
})
const through = (checked, total) => waitFor(() => expect(document.querySelector('#test-result-ssl-checker')).toHaveTextContent(`${checked} of ${total} checked`))
const group = () => screen.getByRole('group', { name: t.batchSave })
const dialog = () => screen.getByTestId('ssl-batch-import-confirm')
const confirmButton = () => within(dialog()).getByRole('button', { name: /^Import \d+ certificate/ })
const report = () => within(group()).getByRole('list', { name: t.importResults })
const reportRows = () => [...report().querySelectorAll('li')]
const readBytes = (blob) => new Promise((r) => { const f = new FileReader(); f.onload = () => r(new Uint8Array(f.result)); f.readAsArrayBuffer(blob) })

async function checked(text, count) {
  const view = render(<MemoryRouter><CertificateToolsPage /></MemoryRouter>)
  fireEvent.change(screen.getByLabelText(t.hosts), { target: { value: text } })
  fireEvent.click(screen.getByText(t.checkSSL))
  await through(count, count)
  return view
}
const askImport = () => fireEvent.click(within(group()).getByRole('button', { name: t.importIntoUcm }))

beforeEach(() => {
  perms.granted = ['admin:system', 'write:certificates', 'write:truststore']
  calls.check = vi.fn(({ hostname, port }) => (hostname === 'down.example.com'
    ? Promise.reject(Object.assign(new Error('Connection refused'), { status: 400 }))
    : Promise.resolve(answerFor(hostname, port))))
  calls.download = vi.fn()
  calls.importCert = vi.fn().mockResolvedValue({ data: {} })
  calls.addTrusted = vi.fn().mockResolvedValue({ data: {} })
  calls.success = vi.fn()
  calls.error = vi.fn()
})

describe('SSL Checker list: download', () => {
  it('offers nothing while the list runs, then a ZIP of one PEM per host that returned a certificate', async () => {
    await checked('one.example.com\ndown.example.com\ntwo.example.com:8443', 3)
    expect(within(group()).getByText('2 hosts of the list returned a certificate.')).toBeInTheDocument()
    fireEvent.click(within(group()).getByRole('button', { name: /^Download / }))
    await waitFor(() => expect(calls.download).toHaveBeenCalledTimes(1))
    const [blob, name] = calls.download.mock.calls[0]
    expect(name).toBe('ssl-certificates.zip')
    const entries = unzipSync(await readBytes(blob))
    expect(Object.keys(entries)).toEqual(['one.example.com_443.pem', 'two.example.com_8443.pem'])
    expect(strFromU8(entries['one.example.com_443.pem'])).toBe(fakePem('one.example.com'))
  })

  it('takes the chain choice of the list, not the one of a row', async () => {
    await checked('one.example.com\ntwo.example.com', 2)
    fireEvent.click(within(group()).getByLabelText(t.includeChain))
    fireEvent.click(within(group()).getByRole('button', { name: /^Download / }))
    await waitFor(() => expect(calls.download).toHaveBeenCalledTimes(1))
    const entries = unzipSync(await readBytes(calls.download.mock.calls[0][0]))
    expect(Object.keys(entries)).toEqual(['one.example.com_443-fullchain.pem', 'two.example.com_443-fullchain.pem'])
    expect(strFromU8(entries['two.example.com_443-fullchain.pem'])).toBe(fakePem('two.example.com') + INTER.pem)
  })
})

describe('SSL Checker list: import', () => {
  it('sends nothing before the confirmation, nothing when it is cancelled', async () => {
    await checked('one.example.com\ntwo.example.com', 2)
    askImport()
    expect(within(dialog()).getByText('2 server certificates will be imported.')).toBeInTheDocument()
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(calls.importCert).not.toHaveBeenCalled()
    fireEvent.click(within(dialog()).getByRole('button', { name: en.common.cancel }))
    expect(screen.queryByTestId('ssl-batch-import-confirm')).toBeNull()
    expect(calls.importCert).not.toHaveBeenCalled()
  })

  it('lists, before sending, each distinct CA bound for the trust store with its fingerprint and its hosts', async () => {
    await checked('one.example.com\ntwo.example.com', 2)
    fireEvent.click(within(group()).getByLabelText(t.includeChain))
    askImport()
    expect(within(dialog()).getByText(/2 CA certificates will be added to the trust store; roots become trust anchors/)).toBeInTheDocument()
    const cas = [...within(dialog()).getByRole('list', { name: t.batchConfirmTrustList }).querySelectorAll('li')]
    expect(cas).toHaveLength(2)
    expect(cas[0]).toHaveTextContent('Example Issuing CA')
    expect(cas[0]).toHaveTextContent(`${t.trustNotSelfSigned} · SHA-256 ${INTER.fingerprints.sha256} · presented by 2 hosts`)
    expect(cas[1]).toHaveTextContent(`Example Root CA${t.trustSelfSigned}`)
    expect(confirmButton()).toHaveTextContent('Import 4 certificates')
    expect(calls.addTrusted).not.toHaveBeenCalled()
  })

  it('says which served CA certificates go among the CAs and which are not sent without write:cas', async () => {
    calls.check = vi.fn(({ hostname, port }) => {
      const answer = answerFor(hostname, port)
      if (hostname !== 'one.example.com') answer.data.chain[0] = { ...answer.data.chain[0], is_ca: true, completes_pending_request: true }
      return Promise.resolve(answer)
    })
    await checked('one.example.com\nca.example.com', 2)
    askImport()
    expect(within(dialog()).getByText(t.batchConfirmBlocked.replace('{{hosts}}', 'ca.example.com:443'), { exact: false })).toHaveTextContent(t.caImportNeedsWriteCas)
    expect(confirmButton()).toHaveTextContent('Import 1 certificate')
    fireEvent.click(within(dialog()).getByRole('button', { name: en.common.cancel }))
    perms.granted.push('write:cas')
    askImport()
    expect(within(dialog()).getByText('1 of them is a CA certificate:')).toBeInTheDocument()
    expect(within(dialog()).getByText(t.importAsCaWithRequestKey)).toBeInTheDocument()
  })

  it('sends a certificate two hosts serve once, each host keeping its row in the report', async () => {
    await checked('shared.example.com\nwww.example.com\none.example.com', 3)
    askImport()
    expect(within(dialog()).getByText('1 host serves a certificate another host of the list serves: it is sent once.')).toBeInTheDocument()
    fireEvent.click(confirmButton())
    await waitFor(() => expect(within(group()).getByRole('status')).toHaveTextContent('2 imported · 0 already stored · 0 failed · 0 not sent'))
    expect(calls.importCert.mock.calls.map(([form]) => form.get('name'))).toEqual(['www.example.com', 'one.example.com'])
    expect(reportRows()).toHaveLength(3)
    expect(reportRows()[1]).toHaveTextContent('www.example.com:443')
    expect(reportRows()[1]).toHaveTextContent('Identical to the certificate of shared.example.com:443')
  })

  it('sends a CA two hosts present once, through the routes of a single import', async () => {
    await checked('one.example.com\ntwo.example.com', 2)
    fireEvent.click(within(group()).getByLabelText(t.includeChain))
    askImport()
    fireEvent.click(confirmButton())
    await waitFor(() => expect(within(group()).getByRole('status')).toHaveTextContent('4 imported'))
    expect(calls.addTrusted.mock.calls.map(([body]) => body)).toEqual([
      { name: 'Example Issuing CA', certificate_pem: INTER.pem, purpose: 'intermediate_ca' },
      { name: 'Example Root CA', certificate_pem: ROOT.pem, purpose: 'root_ca' },
    ])
    const form = calls.importCert.mock.calls[0][0]
    expect([form.get('import_key'), form.get('update_existing')]).toEqual(['false', 'false'])
  })

  it('counts already stored apart, keeps the server reason, and ends without an error', async () => {
    calls.importCert = vi.fn().mockRejectedValue(stored())
    await checked('one.example.com\ntwo.example.com', 2)
    askImport()
    fireEvent.click(confirmButton())
    await waitFor(() => expect(within(group()).getByRole('status')).toHaveTextContent('0 imported · 2 already stored · 0 failed · 0 not sent'))
    expect(reportRows()[0]).toHaveTextContent(`${t.importRefusedConflict}: Certificate with subject "x" already exists (ID: 7)`)
    expect(calls.error).not.toHaveBeenCalled()
    expect(calls.success).toHaveBeenCalledWith(t.importDone)
  })

  it('reads a 409 without the code as a failure', async () => {
    calls.importCert = vi.fn().mockRejectedValue(Object.assign(new Error('changed'), { status: 409, data: { detail: 'changed' } }))
    await checked('one.example.com\ntwo.example.com', 2)
    askImport()
    fireEvent.click(confirmButton())
    await waitFor(() => expect(within(group()).getByRole('status')).toHaveTextContent('0 imported · 0 already stored · 2 failed'))
    expect(calls.error).toHaveBeenCalledWith(t.importPartlyFailed)
  })

  it('waits out a rate limit and sends the same certificate again', async () => {
    let limited = 0
    calls.importCert = vi.fn(() => (limited++ === 0
      ? Promise.reject(Object.assign(new Error('Too many requests'), { status: 429, retryAfter: 0.05 }))
      : Promise.resolve({ data: {} })))
    await checked('one.example.com\ntwo.example.com', 2)
    askImport()
    fireEvent.click(confirmButton())
    await waitFor(() => expect(within(group()).getByRole('status')).toHaveTextContent('2 imported · 0 already stored · 0 failed · 0 not sent'))
    expect(calls.importCert.mock.calls.map(([form]) => form.get('name'))).toEqual(['one.example.com', 'one.example.com', 'two.example.com'])
  })

  it('stops before the next certificate, the rest not sent, and blocks a new check meanwhile', async () => {
    let release
    calls.importCert = vi.fn(() => new Promise((resolve) => { release = () => resolve({ data: {} }) }))
    await checked('one.example.com\ntwo.example.com\nthree.example.com', 3)
    askImport()
    fireEvent.click(confirmButton())
    await waitFor(() => expect(calls.importCert).toHaveBeenCalledTimes(1))
    expect(document.getElementById('test-ssl-checker')).toBeDisabled()
    fireEvent.click(within(group()).getByRole('button', { name: t.batchStop }))
    release()
    await waitFor(() => expect(within(group()).getByRole('status')).toHaveTextContent('1 imported · 0 already stored · 0 failed · 2 not sent'))
    expect(calls.importCert).toHaveBeenCalledTimes(1)
    expect(document.getElementById('test-ssl-checker')).not.toBeDisabled()
    expect(calls.error).not.toHaveBeenCalled()
  })

  it('sends nothing more once the page is left mid-import', async () => {
    let release
    calls.importCert = vi.fn(() => new Promise((resolve) => { release = () => resolve({ data: {} }) }))
    const view = await checked('one.example.com\ntwo.example.com', 2)
    askImport()
    fireEvent.click(confirmButton())
    await waitFor(() => expect(calls.importCert).toHaveBeenCalledTimes(1))
    view.unmount()
    release()
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(calls.importCert).toHaveBeenCalledTimes(1)
    expect(calls.error).not.toHaveBeenCalled()
  })

  it('offers no import without write:certificates, the download still', async () => {
    perms.granted = ['admin:system']
    await checked('one.example.com\ntwo.example.com', 2)
    expect(within(group()).queryByRole('button', { name: t.importIntoUcm })).toBeNull()
    expect(within(group()).getByRole('button', { name: /^Download / })).toBeInTheDocument()
  })
})
