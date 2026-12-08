/**
 * #474: « Prefill from a file ». Only the first CERTIFICATE block goes to the server, never a key; a
 * .p12, .pfx or .key file is refused before it is read; a CA certificate prefills Create CA only and
 * a leaf the issue form only, each refusal naming the form to use.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

const mocks = vi.hoisted(() => ({ certPrefill: vi.fn(), caPrefill: vi.fn() }))

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
vi.mock('../../services', () => ({
  certificatesService: { prefill: mocks.certPrefill },
  casService: { prefill: mocks.caPrefill },
}))

import { PrefillFromFile } from '../PrefillFromFile'

const P = 'certificates.prefillFile.'
const CERT = '-----BEGIN CERTIFICATE-----\nMIIBszCCAVmgAwIBAgIUQ2VydA==\n-----END CERTIFICATE-----'
const KEY = '-----BEGIN PRIVATE KEY-----\nMIGHAgEAMBMGByqGSM49AgEG\n-----END PRIVATE KEY-----'
const LEAF = { id: null, cn: 'web.example.test', extensions: { basic_constraints: { ca: false } } }
// A DER certificate (throwaway EC key), sent wrapped in one PEM block
const DER_B64 = 'MIIBGDCBv6ADAgECAgEBMAoGCCqGSM49BAMCMBYxFDASBgNVBAMMC2Rlci5leGFtcGxlMB4XDTI2MDEwMTAwMDAwMFoXDTI2MDEwMjAwMDAwMFowFjEUMBIGA1UEAwwLZGVyLmV4YW1wbGUwWTATBgcqhkjOPQIBBggqhkjOPQMBBwNCAARvW9q+iIJW4DN8c2P1gXaYa4YdPfMHlU16Wx6igQeKAAAkuqWHGk21yEmNa3QDf3IDbOsuTEXEBjKvkJYWrNXyMAoGCCqGSM49BAMCA0gAMEUCIH6G7lHJEVciUL4GZa6B0oHeIOnZtudydgzpgvM/uwuiAiEA10GlnixMiqrBIL3P2fwmj8DfYkqFhYIOJmLbbMy8skU='
const CA = { id: null, common_name: 'Issuing CA', extensions: { basic_constraints: { ca: true, path_length: 0 } } }

// jsdom's File has no arrayBuffer()
const makeFile = (content, name) => {
  const bytes = typeof content === 'string' ? new TextEncoder().encode(content) : content
  const file = new File([bytes], name)
  file.arrayBuffer = async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength)
  return file
}

function open(kind = 'certificate') {
  const onRead = vi.fn()
  const { container } = render(<PrefillFromFile kind={kind} onRead={onRead} />)
  fireEvent.click(screen.getByRole('button', { name: `${P}action` }))
  const choose = (file) => fireEvent.change(container.querySelector('input[type="file"]'), { target: { files: [file] } })
  return { onRead, choose }
}

describe('PrefillFromFile', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.certPrefill.mockResolvedValue({ data: LEAF })
    mocks.caPrefill.mockResolvedValue({ data: CA })
  })

  it('sends the certificate of a PEM that holds its key too, never the key', async () => {
    const { onRead, choose } = open()
    choose(makeFile(`${KEY}\n${CERT}\n`, 'web.pem'))
    await waitFor(() => expect(onRead).toHaveBeenCalledWith(LEAF, { name: 'web.pem', count: 1 }))
    expect(mocks.certPrefill).toHaveBeenCalledWith(`${CERT}\n`)
    expect(JSON.stringify(mocks.certPrefill.mock.calls)).not.toContain('PRIVATE KEY')
  })

  it('refuses a .p12, .pfx or .key file before reading it', async () => {
    const { onRead, choose } = open()
    for (const name of ['bundle.p12', 'bundle.PFX', 'web.key']) {
      const file = makeFile(CERT, name)
      file.arrayBuffer = vi.fn()
      choose(file)
      expect(await screen.findByRole('alert')).toHaveTextContent(`${P}refusedType`)
      expect(file.arrayBuffer).not.toHaveBeenCalled()
    }
    expect(mocks.certPrefill).not.toHaveBeenCalled()
    expect(onRead).not.toHaveBeenCalled()
  })

  it('reads a pasted certificate and says when nothing is found', async () => {
    const { onRead } = open()
    const area = screen.getByLabelText(`${P}paste`)
    fireEvent.change(area, { target: { value: KEY } })
    fireEvent.click(screen.getByRole('button', { name: `${P}read` }))
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}noCertificate`)
    fireEvent.change(area, { target: { value: `${CERT}\n${CERT}` } })
    fireEvent.click(screen.getByRole('button', { name: `${P}read` }))
    await waitFor(() => expect(onRead).toHaveBeenCalledWith(LEAF, { name: `${P}pasted`, count: 2 }))
  })

  it('refuses a CA certificate in the issue form, naming Create CA', async () => {
    mocks.certPrefill.mockResolvedValue({ data: CA })
    const { onRead, choose } = open('certificate')
    choose(makeFile(CERT, 'ca.pem'))
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}isCa`)
    expect(onRead).not.toHaveBeenCalled()
  })

  it('refuses a leaf in Create CA, naming the issue form, and reads a CA certificate there', async () => {
    mocks.caPrefill.mockResolvedValueOnce({ data: LEAF })
    const { onRead, choose } = open('ca')
    choose(makeFile(CERT, 'web.crt'))
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}notCa`)
    expect(onRead).not.toHaveBeenCalled()
    choose(makeFile(Uint8Array.from(atob(DER_B64), (c) => c.charCodeAt(0)), 'ca.der'))
    await waitFor(() => expect(onRead).toHaveBeenCalledWith(CA, { name: 'ca.der', count: 1 }))
    expect(mocks.caPrefill).toHaveBeenLastCalledWith(
      `-----BEGIN CERTIFICATE-----\n${DER_B64.match(/.{1,64}/g).join('\n')}\n-----END CERTIFICATE-----\n`)
    expect(mocks.certPrefill).not.toHaveBeenCalled()
  })

  it('shows the server refusal', async () => {
    mocks.certPrefill.mockRejectedValue(new Error('The file holds no readable certificate'))
    const { choose } = open()
    choose(makeFile(CERT, 'bad.pem'))
    expect(await screen.findByRole('alert')).toHaveTextContent('The file holds no readable certificate')
  })
})
