/** A file is DER when its bytes are one SEQUENCE that fills it and opens on a plausible first element,
 * else read as text without its byte order mark. */
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { ARCHIVE_EXTENSIONS, IMPORT_EXTENSIONS, decodeText, fileExtension, looksLikeDer, readImportFile } from '../importFile'

const bytes = (...b) => new Uint8Array(b)
// SEQUENCE { INTEGER 0 }: the smallest value that opens as a key, a PKCS#12 or a certificate would
const SEQ = [0x30, 0x03, 0x02, 0x01, 0x00]

describe('looksLikeDer', () => {
  it('takes a SEQUENCE whose length, short or long, fills the file', () => {
    expect(looksLikeDer(bytes(...SEQ))).toBe(true)
    expect(looksLikeDer(new Uint8Array([0x30, 0x81, 0x80, 0x02, 0x7e, ...new Array(0x7e).fill(0)]))).toBe(true)
    expect(looksLikeDer(bytes(0x30, 0x06, 0x06, 0x01, 0x2a, 0xa0, 0x01, 0x00))).toBe(true)  // PKCS#7 ContentInfo
    expect(looksLikeDer(bytes(0x30, 0x80, 0x02, 0x01, 0x03, 0x00, 0x00))).toBe(true)  // BER, indefinite length
    expect(looksLikeDer(bytes(0x30, 0x07, 0x30, 0x80, 0x02, 0x01, 0x00, 0x00, 0x00))).toBe(true)  // BER inside DER
  })

  it('refuses another tag, a length that does not fill the file and text', () => {
    expect(looksLikeDer(bytes(0x31, 0x03, 0x02, 0x01, 0x00))).toBe(false)
    expect(looksLikeDer(bytes(0x30, 0x04, 0x02, 0x01, 0x00))).toBe(false)
    expect(looksLikeDer(bytes(...SEQ, 0x41))).toBe(false)
    expect(looksLikeDer(bytes(...SEQ, 0x0a, 0x41))).toBe(false)
    expect(looksLikeDer(bytes(0x30, 0x85, 0, 0, 0, 0, 1, 0))).toBe(false)
    expect(looksLikeDer(new TextEncoder().encode('0 is not a SEQUENCE'))).toBe(false)
  })

  it('refuses text that opens with "0", a length byte and blanks', async () => {
    const text = (t) => new TextEncoder().encode(t)
    expect(looksLikeDer(text('0\t\t\t\t\t\t\t\t\t\t'))).toBe(false)
    expect(looksLikeDer(text('0\n' + ' '.repeat(10)))).toBe(false)
    expect(looksLikeDer(text('0\r\n\r\n\r\n\r\n\r\n\r\n\r\n\n'))).toBe(false)
    expect(looksLikeDer(bytes(0x30, 0x01, 0x05))).toBe(false)  // content that is no element
    expect(looksLikeDer(bytes(0x30, 0x04, 0x02, 0x01, 0x00, 0x00))).toBe(false)  // an end-of-contents in DER
    expect(looksLikeDer(bytes(0x30, 0x04, 0x02, 0x03, 0x00, 0x00))).toBe(false)  // an element past the end
    expect(looksLikeDer(bytes(0x30, 0x80, 0x20, 0x20, 0x00, 0x00))).toBe(false)
    const fileOf = (b) => ({ arrayBuffer: async () => b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) })
    expect(await readImportFile(fileOf(text('0\n' + ' '.repeat(10))))).toBeNull()
  })
})

describe('DER followed by blanks', () => {
  const fileOf = (b) => ({ arrayBuffer: async () => b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) })

  it('takes a SEQUENCE followed by spaces, line ends or zero bytes, and sends the SEQUENCE alone', async () => {
    expect(looksLikeDer(bytes(...SEQ, 0x0a))).toBe(true)
    expect(looksLikeDer(bytes(...SEQ, 0x0d, 0x0a, 0x20, 0x09))).toBe(true)
    expect(looksLikeDer(bytes(...SEQ, 0x00, 0x00))).toBe(true)
    expect(await readImportFile(fileOf(bytes(...SEQ, 0x0d, 0x0a, 0x00)))).toEqual({ type: 'binary', data: btoa(String.fromCharCode(...SEQ)) })
  })
})

describe('decodeText', () => {
  it('drops the byte order mark of UTF-8 and UTF-16', () => {
    expect(decodeText(bytes(0xef, 0xbb, 0xbf, 0x41))).toBe('A')
    expect(decodeText(bytes(0xff, 0xfe, 0x41, 0x00))).toBe('A')
    expect(decodeText(bytes(0xfe, 0xff, 0x00, 0x41))).toBe('A')
  })
})

const KINDS = JSON.parse(readFileSync(join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', '..', 'contracts', 'import_file_kinds.json'), 'utf8'))

describe('the rule shared with the server (contracts/import_file_kinds.json)', () => {
  const fileOf = (base64) => {
    const b = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0))
    return { arrayBuffer: async () => b.buffer }
  }

  it('takes the same extensions', () => {
    expect(IMPORT_EXTENSIONS).toEqual(KINDS.extensions)
    expect(ARCHIVE_EXTENSIONS).toEqual(KINDS.archive_extensions)
  })

  it.each(KINDS.cases.map((c) => [c.case, c]))('%s', async (_name, c) => {
    const read = await readImportFile(fileOf(c.base64), { archives: true })
    const data = c.kind === 'archive' ? c.base64 : c.data
    expect(read).toEqual(c.kind ? { type: c.kind, data } : null)
    // A form of a single certificate takes no archive, not even one whose PEM is readable in its bytes
    if (c.kind === 'archive') expect(await readImportFile(fileOf(c.base64))).toBeNull()
  })

  it('reads .tar.gz as one extension', () => {
    expect(['a.TAR.GZ', 'a.b.tgz', 'a.pem.gz', 'x.Pem'].map(fileExtension)).toEqual(['.tar.gz', '.tgz', '.gz', '.pem'])
  })
})
