/**
 * How the import reads a file: PEM text wherever its "-----BEGIN" stands, as OpenSSL does (byte order
 * mark dropped, text around it kept), DER or PKCS#12 when its bytes are one DER value, else nothing.
 * The server reads the files of an archive by the same rule (backend/services/smart_import/file_kind.py):
 * contracts/import_file_kinds.json holds the cases both sides answer.
 */

export const IMPORT_EXTENSIONS = ['.pem', '.crt', '.cer', '.key', '.csr', '.p7b', '.p7c', '.der', '.p12', '.pfx']
// Archives the server opens: only for the forms that send `parts` to the import routes
export const ARCHIVE_EXTENSIONS = ['.zip', '.tar', '.tar.gz', '.tgz']

/** Extension of a file name, lower case, with its dot: `.tar.gz` is one. */
export function fileExtension(name) {
  return /\.tar\.gz$/i.test(name) ? '.tar.gz' : '.' + name.split('.').pop().toLowerCase()
}

// Files and pasted text of one import, as the server bounds its `parts`
export const MAX_IMPORT_PARTS = 1000

// Bytes an editor or a transfer may leave after the DER value: spaces, tabs, line ends, zeros
const PADDING = new Set([0x00, 0x09, 0x0a, 0x0d, 0x20])

// [header length, value length or -1 when indefinite] of the element at pos, null when its length is malformed
function header(bytes, pos) {
  if (pos + 2 > bytes.length) return null
  const first = bytes[pos + 1]
  if (first === 0x80) return [2, -1]
  if (first < 0x80) return [2, first]
  const count = first & 0x7f
  if (count > 4 || pos + 2 + count > bytes.length) return null
  let length = 0
  for (let i = 0; i < count; i++) length = length * 256 + bytes[pos + 2 + i]
  return [2 + count, length]
}

// What a certificate, key, CSR, PKCS#7 or PKCS#12 opens its SEQUENCE with: a version, an OID, a SEQUENCE
const FIRST_TAGS = new Set([0x02, 0x06, 0x30])

// End of the DER (or BER, indefinite length) SEQUENCE that fills the file but for trailing padding, else 0.
// Its content must open on a plausible element and, definite, be whole elements: "0", a length byte
// and blanks is text
function derEnd(bytes) {
  if (bytes[0] !== 0x30) return 0
  const outer = header(bytes, 0)
  if (!outer) return 0
  const [start, length] = outer
  const opening = header(bytes, start)
  if (!opening || !FIRST_TAGS.has(bytes[start])) return 0
  if (length < 0) return opening[1] < 0 || start + opening[0] + opening[1] <= bytes.length ? bytes.length : 0
  const end = start + length
  if (end > bytes.length) return 0
  for (let pos = start; pos < end;) {
    const element = header(bytes, pos)
    if (!element || bytes[pos] === 0x00) return 0
    if (element[1] < 0) break  // BER: an indefinite element is not sized without its content
    pos += element[0] + element[1]
    if (pos > end) return 0
  }
  for (let i = end; i < bytes.length; i++) if (!PADDING.has(bytes[i])) return 0
  return end
}

// A certificate, key, PKCS#7 or PKCS#12 in DER: one SEQUENCE, followed by padding at most
export function looksLikeDer(bytes) {
  return derEnd(bytes) > 0
}

// A ZIP or gzip by its signature, a TAR by the checksum of its first header (it has no signature at its start)
export function looksLikeArchive(bytes) {
  if (bytes[0] === 0x50 && bytes[1] === 0x4b && [0x0304, 0x0506, 0x0708].includes(bytes[2] * 256 + bytes[3])) return true
  if (bytes[0] === 0x1f && bytes[1] === 0x8b) return true
  // A Java key store is no TAR, nor a DER value of that size (long-form length) without the "ustar" mark
  const [first, second] = bytes
  const marked = String.fromCharCode(...bytes.subarray(257, 262)) === 'ustar'
  if (bytes.length < 512 || (first === 0x30 && second >= 0x80 && !marked) || (first === 0xfe && second === 0xed) || (first === 0xce && second === 0xce)) return false
  const field = /^\s*([0-7]+)[\s\0]*$/.exec(String.fromCharCode(...bytes.subarray(148, 156)))
  if (!field) return false
  let sum = 8 * 0x20
  for (let i = 0; i < 512; i++) if (i < 148 || i >= 156) sum += bytes[i]
  return sum === parseInt(field[1], 8)
}

// The file as text: UTF-16 when its byte order mark says so, else UTF-8, an invalid byte replaced
export function decodeText(bytes) {
  const utf16 = bytes[0] === 0xff && bytes[1] === 0xfe ? 'utf-16le' : bytes[0] === 0xfe && bytes[1] === 0xff ? 'utf-16be' : null
  return new TextDecoder(utf16 || 'utf-8').decode(bytes).replace(/^﻿/, '')
}

function toBase64(bytes) {
  // Spread by blocks: one call over the whole file passes the engine's argument limit
  let binary = ''
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  }
  return btoa(binary)
}

/**
 * { type: 'text', data } for PEM or base64 text, { type: 'binary', data: base64 } for DER or PKCS#12, null
 * otherwise. An archive is { type: 'archive', data: base64 } for a form that takes them, else null.
 */
export async function readImportFile(file, { archives = false } = {}) {
  const bytes = new Uint8Array(await file.arrayBuffer())
  const end = derEnd(bytes)
  if (end) return { type: 'binary', data: toBase64(bytes.subarray(0, end)) }
  if (looksLikeArchive(bytes)) return archives ? { type: 'archive', data: toBase64(bytes) } : null
  const text = decodeText(bytes)
  if (text.includes('-----BEGIN')) return { type: 'text', data: text }
  // DER saved as base64 without a header, which the server decodes
  const bare = text.replace(/\s+/g, '')
  if (bare.length >= 20 && bare.length % 4 === 0 && /^[A-Za-z0-9+/]+={0,2}$/.test(bare)) return { type: 'text', data: bare }
  return null
}
