/**
 * The name check of a certificate about to be served over HTTPS (GET /system/https/name-check):
 * a warning the operator confirms, never a refusal. No verdict (behind a proxy, check not
 * answered) lets the apply go on as before.
 */
import { systemService } from '../../services/system.service'

/** The hosts this interface is reached by that the certificate does not cover. */
export const uncoveredHosts = (check) => (check?.references || []).filter((ref) => !ref.covered).map((ref) => ref.host)

/** Whether the check found a name the certificate does not cover. */
export const nameMismatch = (check) => Boolean(check && !check.skipped && check.covered === false)

/** The certificate's name check, or null when the server could not answer it. */
export async function fetchNameCheck(certId) {
  try {
    const res = await systemService.getHttpsNameCheck(certId)
    return res?.data || null
  } catch {
    return null
  }
}

/** The text of the second confirmation: the names on each side and, with HSTS on, its effect. */
export function mismatchMessage(check, t) {
  const hosts = uncoveredHosts(check).join(', ')
  const body = check.names?.length
    ? t('settings.httpsNameMismatchBody', { names: check.names.join(', '), hosts })
    : t('settings.httpsNameMismatchNoSan')
  return check.hsts ? `${body} ${t('settings.httpsNameMismatchHsts')}` : body
}

/**
 * True when the apply may go on: names covered, no verdict, or « Apply anyway » chosen in a
 * second confirmation that names the uncovered hosts.
 */
export async function confirmNameCheck(certId, { t, showConfirm }) {
  const check = await fetchNameCheck(certId)
  if (!nameMismatch(check)) return true
  return showConfirm(mismatchMessage(check, t), {
    title: t('settings.httpsNameMismatchTitle'),
    confirmText: t('settings.httpsNameMismatchApply'),
    variant: 'danger',
  })
}
