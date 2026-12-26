/**
 * The key usage a certificate gets when the request names none, as the server settles it (backend
 * utils/cert_profiles.py, then utils/leaf_key_usage.py): the template's bits, else the type's, cut to
 * what the key can do (RFC 3279 §2.3.1, RFC 5480 §3, RFC 8410 §5, RFC 9881 §5).
 */
import { LEAF_KEY_USAGES, leafKeyUsages } from '../../../lib/keyUsages'

const SIGN = 'digitalSignature'
const PROFILE = {
  server: [SIGN, 'keyEncipherment'], combined: [SIGN, 'keyEncipherment'], email: [SIGN, 'nonRepudiation', 'keyEncipherment'],
}
const TRANSPORT = ['keyEncipherment', 'dataEncipherment']
const AGREEMENT = ['keyAgreement', 'encipherOnly', 'decipherOnly']
// encipherOnly and decipherOnly are never taken from a template
const FROM_TEMPLATE = new Map([...LEAF_KEY_USAGES, 'contentCommitment'].filter((n) => !/cipherOnly$/.test(n)).map((n) => [n.toLowerCase(), n]))

/** `family`: 'RSA', 'EC' or a signature-only key; unknown ('' or undefined), nothing is said. `email`: the certificate carries emailProtection. */
export function appliedKeyUsages({ templateUsages, certType, family, email = false }) {
  if (!family) return []
  const own = leafKeyUsages((Array.isArray(templateUsages) ? templateUsages : []).map((n) => FROM_TEMPLATE.get(String(n).toLowerCase())))
  const asked = own.length ? own : PROFILE[certType] || [SIGN]
  const kept = new Set(asked.filter((n) => (family === 'RSA' ? !AGREEMENT.includes(n) : !TRANSPORT.includes(n) && (family === 'EC' || !AGREEMENT.includes(n)))))
  // S/MIME on an EC key encrypts through keyAgreement (RFC 5753 §3.1)
  if (family === 'EC' && email && asked.some((n) => TRANSPORT.includes(n))) kept.add('keyAgreement')
  if (kept.size === 0) kept.add(SIGN)
  return LEAF_KEY_USAGES.filter((n) => kept.has(n))
}
