/**
 * The Certificate Decoder reads a fullchain whole (#480): the decoded certificate first, the others
 * it came with under it, and the same download and import as the SSL Checker, the chain offered
 * only when more than one certificate was given.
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
    let template = lookup(key)
    if (typeof template !== 'string' && typeof vars.count === 'number') template = lookup(`${key}_${vars.count === 1 ? 'one' : 'other'}`)
    if (typeof template !== 'string') return key
    return template.replace(/\{\{(\w+)\}\}/g, (_m, name) => (vars[name] ?? `{{${name}}}`))
  }
  return { useTranslation: () => ({ t, i18n: { language: 'en' } }), Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init: () => {} } }
})
i18n.en = en

const perms = vi.hoisted(() => ({ granted: [] }))
const calls = vi.hoisted(() => ({ download: null, importCert: null, addTrusted: null }))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }),
  useMobile: () => ({ isMobile: false, isTablet: false, isDesktop: true }),
}))
vi.mock('../../hooks', () => ({ useClipboard: () => ({ copy: vi.fn() }) }))
vi.mock('../../hooks/usePermission', () => ({ usePermission: () => ({ hasPermission: (p) => perms.granted.includes(p) }) }))
vi.mock('../../lib/utils', async (importOriginal) => ({ ...(await importOriginal()), downloadBlob: (...args) => calls.download(...args) }))

const answer = vi.hoisted(() => ({ data: null }))
vi.mock('../../services', () => ({
  toolsService: { decodeCert: () => Promise.resolve({ data: answer.data }) },
  certificatesService: { import: (...args) => calls.importCert(...args) },
  truststoreService: { add: (...args) => calls.addTrusted(...args) },
}))

import CertificateToolsPage from '../CertificateToolsPage'

const FULLCHAIN = apiContract('tools_decode_cert_chain')
const SINGLE = apiContract('tools_decode_cert')
const [INTER, ROOT] = FULLCHAIN.chain
const t = en.tools
const readText = (blob) => new Promise((r) => { const f = new FileReader(); f.onload = () => r(f.result); f.readAsText(blob) })

async function decode(data) {
  answer.data = data
  render(<MemoryRouter><CertificateToolsPage /></MemoryRouter>)
  fireEvent.click(screen.getByRole('link', { name: t.decoder }))
  fireEvent.change(screen.getByRole('textbox'), { target: { value: FULLCHAIN.pem + INTER.pem + ROOT.pem } })
  fireEvent.click(screen.getByText(t.decodeCert))
  await screen.findByText(en.common.certificateDetails)
}

beforeEach(() => {
  perms.granted = ['write:certificates', 'write:truststore']
  calls.download = vi.fn()
  calls.importCert = vi.fn().mockResolvedValue({ data: {} })
  calls.addTrusted = vi.fn().mockResolvedValue({ data: {} })
})

describe('Certificate Decoder: a fullchain', () => {
  it('names the certificate blocks it could not read, the others decoded', async () => {
    await decode({ ...FULLCHAIN, unread_blocks: [3] })
    expect(screen.getByText(t.unreadBlocks_one.replace('{{count}}', '1').replace('{{blocks}}', '3'))).toBeInTheDocument()
  })

  it('names several unreadable blocks', async () => {
    await decode({ ...FULLCHAIN, unread_blocks: [2, 4] })
    expect(screen.getByText(t.unreadBlocks_other.replace('{{count}}', '2').replace('{{blocks}}', '2, 4'))).toBeInTheDocument()
  })

  it('lists the decoded certificate then the CAs it came with', async () => {
    await decode(FULLCHAIN)
    const rows = [...screen.getByRole('list', { name: t.decodedChain }).querySelectorAll('li')]
    expect(rows.map((r) => r.querySelector('strong').textContent)).toEqual(['tls.example.com', 'Example Issuing CA', 'Example Root CA'])
    expect(rows[0]).toHaveTextContent(t.chainRoleDecoded)
    expect(rows[1]).toHaveTextContent(t.chainRoleIntermediate)
    expect(rows[2]).toHaveTextContent(t.chainRoleRoot)
  })

  it('keeps in view that the decoded chain is not verified', async () => {
    await decode(FULLCHAIN)
    const note = screen.getByText(t.decodedChainHint)
    expect(note.closest('.help-tip')).toBeNull()
  })

  it('says where a certificate given out of order stood', async () => {
    await decode({ ...FULLCHAIN, presented_index: 2, chain: [{ ...INTER, presented_index: 0 }, { ...ROOT, presented_index: 1 }] })
    const rows = [...screen.getByRole('list', { name: t.decodedChain }).querySelectorAll('li')]
    expect(rows[0]).toHaveTextContent('given in position 3')
    expect(rows[1]).toHaveTextContent('given in position 1')
  })

  it('downloads the certificate and its intermediates with the chain, never the root', async () => {
    await decode(FULLCHAIN)
    fireEvent.click(screen.getByLabelText(t.includeChain))
    fireEvent.click(screen.getByRole('button', { name: /^Download / }))
    const [blob, name] = calls.download.mock.calls[0]
    expect(name).toBe('tls.example.com-fullchain.pem')
    expect(await readText(blob)).toBe(FULLCHAIN.pem + INTER.pem)
  })

  it('imports the certificate, and the CAs of its path into the trust store with the chain', async () => {
    await decode(FULLCHAIN)
    expect(screen.getByText(t.importAsCertificate)).toBeInTheDocument()
    fireEvent.click(screen.getByLabelText(t.includeChain))
    fireEvent.click(screen.getByRole('button', { name: t.importIntoUcm }))
    await waitFor(() => expect(calls.addTrusted).toHaveBeenCalledTimes(2))
    expect(calls.importCert.mock.calls[0][0].get('pem_content')).toBe(FULLCHAIN.pem)
    expect(calls.addTrusted.mock.calls.map(([body]) => body.certificate_pem)).toEqual([INTER.pem, ROOT.pem])
  })
})

describe('Certificate Decoder: a single certificate', () => {
  it('offers the download and the import, never the chain', async () => {
    await decode(SINGLE)
    expect(screen.queryByRole('list', { name: t.decodedChain })).toBeNull()
    expect(screen.queryByLabelText(t.includeChain)).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /^Download / }))
    expect(await readText(calls.download.mock.calls[0][0])).toBe(SINGLE.pem)
    expect(screen.getByRole('button', { name: t.importIntoUcm })).toBeInTheDocument()
  })

  it('announces a CA certificate as a CA and asks write:cas for it', async () => {
    await decode({ ...SINGLE, is_ca: true })
    expect(screen.getByText(new RegExp(t.importAsCa.replace(/[.,]/g, '\\$&')))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t.importIntoUcm })).toBeNull()
  })

  it('says the key of a PKCS#12 is not imported', async () => {
    await decode({ ...SINGLE, input_format: 'pkcs12' })
    expect(screen.getByText(new RegExp(t.pkcs12KeyNotImported.replace(/[.#:]/g, '\\$&')))).toBeInTheDocument()
  })
})
