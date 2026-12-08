/**
 * Download and import of a certificate a tool read (#480), shared by the SSL Checker, each host of
 * its list and the Certificate Decoder: each panel keeps its own choices, says where the import puts
 * the certificate, and offers it only to who holds the permission that destination asks.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import en from '../../../i18n/locales/en.json'
import { apiContract } from '../../../test/apiContract'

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
const calls = vi.hoisted(() => ({ download: null, importCert: null, addTrusted: null }))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }) }))
vi.mock('../../../hooks/usePermission', () => ({ usePermission: () => ({ hasPermission: (p) => perms.granted.includes(p) }) }))
vi.mock('../../../lib/utils', async (importOriginal) => ({ ...(await importOriginal()), downloadBlob: (...args) => calls.download(...args) }))
vi.mock('../../../services', () => ({
  certificatesService: { import: (...args) => calls.importCert(...args) },
  truststoreService: { add: (...args) => calls.addTrusted(...args) },
}))

import { CertificateSave } from '../CertificateSave'

const DECODED = apiContract('tools_decode_cert_chain')
const [INTER, ROOT] = DECODED.chain
const t = en.tools
const readText = (blob) => new Promise((r) => { const f = new FileReader(); f.onload = () => r(f.result); f.readAsText(blob) })
const panels = () => screen.getAllByRole('group', { name: t.saveCertificate })
const importIn = (panel) => within(panel).queryByRole('button', { name: t.importIntoUcm })

beforeEach(() => {
  perms.granted = ['write:certificates', 'write:truststore']
  calls.download = vi.fn()
  calls.importCert = vi.fn().mockResolvedValue({ data: {} })
  calls.addTrusted = vi.fn().mockResolvedValue({ data: {} })
})

describe('CertificateSave: one state per panel', () => {
  it('keeps the chain choice and the import outcome of each panel to itself', async () => {
    render(<>
      <CertificateSave id="a" leaf={DECODED} chain={DECODED.chain} fileBase="one.example.com" />
      <CertificateSave id="b" leaf={DECODED} chain={DECODED.chain} fileBase="two.example.com" />
    </>)
    const [first, second] = panels()
    fireEvent.click(within(first).getByLabelText(t.includeChain))
    fireEvent.click(within(second).getByRole('button', { name: /^Download / }))
    fireEvent.click(within(first).getByRole('button', { name: /^Download / }))
    const [[secondBlob, secondName], [firstBlob, firstName]] = calls.download.mock.calls
    expect(secondName).toBe('two.example.com.pem')
    expect(await readText(secondBlob)).toBe(DECODED.pem)
    expect(firstName).toBe('one.example.com-fullchain.pem')
    expect(await readText(firstBlob)).toBe(DECODED.pem + INTER.pem)
    fireEvent.click(importIn(second))
    await within(second).findByRole('list', { name: t.importResults })
    expect(within(first).queryByRole('list', { name: t.importResults })).toBeNull()
    expect(calls.addTrusted).not.toHaveBeenCalled()
  })

  it('offers no chain when the input held a single certificate', () => {
    render(<CertificateSave id="a" leaf={DECODED} offerChain={false} variant="decoded" />)
    expect(screen.queryByLabelText(t.includeChain)).toBeNull()
  })
})

describe('CertificateSave: destination and permission', () => {
  const CA = { ...INTER }

  it('announces a certificate as such and imports it with write:certificates', async () => {
    render(<CertificateSave id="a" leaf={DECODED} chain={DECODED.chain} variant="decoded" />)
    expect(screen.getByText(t.importAsCertificate)).toBeInTheDocument()
    fireEvent.click(importIn(panels()[0]))
    await waitFor(() => expect(calls.importCert).toHaveBeenCalledTimes(1))
    const results = await screen.findByRole('list', { name: t.importResults })
    expect(results).toHaveTextContent(en.common.certificates)
  })

  it('announces a CA certificate as a CA without its key, before any import', () => {
    perms.granted = ['write:certificates', 'write:cas']
    render(<CertificateSave id="a" leaf={CA} chain={[ROOT]} variant="decoded" />)
    expect(screen.getByText(t.importAsCa)).toBeInTheDocument()
    expect(calls.importCert).not.toHaveBeenCalled()
  })

  it('announces a CA certificate that completes a request waiting in UCM as taking its key', () => {
    perms.granted = ['write:certificates', 'write:cas']
    render(<CertificateSave id="a" leaf={{ ...CA, completes_pending_request: true }} chain={[ROOT]} variant="decoded" />)
    expect(screen.getByText(t.importAsCaWithRequestKey)).toBeInTheDocument()
    expect(screen.queryByText(t.importAsCa)).toBeNull()
  })

  it('offers the import of a CA certificate only with write:cas, and says why', () => {
    perms.granted = ['write:certificates', 'write:truststore']
    render(<CertificateSave id="a" leaf={CA} chain={[ROOT]} variant="decoded" />)
    expect(importIn(panels()[0])).toBeNull()
    expect(screen.getByText(new RegExp(t.caImportNeedsWriteCas.replace(/[.:]/g, '\\$&')))).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Download / })).toBeInTheDocument()
  })

  it('imports a CA certificate with write:cas, listed among the Certificate Authorities, without key', async () => {
    perms.granted = ['write:certificates', 'write:cas']
    render(<CertificateSave id="a" leaf={CA} chain={[ROOT]} variant="decoded" />)
    fireEvent.click(importIn(panels()[0]))
    await waitFor(() => expect(calls.importCert).toHaveBeenCalledTimes(1))
    const form = calls.importCert.mock.calls[0][0]
    expect(form.get('pem_content')).toBe(CA.pem)
    expect(form.get('import_key')).toBe('false')
    const results = await screen.findByRole('list', { name: t.importResults })
    expect(results).toHaveTextContent(en.common.cas)
  })

  it('says a PKCS#12 key is never imported', () => {
    render(<CertificateSave id="a" leaf={DECODED} chain={DECODED.chain} variant="decoded" fromPkcs12 />)
    expect(screen.getByText(new RegExp(t.pkcs12KeyNotImported.replace(/[.#:]/g, '\\$&')))).toBeInTheDocument()
  })

  it('offers no import without write:certificates, and announces nothing', () => {
    perms.granted = ['write:cas']
    render(<CertificateSave id="a" leaf={DECODED} chain={DECODED.chain} variant="decoded" />)
    expect(importIn(panels()[0])).toBeNull()
    expect(screen.queryByText(t.importAsCertificate)).toBeNull()
  })
})
