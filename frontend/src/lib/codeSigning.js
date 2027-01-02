/** What the screens of code signing share: the certificates that may sign, the words of a refusal, the links. */
import { leafPem, pemToDer } from './pem'
import { extractCN } from './utils'

// The names of the API that several screens read, in this one place
/** The field of a profile: true signs with a timestamp, false without. */
export const TIMESTAMP = 'timestamp'
/** What names a key for good, in a profile as in a line of the journal; the `key` filter takes it. */
export const keyRef = (row) => row.key_reference
/** A line whose signature may have been made without being returned: never counted as signed. */
export const MAYBE = 'pending'

// codeSigning, 1.3.6.1.5.5.7.3.3, as its DER bytes
const CODE_SIGNING_OID = [0x06, 0x08, 0x2b, 0x06, 0x01, 0x05, 0x05, 0x07, 0x03, 0x03]

/** Whether the certificate carries the codeSigning usage: the list of certificates does not say it. */
export function hasCodeSigningUsage(cert) {
  const pem = leafPem(cert?.pem)
  if (!pem) return false
  let der
  try { der = pemToDer(pem) } catch { return false }
  for (let i = der.indexOf(CODE_SIGNING_OID[0]); i !== -1; i = der.indexOf(CODE_SIGNING_OID[0], i + 1)) {
    if (CODE_SIGNING_OID.every((byte, k) => der[i + k] === byte)) return true
  }
  return false
}

// RSA 2048 to 4096 and the NIST curves, in the spelling of the API (`key_type`): "RSA 3072", "EC secp256r1"
const signingKey = (type = '') => {
  const rsa = /^RSA (\d+)$/.exec(type)
  return rsa ? rsa[1] >= 2048 && rsa[1] <= 4096 : /^EC secp(256|384|521)r1$/.test(type)
}

/** A certificate worth offering to a profile; the server has the last word. */
export const maySignCode = (cert) => !cert.revoked && !cert.archived && cert.has_private_key !== false
  && signingKey(cert.key_type || undefined) && hasCodeSigningUsage(cert)

/** Opens the issue form on what Authenticode asks: the code signing usage, RSA 3072 as that form writes it. */
export const ISSUE_STATE = { prefill: { cert_type: 'code_signing', key_type: 'rsa', key_size: '3072' }, source: 'rekey' }

// The refusals of a certificate the interface has words for (services/code_signing/signer.py)
export const CERTIFICATE_REASONS = ['not_found', 'revoked', 'unreadable', 'key', 'validity', 'usage', 'key_algorithm', 'fips',
  'issuer', 'issuer_revoked', 'https_certificate']
export const WARNING_CODES = ['key_exported', 'key_deployed', 'key_imported', 'rsa_2048', 'timestamp_unavailable', 'no_timestamp']

/** Why this certificate cannot sign, in the interface's language; an unknown code keeps the server's words. */
export const certificateReason = (t, { reason, message } = {}) => (CERTIFICATE_REASONS.includes(reason)
  ? t(`codeSigning.reasons.${reason}`) : message || t('codeSigning.cannotSign'))

export const warningText = (t, { code, message }) => (WARNING_CODES.includes(code) ? t(`codeSigning.warnings.${code}`) : message)

/** active, disabled or blocked, with why it signs nothing (null when it does). */
export function profileState(profile, t) {
  const problem = profile.certificate?.problem
  const timestamp = (profile.warnings || []).find((w) => w.code === 'timestamp_unavailable')
  const why = problem ? certificateReason(t, problem) : timestamp ? warningText(t, timestamp) : null
  if (!profile.enabled) return { state: 'disabled', why }
  return { state: why ? 'blocked' : 'active', why }
}

export const certificateName = ({ certificate, certificate_refid: refid }) => certificate?.name || extractCN(certificate?.subject) || refid
export const fileTypesText = (kinds, t) => kinds.map((k) => t(`codeSigning.fileTypes.${k}`)).join(', ')
export const digestName = (d) => String(d).toUpperCase().replace(/^SHA(\d)/, 'SHA-$1')

/** The address of the journal under these filters. */
export const signaturesPath = (filters) => `/code-signing?${new URLSearchParams({ tab: 'signatures', ...filters })}`
export const profilePath = (id) => `/code-signing?item=${id}`

/** « 3 files signed, 1 maybe »: what was returned, then what may have been; « 1 file maybe signed » when nothing was. */
export const filesText = (t, { signed, maybe }) => (!signed && maybe > 0 ? t('codeSigning.maybeSignedFiles', { count: maybe }) : [t('codeSigning.signedFiles', { count: signed }), maybe > 0 && t('codeSigning.maybeFiles', { count: maybe })].filter(Boolean).join(', '))

const shellQuoted = (text) => text.replace(/'/g, `'\\''`)

/**
 * The step of a CI, as the administration guide gives it, for this instance and this profile. The key is never in it.
 * Plain sh, and the options of base64 that GNU, BusyBox (`-d` only) and every macOS (no `-w`; `-d` was debug) share.
 * The files of an earlier run go first: osslsigncode overwrites none, and an old request would sign the
 * digest of another file. A refusal of UCM is printed in its own words, and no signed file is written.
 */
export function ciStep({ origin, profile, algorithm = 'sha256', fileType = 'pe' }) {
  const ext = fileType === 'msi' ? 'msi' : 'exe'
  return `set -e
rm -f setup.req setup.p7 setup-signed.${ext}
osslsigncode extract-data -h ${algorithm} -in setup.${ext} -out setup.req
base64 < setup.req | tr -d '\\n' | jq -R '{profile: ${shellQuoted(JSON.stringify(profile))}, request: ., file_name: "setup.${ext}"}' |
  curl -sS -H "X-API-Key: $UCM_KEY" -H 'Content-Type: application/json' -d @- \\
    ${origin}/api/v2/code-signing/sign | jq -r '.data.signature // error(.message)' |
  { base64 --decode 2>/dev/null || base64 -d; } > setup.p7
osslsigncode attach-signature -h ${algorithm} -sigin setup.p7 -in setup.${ext} -out setup-signed.${ext}`
}
