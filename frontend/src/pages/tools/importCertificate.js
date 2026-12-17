/**
 * The import of a certificate a tool read (#480), shared by one panel and a whole host list: the
 * usual routes, the certificate alone (never its key nor a replacement of a stored one), the CAs
 * of its issuance path to the trust store, the root included.
 */
import { certificatesService, truststoreService } from '../../services'
import { certName } from './chain'

// A refusal in the page language: its code when the answer carries a known one, else a label
// for its status followed by the server's own text. Only the already_stored code reads as such:
// a 409 also answers several matching records or a CA changed during the import
const REFUSAL_CODES = {
  cross_certificate_detected: 'tools.importRefusedCrossCertificate',
  later_certificate_held: 'cas.laterCertificateHeld',
}
const LABELLED_CODES = { already_stored: 'tools.importRefusedConflict' }
const REFUSAL_STATUSES = { 403: 'tools.importRefusedForbidden' }
export const refusalText = (t, error) => {
  const code = error?.data?.details?.code
  const coded = REFUSAL_CODES[code]
  if (coded) return t(coded)
  const detail = error?.data?.detail || error?.message
  const label = t(LABELLED_CODES[code] || REFUSAL_STATUSES[error?.status] || 'tools.importRefused')
  return detail ? `${label}: ${detail}` : label
}
export const isAlreadyStored = (error) => error?.data?.details?.code === 'already_stored'

// The certificate import stores a CA certificate among the CAs, which asks write:cas too
export const importTarget = (leaf) => (leaf.is_ca ? 'cas' : 'certificates')
export const mayImportLeaf = (leaf, hasPermission) => hasPermission('write:certificates') && (!leaf.is_ca || hasPermission('write:cas'))

export const importLeaf = (leaf) => () => {
  const form = new FormData()
  form.append('pem_content', leaf.pem)
  form.append('name', certName(leaf))
  form.append('import_key', 'false')
  form.append('update_existing', 'false')
  return certificatesService.import(form)
}
export const trustCa = (c) => () => truststoreService.add({
  name: certName(c), certificate_pem: c.pem, purpose: c.self_signed ? 'root_ca' : 'intermediate_ca',
})

/**
 * One send: { ok } or { ok: false, already, message }. With `wait(seconds)` (false once stopped),
 * a 429 waits the time the server gives (1 s without one) and sends again; stopped, { stopped }.
 */
export async function sendCertificate(call, t, wait) {
  for (;;) {
    try {
      await call()
      return { ok: true }
    } catch (error) {
      if (wait && error?.status === 429) {
        if (await wait(Number.isFinite(error.retryAfter) ? error.retryAfter : 1)) continue
        return { ok: false, stopped: true }
      }
      return { ok: false, already: isAlreadyStored(error), message: refusalText(t, error) }
    }
  }
}
