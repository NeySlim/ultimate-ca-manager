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
  if (unpublished) showWarning(unpublished)
  else showSuccess(done)
  const codes = (data?.warning_codes || []).filter((code) => !(unpublished && code.startsWith('parent_')))
  if (codes.length) codes.forEach((code) => showWarning(t(`cas.revokeWarnings.${code}`)))
  else if (!unpublished) (data?.warnings || []).forEach((warning) => showWarning(warning))
  if (data?.key_certificates?.still_valid?.length) showWarning(t('cas.keyCerts.left'))
  return true
}
