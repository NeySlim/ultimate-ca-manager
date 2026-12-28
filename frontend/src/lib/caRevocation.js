/** What the server answered to the revocation of a CA certificate: held for approval, done, or done but not published. */
export function reportCaRevocation(res, done, { t, showSuccess, showWarning }) {
  const data = res?.data || res
  if (data?.approval_required) {
    showWarning(t('cas.revocationApprovalRequired', { policy: data.policy_name }))
    return false
  }
  showSuccess(done)
  const codes = data?.warning_codes || []
  if (codes.length) codes.forEach((code) => showWarning(t(`cas.revokeWarnings.${code}`)))
  else (data?.warnings || []).forEach((warning) => showWarning(warning))
  if (data?.key_certificates?.still_valid?.length) showWarning(t('cas.keyCerts.left'))
  return true
}
