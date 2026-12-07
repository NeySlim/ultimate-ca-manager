/**
 * How the import reads a file: PEM text wherever its "-----BEGIN" stands, as OpenSSL does (byte order
 * mark dropped, text around it kept), DER or PKCS#12 when its bytes are one DER value, else nothing.
 */

// Files and pasted text of one import, as the server bounds its `parts`
export const MAX_IMPORT_PARTS = 1000

// A DER (or BER, indefinite length) SEQUENCE that fills the file: a certificate, key, PKCS#7 or PKCS#12
export function looksLikeDer(bytes) {
  if (bytes.length < 2 || bytes[0] !== 0x30) return false
  const first = bytes[1]
  if (first === 0x80) return true
  if (first < 0x80) return 2 + first === bytes.length
  const count = first & 0x7f
  if (count > 4 || bytes.length < 2 + count) return false
  let length = 0
  for (let i = 0; i < count; i++) length = length * 256 + bytes[2 + i]
  return 2 + count + length === bytes.length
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

/** { type: 'text', data } for PEM or base64 text, { type: 'binary', data: base64 } for DER or PKCS#12, null otherwise. */
export async function readImportFile(file) {
  const bytes = new Uint8Array(await file.arrayBuffer())
  if (looksLikeDer(bytes)) return { type: 'binary', data: toBase64(bytes) }
  const text = decodeText(bytes)
  if (text.includes('-----BEGIN')) return { type: 'text', data: text }
  // DER saved as base64 without a header, which the server decodes
  const bare = text.replace(/\s+/g, '')
  if (bare.length >= 20 && bare.length % 4 === 0 && /^[A-Za-z0-9+/]+={0,2}$/.test(bare)) return { type: 'text', data: bare }
  return null
}
