import { causeOf, publicationWarning } from './revocationPublication'
import { serialHex } from './certificateDetail'
import { showWarnings } from './notices'

const NAMED = 5
const listed = (names, t) => [...names.slice(0, NAMED), ...(names.length > NAMED ? [t('bulk.andMore', { count: names.length - NAMED })] : [])].join(', ')
const serials = (rows, t) => listed(rows.map((row) => serialHex(row.serial_number)), t)

/** The previous versions a revocation took with it, null when there was none. */
export const previousRevokedText = (data, t) => (data?.previous_revoked?.length
  ? t('previousVersions.revokedToo', { serials: serials(data.previous_revoked, t) }) : null)

/** What a revocation answers beside its success, as one message: *lines* (falsy ones dropped), after what it
 * leaves valid, which asks for an action: the message then stays until it is closed. *said*, the server's own
 * message, names all of it already when it is one of the lines. */
export function warnOfRevocation(lines, data, t, showWarning, said) {
  const left = leftValidWarnings(data, t)
  showWarnings(said && lines.includes(said) ? lines.filter((line) => line !== previousRevokedText(data, t)) : [...left, ...lines],
    showWarning, { stays: left.length > 0 })
}

/** What a revocation leaves valid for clients: previous versions it failed on or no CRL carries yet, other
 * certificates of a compromised key. */
export function leftValidWarnings(data, t) {
  const failed = data?.previous_not_revoked || []
  const retried = failed.filter((row) => row.retried)
  const byHand = failed.filter((row) => !row.retried)
  const key = data?.same_key_certificates
  const named = (key?.certificates || []).filter((cert) => !data.success?.includes(cert.id))
  const unpublished = data?.previous_unpublished || []
  return [
    unpublished.length > 0 && t('previousVersions.revokedUnpublished', { serials: serials(unpublished, t) }),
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
