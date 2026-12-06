/**
 * Key usage bits an end-entity certificate may request (#474): RFC 5280 §4.2.1.3, in its order.
 * keyCertSign and cRLSign are CA bits, never requested for a certificate.
 */
export const LEAF_KEY_USAGES = ['digitalSignature', 'nonRepudiation', 'keyEncipherment', 'dataEncipherment',
  'keyAgreement', 'encipherOnly', 'decipherOnly']

export const CA_KEY_USAGES = ['keyCertSign', 'cRLSign']

// contentCommitment is the newer name of nonRepudiation (X.509 2005)
const CANONICAL = { contentCommitment: 'nonRepudiation' }

/** The leaf bits of *names* in RFC order, contentCommitment read as nonRepudiation; others are left out. */
export function leafKeyUsages(names) {
  const wanted = new Set((Array.isArray(names) ? names : []).map((n) => CANONICAL[n] || n))
  return LEAF_KEY_USAGES.filter((n) => wanted.has(n))
}
