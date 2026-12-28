/**
 * What becomes of the certificate a renewal replaces (services/cert/versions.py): the four choices, the
 * sentence each comes to, and the state of a certificate already replaced.
 */
import { formatDate } from './utils'
import { isNoExpiry } from './expiry'
import { serverMs } from './serverTime'

export const OLD_CERTIFICATE_CHOICES = ['after_deployment', 'after_days', 'keep', 'now']
export const DEFAULT_OLD_DAYS = 7
export const MAX_OLD_DAYS = 3650

/** The choice a form starts on, from the server's settings or from a certificate's detail. */
export const oldChoiceOf = (source) => ({
  policy: OLD_CERTIFICATE_CHOICES.includes(source?.old_certificate) ? source.old_certificate : 'after_deployment',
  days: source?.old_certificate_days ?? DEFAULT_OLD_DAYS,
})

/**
 * The choice of one certificate's renewal: without a deployment that can prove the new one is in use, waiting for one
 * comes to keeping the old, and is said so.
 */
export function renewalChoiceOf(source) {
  const choice = oldChoiceOf(source)
  const unprovable = ['no_deployment', 'no_reload'].includes(source?.deployment)
  return choice.policy === 'after_deployment' && unprovable ? { ...choice, policy: 'keep' } : choice
}

export const oldChoiceBody = ({ policy, days }) => (
  policy === 'after_days' ? { old_certificate: policy, old_certificate_days: Number(days) } : { old_certificate: policy })

export const oldDaysValid = (days) => /^\d+$/.test(String(days ?? '').trim()) && Number(days) >= 1 && Number(days) <= MAX_OLD_DAYS

/**
 * One sentence: what becomes of the old certificate. With *certificate* it is that one's, its end date and
 * whether its deployments can prove the new one is in service; without, what holds for any of them.
 */
export function oldCertificateEffect({ policy, days }, t, certificate) {
  const E = 'previousVersions.effect.'
  if (policy === 'after_days') return t(`${E}after_days${certificate ? '' : '_any'}`, { count: Number(days) || 0 })
  if (!certificate) return t(`${E}${policy}_any`)
  if (policy === 'now') return t(`${E}now`)
  const endless = isNoExpiry(certificate.valid_to)
  const proof = certificate.old_certificate_default?.deployment
  const effect = policy === 'keep' || !proof || proof === 'ready' ? policy : proof
  return t(`${E}${effect}${endless && !['after_deployment', 'paused'].includes(effect) ? '_endless' : ''}`, { date: formatDate(certificate.valid_to) })
}

/** The choice a request carries, as its approver reads it. */
export const oldChoiceText = ({ policy, days }, t) => (
  policy === 'after_days' ? t('previousVersions.effect.after_days', { count: days }) : t(`previousVersions.choice.${policy}`))

/** The state of a previous version, with its date. */
export function previousVersionState(version, t) {
  const S = 'previousVersions.state.'
  if (version.revoked) {
    return t(`${S}${version.revoke_reason === 'certificateHold' ? 'held' : 'revoked'}`, { date: formatDate(version.revoked_at) })
  }
  const date = formatDate(version.valid_to)
  if (!isNoExpiry(version.valid_to) && serverMs(version.valid_to) <= Date.now()) return t(`${S}expired`, { date })
  if (version.planned_revocation_at) return t(`${S}planned`, { date: formatDate(version.planned_revocation_at, { time: true }) })
  if (isNoExpiry(version.valid_to)) return t(`${S}endless`)
  return t(`${S}${version.old_certificate_policy === 'after_deployment' ? 'waiting' : 'kept'}`, { date })
}

/** Whether something is still planned that an operator may cancel. */
export const revocationPlanned = (version) => !version.revoked && (!!version.planned_revocation_at
  || version.old_certificate_policy === 'after_deployment') && serverMs(version.valid_to) > Date.now()
