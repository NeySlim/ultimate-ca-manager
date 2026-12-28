/** The CRL reason codes an operator may give (RFC 5280 §5.3.1), unspecified first; removeFromCRL is not one. */
export const REVOCATION_REASONS = [
  'unspecified',
  'keyCompromise',
  'cACompromise',
  'affiliationChanged',
  'superseded',
  'cessationOfOperation',
  'certificateHold',
  'privilegeWithdrawn',
  'aACompromise',
]

// The key of what is revoked for one of these is refused from then on (services/compromised_keys.py)
export const COMPROMISES = ['keyCompromise', 'cACompromise']

// BR 7.2.2: what a CA in the CA/Browser Forum mode publishes (services/cabf/revocation.py)
export const CABF_SUBSCRIBER_REASONS = ['keyCompromise', 'affiliationChanged', 'superseded', 'cessationOfOperation',
  'privilegeWithdrawn']

// The reason a CA deleted with what it issued revokes for by default (services/ca/tree_deletion.py)
export const TREE_DELETION_REASON = 'cessationOfOperation'

// The reason the certificates of a removed ACME device are revoked for, when asked
export const DEVICE_REMOVAL_REASON = 'cessationOfOperation'

/**
 * The reasons offered for a revocation by *issuer*: all of them outside the mode; in it, no
 * certificateHold, a subscriber's reasons or none (unspecified), and for a CA certificate a reason
 * always, cACompromise when a root lists it.
 */
export function reasonsFor(issuer, { caCertificate = false, allowHold = true } = {}) {
  if (!issuer?.cabf_mode) return REVOCATION_REASONS.filter((r) => allowHold || r !== 'certificateHold')
  if (!caCertificate) return ['unspecified', ...CABF_SUBSCRIBER_REASONS]
  return issuer.is_root ? ['keyCompromise', 'cACompromise', ...CABF_SUBSCRIBER_REASONS.slice(1)] : CABF_SUBSCRIBER_REASONS
}
