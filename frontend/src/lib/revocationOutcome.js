import { causeOf, publicationWarning } from './revocationPublication'
import { serialHex } from './certificateDetail'

const NAMED = 5
const listed = (names, t) => [...names.slice(0, NAMED), ...(names.length > NAMED ? [t('bulk.andMore', { count: names.length - NAMED })] : [])].join(', ')
const serials = (rows, t) => listed(rows.map((row) => serialHex(row.serial_number)), t)

/** The previous versions a revocation took with it, null when there was none. */
export const previousRevokedText = (data, t) => (data?.previous_revoked?.length
  ? t('previousVersions.revokedToo', { serials: serials(data.previous_revoked, t) }) : null)

/** Says what a revocation leaves valid, in one message that stays until it is closed: it asks for an action. */
export function warnLeftValid(data, t, showWarning) {
  const lines = leftValidWarnings(data, t)
  if (lines.length) showWarning(lines.join(' '), 0)
}

/** What a revocation leaves valid: previous versions it failed on, other certificates of a compromised key. */
export function leftValidWarnings(data, t) {
  const failed = data?.previous_not_revoked || []
  const retried = failed.filter((row) => row.retried)
  const byHand = failed.filter((row) => !row.retried)
  const key = data?.same_key_certificates
  const named = (key?.certificates || []).filter((cert) => !data.success?.includes(cert.id))
  return [
    retried.length > 0 && t('previousVersions.notRevokedRetried', { serials: serials(retried, t) }),
    byHand.length > 0 && t('previousVersions.notRevoked', { serials: serials(byHand, t) }),
    named.length > 0 && [t('revocation.sameKey', { names: listed(named.map((cert) => `${cert.name} (#${cert.id})`), t) }),
      key.others && t('revocation.sameKeyMore')].filter(Boolean).join(' '),
    named.length === 0 && key?.others && t('revocation.sameKeyOthers'),
  ].filter(Boolean)
}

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

// The certificates of a bulk revocation no client learns of yet, one line per authority and cause
export function bulkUnpublishedWarnings(data, t) {
  return (data?.unpublished || []).filter((group) => group.status !== 'local').map((group) => {
    const { cause, todo } = causeOf(group.cause, t)
    return t('revocation.publication.bulk', { count: group.ids.length, cause, todo })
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
