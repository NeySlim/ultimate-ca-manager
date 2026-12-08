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

/** `{ tag, start, end }` of the DER element at *at* (content from start to end), or null when cut off. */
function derElement(bytes, at, limit) {
  if (at + 2 > limit) return null
  let length = bytes[at + 1]
  let start = at + 2
  if (length & 0x80) {
    const size = length & 0x7f
    if (size < 1 || size > 4 || start + size > limit) return null
    length = 0
    for (let i = 0; i < size; i += 1) length = length * 256 + bytes[start + i]
    start += size
  }
  return start + length > limit ? null : { tag: bytes[at], start, end: start + length }
}

/**
 * Whether *bytes* has the shape of an X.509 Certificate: SEQUENCE { tbsCertificate, signatureAlgorithm,
 * signatureValue } filling the file, tbs = [version] serial and five SEQUENCEs. Keys, PKCS#12 and requests fail.
 */
export function isDerCertificate(bytes) {
  const outer = derElement(bytes, 0, bytes.length)
  if (!outer || outer.tag !== 0x30 || outer.end !== bytes.length) return false
  const tbs = derElement(bytes, outer.start, outer.end)
  const algorithm = tbs && tbs.tag === 0x30 && derElement(bytes, tbs.end, outer.end)
  const signature = algorithm && algorithm.tag === 0x30 && derElement(bytes, algorithm.end, outer.end)
  if (!signature || signature.tag !== 0x03 || signature.end !== outer.end) return false
  const tags = []
  for (let at = tbs.start; at < tbs.end;) {
    const field = derElement(bytes, at, tbs.end)
    if (!field) return false
    tags.push(field.tag)
    at = field.end
  }
  if (tags[0] === 0xa0) tags.shift()
  return tags.length >= 6 && tags[0] === 0x02 && tags.slice(1, 6).every((tag) => tag === 0x30)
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
  // Only a DER file shaped as a Certificate is wrapped and sent; a DER key or PKCS#12 stays here
  if (text === null && bytes?.length && isDerCertificate(bytes)) {
    return { pem: `-----BEGIN CERTIFICATE-----\n${base64Lines(bytes)}\n-----END CERTIFICATE-----\n`, count: 1 }
  }
  return { error: 'noCertificate' }
}
