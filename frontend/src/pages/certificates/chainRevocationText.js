/** The words of a chain that no longer validates (#479), shared by its mark, the Chaîne tab and Aperçu. */
import { formatDate } from '../../lib/utils'

/** The sentence naming the revoked CA, its date and reason when known; the loop's otherwise. */
export function chainRevocationText(rev, t) {
  if (rev.status === 'broken' || !rev.ca) return t('certificates.chainRevoked.brokenHint')
  const name = rev.ca.name || rev.ca.refid
  const reason = rev.ca.revoke_reason ? t(`revocation.reasons.${rev.ca.revoke_reason}`, rev.ca.revoke_reason) : null
  const base = rev.ca.revoked_at
    ? t('certificates.chainRevoked.hint', { name, date: formatDate(rev.ca.revoked_at, { time: false }) })
    : t('certificates.chainRevoked.hintNoDate', { name })
  return reason ? `${base} (${reason})` : base
}
