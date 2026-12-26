/**
 * What a revocation changes for the clients that trust *cert*, in one word the dialog translates.
 * The detail carries the server's answer (revocation_published, ocsp_answers_revocation); a list row
 * does not, and is judged on its CA. issuer: the issuing CA, null when it cannot be read.
 */
export function revocationEffect(cert, issuer, reason) {
  if (cert.source === 'msca') return 'microsoft'
  // ACME has no hold (RFC 8555 §7.6)
  if (cert.source === 'acme_client') return reason === 'certificateHold' ? 'acmeHold' : 'acme'
  const signed = cert.ocsp_answers_revocation ?? signsFor(cert, issuer)
  const crl = issuer?.cdp_enabled !== false
  const ocsp = issuer?.ocsp_enabled !== false
  // RFC 9608: no CRL ever lists a noRevAvail certificate
  if (cert.no_rev_avail) return signed === false || !ocsp ? 'shortLocal' : 'shortOcsp'
  if (signed == null && cert.revocation_published == null) return 'unsure'
  if (!signed) return cert.revocation_published ? 'crl' : 'local'
  if (issuer?.offline) return 'offline'
  if (crl) return ocsp ? 'published' : 'crl'
  return ocsp ? 'ocsp' : 'local'
}

// true, false, or undefined when the CA does not tell (a delegated responder may answer for it)
function signsFor(cert, issuer) {
  if (cert.caref === null) return false
  return issuer?.has_private_key || issuer?.offline ? true : undefined
}

/** [{ effect, count }] of a selection, the largest group first; cas: Map of CA by refid. */
export function effectsOf(certs, cas, reason) {
  const counts = new Map()
  for (const cert of certs) {
    const effect = revocationEffect(cert, cas.get(cert.caref) || null, reason)
    counts.set(effect, (counts.get(effect) || 0) + 1)
  }
  return [...counts].map(([effect, count]) => ({ effect, count })).sort((a, b) => b.count - a.count)
}
