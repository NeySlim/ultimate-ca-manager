/**
 * The SSL Checker keeps what it read (#480): the chain the server presented under the certificate,
 * a download made in the browser from the PEM the API returned (PEM or DER, the chain in PEM only and
 * never its root), and an import through the usual routes, offered only to who may write there.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import en from '../../i18n/locales/en.json'
import { apiContract } from '../../test/apiContract'

const i18n = vi.hoisted(() => ({ en: null }))
vi.mock('react-i18next', () => {
  const lookup = (key) => key.split('.').reduce((node, part) => (node == null ? node : node[part]), i18n.en)
  const t = (key, opts) => {
    const vars = typeof opts === 'object' && opts ? opts : {}
    const template = lookup(key)
    if (typeof template !== 'string') return key
    return template.replace(/\{\{(\w+)\}\}/g, (_m, name) => (vars[name] ?? `{{${name}}}`))
  }
  return { useTranslation: () => ({ t, i18n: { language: 'en' } }), Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init: () => {} } }
})
i18n.en = en

const perms = vi.hoisted(() => ({ granted: [] }))
const calls = vi.hoisted(() => ({ download: null, importCert: null, addTrusted: null, success: null, error: null }))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: calls.success, showError: calls.error }),
  useMobile: () => ({ isMobile: false, isTablet: false, isDesktop: true }),
}))
vi.mock('../../hooks', () => ({ useClipboard: () => ({ copy: vi.fn() }) }))
vi.mock('../../hooks/usePermission', () => ({ usePermission: () => ({ hasPermission: (p) => perms.granted.includes(p) }) }))
vi.mock('../../lib/utils', async (importOriginal) => ({ ...(await importOriginal()), downloadBlob: (...args) => calls.download(...args) }))

const answer = vi.hoisted(() => ({ data: null }))
vi.mock('../../services', () => ({
  toolsService: { checkSsl: () => Promise.resolve({ data: answer.data }) },
  certificatesService: { import: (...args) => calls.importCert(...args) },
  truststoreService: { add: (...args) => calls.addTrusted(...args) },
}))

import CertificateToolsPage from '../CertificateToolsPage'

const CHECK = apiContract('tools_check_ssl')
const [LEAF, INTER, ROOT] = CHECK.chain
const t = en.tools
const fakePem = (tag) => `-----BEGIN CERTIFICATE-----\n${btoa(tag)}\n-----END CERTIFICATE-----\n`
const entry = (cn, issuer, isCa, index) => ({
  ...INTER, subject: { commonName: cn }, issuer: { commonName: issuer }, is_ca: isCa,
  self_signed: cn === issuer, presented_index: index, pem: fakePem(cn), fingerprints: { sha256: cn },
  on_path: false,
})
// Sent beside the path: a CA the root also signed, a server certificate and an unrelated root
const STRAY_CA = entry('Stray Issuing CA', 'Example Root CA', true, 3)
const NON_CA = entry('other.example.com', 'Example Issuing CA', false, 4)
const OTHER_ROOT = entry('Unrelated Root CA', 'Unrelated Root CA', true, 5)
const CROWDED = { ...CHECK, chain: [LEAF, INTER, ROOT, STRAY_CA, NON_CA, OTHER_ROOT] }

const readText = (blob) => new Promise((r) => { const f = new FileReader(); f.onload = () => r(f.result); f.readAsText(blob) })
const readBytes = (blob) => new Promise((r) => { const f = new FileReader(); f.onload = () => r(new Uint8Array(f.result)); f.readAsArrayBuffer(blob) })
const derOf = (pem) => Uint8Array.from(atob(pem.replace(/-----[A-Z ]+-----|\s/g, '')), (c) => c.charCodeAt(0))

async function check(data = CHECK) {
  answer.data = data
  render(<MemoryRouter><CertificateToolsPage /></MemoryRouter>)
  fireEvent.change(screen.getByLabelText(t.hosts), { target: { value: 'tls.example.com' } })
  fireEvent.click(screen.getByText(t.checkSSL))
  await screen.findByText(t.sslCheckResult)
}
const includeChain = () => fireEvent.click(screen.getByLabelText(t.includeChain))
const download = () => fireEvent.click(screen.getByRole('button', { name: /^Download / }))
const importButton = () => screen.queryByRole('button', { name: t.importIntoUcm })

beforeEach(() => {
  perms.granted = ['admin:system', 'write:certificates', 'write:truststore']
  calls.download = vi.fn()
  calls.importCert = vi.fn().mockResolvedValue({ data: {} })
  calls.addTrusted = vi.fn().mockResolvedValue({ data: {} })
  calls.success = vi.fn()
  calls.error = vi.fn()
})

describe('SSL Checker: the chain presented', () => {
  it('lists every certificate the server sent under the certificate, with its role', async () => {
    await check()
    const rows = [...screen.getByRole('list', { name: t.presentedChain }).querySelectorAll('li')]
    expect(rows.map((r) => r.querySelector('strong').textContent)).toEqual(['tls.example.com', 'Example Issuing CA', 'Example Root CA'])
    expect(rows[0]).toHaveTextContent(t.chainRoleServer)
    expect(rows[1]).toHaveTextContent(t.chainRoleIntermediate)
    expect(rows[2]).toHaveTextContent(t.chainRoleRoot)
    expect(screen.queryByText(/sent in position/)).toBeNull()
  })

  it('says where a certificate the server sent out of order stood', async () => {
    await check({ ...CHECK, chain: [LEAF, { ...INTER, presented_index: 2 }, { ...ROOT, presented_index: 1 }] })
    const rows = [...screen.getByRole('list', { name: t.presentedChain }).querySelectorAll('li')]
    expect(rows[1]).toHaveTextContent('sent in position 3')
    expect(rows[2]).toHaveTextContent('sent in position 2')
  })

  it('shows a result without a chain as before', async () => {
    const { chain: _chain, pem: _pem, ...bare } = CHECK
    await check(bare)
    expect(screen.queryByRole('list', { name: t.presentedChain })).toBeNull()
    expect(screen.queryByText(t.saveCertificate)).toBeNull()
  })
})

describe('SSL Checker: download', () => {
  it('saves the server certificate alone in PEM', async () => {
    await check()
    download()
    const [blob, name] = calls.download.mock.calls[0]
    expect(name).toBe('tls.example.com.pem')
    expect(await readText(blob)).toBe(LEAF.pem)
  })

  it('saves the certificate then the intermediates with the chain, never the root', async () => {
    await check()
    includeChain()
    download()
    const [blob, name] = calls.download.mock.calls[0]
    expect(name).toBe('tls.example.com-fullchain.pem')
    expect(await readText(blob)).toBe(LEAF.pem + INTER.pem)
  })

  it('keeps only the CAs on the issuance path, never what the server sent beside it', async () => {
    await check(CROWDED)
    includeChain()
    download()
    expect(await readText(calls.download.mock.calls[0][0])).toBe(LEAF.pem + INTER.pem)
  })

  it('stops the path at a certificate that names the issuer but is no CA', async () => {
    await check({ ...CHECK, chain: [LEAF, { ...INTER, is_ca: false }, ROOT] })
    includeChain()
    download()
    expect(await readText(calls.download.mock.calls[0][0])).toBe(LEAF.pem)
  })

  it('takes the path the server flagged, never a CA whose name only reads the same', async () => {
    // format_name keeps one value per attribute: a CA off the path can read as the issuer's name
    const LOOKALIKE = entry('Example Issuing CA', 'Example Root CA', true, 1)
    await check({ ...CHECK, chain: [LEAF, LOOKALIKE] })
    includeChain()
    download()
    expect(await readText(calls.download.mock.calls[0][0])).toBe(LEAF.pem)
  })

  it('saves the server certificate alone in DER, chain or not', async () => {
    await check()
    includeChain()
    fireEvent.click(screen.getByRole('button', { name: 'DER' }))
    expect(screen.getByText(t.derLeafOnly)).toBeInTheDocument()
    download()
    const [blob, name] = calls.download.mock.calls[0]
    expect(name).toBe('tls.example.com.der')
    expect(await readBytes(blob)).toEqual(derOf(LEAF.pem))
  })
})

describe('SSL Checker: import', () => {
  it('imports the server certificate through the certificate import, nothing replaced', async () => {
    await check()
    fireEvent.click(importButton())
    await waitFor(() => expect(calls.importCert).toHaveBeenCalledTimes(1))
    const form = calls.importCert.mock.calls[0][0]
    expect(form.get('pem_content')).toBe(LEAF.pem)
    expect(form.get('name')).toBe('tls.example.com')
    expect(form.get('import_key')).toBe('false')
    expect(form.get('update_existing')).toBe('false')
    expect(calls.addTrusted).not.toHaveBeenCalled()
    await screen.findByText(en.common.imported)
  })

  it('adds the CA certificates of the chain to the trust store when the chain is included', async () => {
    await check()
    includeChain()
    fireEvent.click(importButton())
    await waitFor(() => expect(calls.addTrusted).toHaveBeenCalledTimes(2))
    expect(calls.addTrusted.mock.calls.map(([body]) => body)).toEqual([
      { name: 'Example Issuing CA', certificate_pem: INTER.pem, purpose: 'intermediate_ca' },
      { name: 'Example Root CA', certificate_pem: ROOT.pem, purpose: 'root_ca' },
    ])
    expect(calls.importCert).toHaveBeenCalledTimes(1)
  })

  it('adds to the trust store only the CAs on the issuance path, the root among them', async () => {
    await check(CROWDED)
    includeChain()
    fireEvent.click(importButton())
    await waitFor(() => expect(calls.addTrusted).toHaveBeenCalledTimes(2))
    const results = await screen.findByRole('list', { name: t.importResults })
    expect(results.querySelectorAll('li')).toHaveLength(3)
    expect(calls.addTrusted.mock.calls.map(([body]) => body.name)).toEqual(['Example Issuing CA', 'Example Root CA'])
  })

  it('shows each refusal next to its certificate in the page language and goes on with the others', async () => {
    const refusal = (status, detail, details) => Object.assign(new Error(detail), { status, data: { detail, message: detail, details } })
    calls.importCert = vi.fn().mockRejectedValue(refusal(409, 'Certificate with subject "tls.example.com" already exists (ID: 7)', { code: 'already_stored' }))
    calls.addTrusted = vi.fn().mockRejectedValueOnce(refusal(403, 'Forbidden')).mockResolvedValue({ data: {} })
    await check()
    includeChain()
    fireEvent.click(importButton())
    const results = await screen.findByRole('list', { name: t.importResults })
    await waitFor(() => expect(results.querySelectorAll('li')).toHaveLength(3))
    const rows = [...results.querySelectorAll('li')]
    expect(rows[0]).toHaveTextContent(`${t.importRefusedConflict}: Certificate with subject "tls.example.com" already exists (ID: 7)`)
    expect(rows[0]).toHaveTextContent(t.notImported)
    expect(rows[1]).toHaveTextContent(`${t.importRefusedForbidden}: Forbidden`)
    expect(rows[2]).toHaveTextContent(en.common.imported)
    expect(calls.error).toHaveBeenCalled()
  })

  it('names any other conflict as a failed import, never as already stored', async () => {
    calls.importCert = vi.fn().mockRejectedValue(Object.assign(new Error('The key of this CA changed during the import'), {
      status: 409, data: { detail: 'The key of this CA changed during the import' },
    }))
    await check()
    fireEvent.click(importButton())
    const results = await screen.findByRole('list', { name: t.importResults })
    expect(results).toHaveTextContent(`${t.importRefused}: The key of this CA changed during the import`)
    expect(results).not.toHaveTextContent(t.importRefusedConflict)
  })

  it('says a refusal that carries a code in its own words, the server text left out', async () => {
    calls.importCert = vi.fn().mockRejectedValue(Object.assign(new Error('Certificate re-certifies the key of CA "X"'), {
      status: 409, data: { detail: 'Certificate re-certifies the key of CA "X"', details: { code: 'cross_certificate_detected' } },
    }))
    await check()
    fireEvent.click(importButton())
    const results = await screen.findByRole('list', { name: t.importResults })
    expect(results).toHaveTextContent(t.importRefusedCrossCertificate)
    expect(results).not.toHaveTextContent('re-certifies')
  })

  it('names a failure without a status in the page language, with what the browser said', async () => {
    calls.importCert = vi.fn().mockRejectedValue(new TypeError('Network error'))
    await check()
    fireEvent.click(importButton())
    const results = await screen.findByRole('list', { name: t.importResults })
    expect(results).toHaveTextContent(`${t.importRefused}: Network error`)
  })

  it('offers no import without write:certificates, the download still', async () => {
    perms.granted = ['admin:system', 'write:truststore']
    await check()
    expect(importButton()).toBeNull()
    expect(screen.getByRole('button', { name: /^Download / })).toBeInTheDocument()
  })

  it('imports the certificate alone and says so without write:truststore', async () => {
    perms.granted = ['admin:system', 'write:certificates']
    await check()
    expect(screen.queryByText(t.chainNeedsTruststore)).toBeNull()
    includeChain()
    expect(screen.getByText(t.chainNeedsTruststore)).toBeInTheDocument()
    fireEvent.click(importButton())
    await waitFor(() => expect(calls.importCert).toHaveBeenCalledTimes(1))
    await screen.findByText(en.common.imported)
    expect(calls.addTrusted).not.toHaveBeenCalled()
  })

  it('announces a served CA certificate as the decoder does: the waiting request\'s key, or none', async () => {
    perms.granted = ['admin:system', 'write:certificates', 'write:cas', 'write:truststore']
    const served = (completes) => ({ ...CHECK, chain: [{ ...LEAF, is_ca: true, completes_pending_request: completes }, INTER, ROOT] })
    await check(served(true))
    expect(screen.getByText(t.importAsCaWithRequestKey, { exact: false })).toBeInTheDocument()
    expect(screen.queryByText(t.importAsCa, { exact: false })).toBeNull()
  })

  it('says a served CA certificate comes without a key when no request waits for it', async () => {
    perms.granted = ['admin:system', 'write:certificates', 'write:cas', 'write:truststore']
    await check({ ...CHECK, chain: [{ ...LEAF, is_ca: true, completes_pending_request: false }, INTER, ROOT] })
    expect(screen.getByText(t.importAsCa, { exact: false })).toBeInTheDocument()
  })
})
