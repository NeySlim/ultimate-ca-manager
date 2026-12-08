/**
 * Prefill from a file (#474): what of a chosen or pasted certificate file goes to the server. Only
 * CERTIFICATE blocks are ever sent, the first one alone; a key in the same PEM stays here, and a
 * .p12, .pfx or .key file is refused before it is read.
 */
const REFUSED = /\.(p12|pfx|key)$/i
const BLOCK = /-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\s]+?-----END CERTIFICATE-----/g
// What the form reads of a file; the server reads at most 256 KB of the one block sent
export const MAX_FILE_BYTES = 4 * 1024 * 1024

/** True for a file name whose type holds a private key (PKCS#12, key file). */
export const refusedFileName = (name) => REFUSED.test(String(name || ''))

function base64Lines(bytes) {
  let binary = ''
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(binary).match(/.{1,64}/g).join('\n')
}

/**
 * `{ pem, count }`: the first CERTIFICATE block of *text* (or of *bytes*, PEM or DER) and how many
 * the input holds; `{ error }` (`noCertificate`, `tooLarge`) otherwise.
 */
export function readCertificateInput({ bytes = null, text = null } = {}) {
  if (bytes && bytes.length > MAX_FILE_BYTES) return { error: 'tooLarge' }
  const source = text ?? (bytes ? new TextDecoder('utf-8', { fatal: false }).decode(bytes) : '')
  if (source.includes('-----BEGIN')) {
    const blocks = source.match(BLOCK) || []
    return blocks.length ? { pem: `${blocks[0]}\n`, count: blocks.length } : { error: 'noCertificate' }
  }
  // A DER certificate is one SEQUENCE: wrapped as it is, the server says whether it reads
  if (text === null && bytes?.length && bytes[0] === 0x30) {
    return { pem: `-----BEGIN CERTIFICATE-----\n${base64Lines(bytes)}\n-----END CERTIFICATE-----\n`, count: 1 }
  }
  return { error: 'noCertificate' }
}
