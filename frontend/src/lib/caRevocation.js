import { showWarnings } from './notices'
import { publicationWarning } from './revocationPublication'

/** What the server answered to the revocation of a CA certificate: held for approval, done, or done but not published. */
export function reportCaRevocation(res, done, { t, showSuccess, showWarning }) {
  const data = res?.data || res
  if (data?.approval_required) {
    showWarning(t('cas.revocationApprovalRequired', { policy: data.policy_name }))
    return false
  }
  // Not published by its issuer: the cause and what to do, never a plain success nor the issuer's warning beside it
  const unpublished = publicationWarning(data?.revocation_publication, t)
  if (!unpublished) showSuccess(done)
  const codes = (data?.warning_codes || []).filter((code) => !(unpublished && code.startsWith('parent_')))
  const others = codes.length ? codes.map((code) => t(`cas.revokeWarnings.${code}`)) : unpublished ? [] : data?.warnings || []
  showWarnings([unpublished, ...others, data?.key_certificates?.still_valid?.length && t('cas.keyCerts.left')], showWarning)
  return true
}
