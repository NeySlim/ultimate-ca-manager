/** The chain entries the SSL Checker and the Certificate Decoder return (pem, is_ca, on_path, self_signed). */

// The CAs on the issuance path after the certificate, as the server flagged them by exact name
// equality (on_path); a non-CA stops it, and whatever else was given stays out of the bundle
export const issuancePath = (chain) => {
  const path = []
  for (const c of chain || []) {
    if (!c.on_path || !c.is_ca) break
    path.push(c)
    if (c.self_signed) break
  }
  return path
}
export const certName = (c) => c.subject?.commonName || c.subject?.organizationName || c.serial_number

// A bundle (RFC 8446 §4.4.2): the certificate, then the CAs of its issuance path; the
// self-signed root is left out, the peer already holds its trust anchors
export const pemBundle = (leaf, path, includeChain) =>
  [leaf, ...(includeChain ? path.filter((c) => !c.self_signed) : [])].map((c) => c.pem).join('')
