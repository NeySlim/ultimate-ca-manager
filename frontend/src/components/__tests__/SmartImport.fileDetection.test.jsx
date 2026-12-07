/**
 * A file is read as OpenSSL reads it (#482): PEM wherever its header stands (byte order mark, blank
 * line or text before it), DER and PKCS#12 by their bytes, anything else refused by name; each file
 * is sent as its own named part, and what the server could not read is shown.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn() }))
const post = vi.hoisted(() => vi.fn())
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, values) => (values?.name ? `${key}:${values.name}` : key) }),
  initReactI18next: { type: '3rdParty', init: () => {} },
  Trans: ({ children }) => children,
}))
vi.mock('../../contexts/NotificationContext', () => ({ useNotification: () => notify }))
vi.mock('../../services', () => ({ apiClient: { post } }))

import { SmartImportModal } from '../SmartImport'

const PEM = '-----BEGIN CERTIFICATE-----\nMIIBAAAA\n-----END CERTIFICATE-----\n'
const fileOf = (bytes, name) => {
  const f = new File([bytes], name)
  f.arrayBuffer = async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength)
  return f
}
const utf8 = (text) => new TextEncoder().encode(text)
const concat = (...chunks) => {
  const out = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0))
  chunks.reduce((at, c) => { out.set(c, at); return at + c.length }, 0)
  return out
}
// A DER SEQUENCE of 300 bytes of content, one INTEGER, lengths in the long form
const DER = concat(new Uint8Array([0x30, 0x82, 0x01, 0x2c, 0x02, 0x82, 0x01, 0x28]), new Uint8Array(296).fill(0x05))
const b64 = (bytes) => btoa(String.fromCharCode(...bytes))

async function drop(...files) {
  render(<SmartImportModal isOpen onClose={vi.fn()} />)
  const dialog = screen.getByTestId('smart-import-dialog')
  fireEvent.drop(dialog.querySelector('.drop-zone').closest('.field'), { dataTransfer: { types: ['Files'], files } })
  return dialog
}

async function analyzedParts(dialog, names) {
  for (const name of names) await within(dialog).findByText(name)
  fireEvent.click(within(dialog).getByRole('button', { name: 'import.analyze' }))
  await waitFor(() => expect(post).toHaveBeenCalledWith('/import/analyze', expect.anything()))
  return post.mock.calls.find(([url]) => url === '/import/analyze')[1].parts
}

describe('SmartImport file detection', () => {
  beforeEach(() => {
    post.mockReset()
    notify.showError.mockReset()
    post.mockResolvedValue({ data: { objects: [], chains: [], matching: {}, validation: { errors: [], warnings: [], infos: [] } } })
  })

  it('sends as text a PEM after a byte order mark, a blank line or a line of text', async () => {
    const dialog = await drop(
      fileOf(concat(new Uint8Array([0xef, 0xbb, 0xbf]), utf8(PEM)), 'bom.pem'),
      fileOf(utf8(`\n\n  ${PEM}`), 'blank.crt'),
      fileOf(utf8(`subject=CN=Root P-521\nissuer=CN=Root P-521\n${PEM}`), 'text.cer'),
    )
    const parts = await analyzedParts(dialog, ['bom.pem', 'blank.crt', 'text.cer'])
    expect(parts).toEqual([
      { name: 'bom.pem', content: PEM },
      { name: 'blank.crt', content: `\n\n  ${PEM}` },
      { name: 'text.cer', content: `subject=CN=Root P-521\nissuer=CN=Root P-521\n${PEM}` },
    ])
    expect(notify.showError).not.toHaveBeenCalled()
  })

  it('reads a UTF-16 file and a stray invalid byte without failing', async () => {
    const utf16 = concat(new Uint8Array([0xff, 0xfe]), new Uint8Array([...PEM].flatMap((c) => [c.charCodeAt(0), 0])))
    const latin1 = concat(utf8('Bag Attributes: caf'), new Uint8Array([0xe9]), utf8(`\n${PEM}`))
    const parts = await analyzedParts(await drop(fileOf(utf16, 'ps.pem'), fileOf(latin1, 'bag.pem')), ['ps.pem', 'bag.pem'])
    expect(parts[0]).toEqual({ name: 'ps.pem', content: PEM })
    expect(parts[1].content).toBe(`Bag Attributes: caf�\n${PEM}`)
  })

  it('sends DER and PKCS#12 files as binary, as before', async () => {
    const parts = await analyzedParts(await drop(fileOf(DER, 'root.cer'), fileOf(DER, 'bundle.p12')), ['root.cer', 'bundle.p12'])
    expect(parts).toEqual([
      { name: 'root.cer', content: `-----BEGIN BINARY DATA-----\n${b64(DER)}\n-----END BINARY DATA-----` },
      { name: 'bundle.p12', content: `-----BEGIN PKCS12-----\n${b64(DER)}\n-----END PKCS12-----` },
    ])
  })

  it('names the pasted text apart from the files', async () => {
    render(<SmartImportModal isOpen onClose={vi.fn()} />)
    const dialog = screen.getByTestId('smart-import-dialog')
    fireEvent.change(within(dialog).getByPlaceholderText('import.pastePemPlaceholder'), { target: { value: `  note\n${PEM}  ` } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'import.analyze' }))
    await waitFor(() => expect(post).toHaveBeenCalled())
    expect(post.mock.calls[0][1].parts).toEqual([{ name: null, content: `note\n${PEM}`.trim() }])
  })

  it('refuses by name a file that is neither PEM nor DER, and does not send it', async () => {
    const dialog = await drop(fileOf(new Uint8Array([0x30, 0x82, 0x10, 0x00, 0x01, 0xfe, 0x00]), 'junk.crt'), fileOf(utf8('just a note'), 'note.pem'))
    await waitFor(() => expect(notify.showError).toHaveBeenCalledTimes(2))
    expect(notify.showError).toHaveBeenCalledWith('import.notRecognized:junk.crt')
    expect(notify.showError).toHaveBeenCalledWith('import.notRecognized:note.pem')
    expect(within(dialog).queryByText('junk.crt')).toBeNull()
    expect(within(dialog).getByRole('button', { name: 'import.analyze' })).toBeDisabled()
  })

  it('shows what the server could not read', async () => {
    post.mockResolvedValue({ data: { objects: [], chains: [], matching: {}, validation: {
      errors: ['root.cer could not be read: not a certificate, private key, CSR, PKCS#7 or PKCS#12'], warnings: [], infos: [] } } })
    const dialog = await drop(fileOf(DER, 'root.cer'))
    await analyzedParts(dialog, ['root.cer'])
    expect(await within(dialog).findByText('root.cer could not be read: not a certificate, private key, CSR, PKCS#7 or PKCS#12')).toBeTruthy()
  })

  it('sends up to 1000 parts, and refuses more before sending, in words the user reads', async () => {
    const files = Array.from({ length: 1000 }, (_, i) => fileOf(utf8(PEM), `${i}.pem`))
    const dialog = await drop(...files)
    await within(dialog).findByText('999.pem')
    fireEvent.change(within(dialog).getByPlaceholderText('import.pastePemPlaceholder'), { target: { value: PEM } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'import.analyze' }))
    await waitFor(() => expect(notify.showError).toHaveBeenCalledWith('import.tooManyFiles'))
    expect(post).not.toHaveBeenCalled()
    fireEvent.change(within(dialog).getByPlaceholderText('import.pastePemPlaceholder'), { target: { value: '' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'import.analyze' }))
    await waitFor(() => expect(post).toHaveBeenCalled())
    expect(post.mock.calls[0][1].parts).toHaveLength(1000)
  }, 30000)
})
