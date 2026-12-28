import { causeOf, publicationWarning } from './revocationPublication'

// ACME has no hold: a hold is local by design, never a CA left to be told
const HOLD_REASONS = new Set(['certificateHold', 'removeFromCRL'])
const isHoldReason = (reason) => HOLD_REASONS.has(reason)

// A revocation the issuing CA (ACME or Microsoft CA) was not told of stays local:
// the server says so in `meta`, and its message is the warning to show. One no CRL or OCSP
// answer carries yet says what stops it.
export function localOnlyRevocationWarning(res, t) {
  const meta = res?.meta || {}
  if (!meta.acme_local_only && !meta.related_acme_local_only && !meta.msca_local_only) {
    return publicationWarning(res?.data?.revocation_publication, t)
  }
  return res?.message || t('revocation.revokedLocallyOnly')
}

// A deleted user's mTLS certificate the CA could not revoke stays valid: the server's
// message names it, with any CA-not-told note, so it is the one warning to show
export function deletedUserWarning(res, t) {
  if (res?.data?.unrevoked_certificates?.length) return res.message
  return localOnlyRevocationWarning(res, t)
}

// A bulk revocation lists in `data` the certificates whose issuing CA was not told
export function bulkLocalOnlyRevocationWarning(data, t, reason) {
  const acme = isHoldReason(reason) ? [] : (data?.acme_local_only || [])
  const ids = [...new Set([...acme, ...(data?.msca_local_only || [])])]
  if (!ids.length) return null
  return t('revocation.bulkRevokedLocallyOnly', { count: ids.length, ids: ids.map(id => `#${id}`).join(', ') })
}

// The certificates of a bulk revocation no client learns of yet, one line per cause: it names no authority
export function bulkUnpublishedWarnings(data, t) {
  const counts = new Map()
  for (const group of data?.unpublished || []) {
    if (group.status !== 'local') counts.set(group.cause, (counts.get(group.cause) || 0) + group.ids.length)
  }
  return [...counts].map(([code, count]) => {
    const { cause, todo } = causeOf(code, t)
    return t('revocation.publication.bulk', { count, cause, todo })
  })
}

// An approved revocation flags the certificate it returns, with the single route's ACME warning
export function approvedLocalOnlyRevocationWarning(certificate, t) {
  const acme = !!(certificate?.acme_local_only || certificate?.related_acme_local_only)
    && !isHoldReason(certificate?.reason)
  if (acme && certificate?.acme_message) return certificate.acme_message
  if (!acme && !certificate?.msca_local_only) return publicationWarning(certificate?.revocation_publication, t)
  return t('revocation.revokedLocallyOnly')
}
