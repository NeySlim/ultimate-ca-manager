/** What becomes of the certificate a renewal replaces: one sentence, then the choice that changes it. */
import { useId } from 'react'
import { DEFAULT_OLD_DAYS, MAX_OLD_DAYS, OLD_CERTIFICATE_CHOICES, oldCertificateEffect } from '../../../lib/previousVersions'

const C = 'previousVersions.choice.'

/**
 * value: { policy, days }; certificate: the one renewed, absent for a selection or a setting; error: the days';
 * heldBy: the policy that submits its revocation to approval, which leaves « keep » alone.
 */
export function OldCertificateChoice({ value, onChange, certificate, heldBy, disabled, error, t, id: givenId }) {
  const made = useId().replace(/:/g, '')
  const id = givenId || `${made}-old`
  return (
    <div className="field" data-testid="old-certificate">
      <label htmlFor={id}>{t(`${C}label`)}</label>
      <small id={`${id}-effect`} data-testid="old-certificate-effect" aria-live="polite">{oldCertificateEffect(value, t, certificate)}{heldBy && ` ${t('previousVersions.held', { policy: heldBy })}`}</small>
      <select id={id} value={value.policy} disabled={disabled || !!heldBy} aria-describedby={`${id}-effect`}
        onChange={(e) => onChange({ ...value, policy: e.target.value, days: value.days || DEFAULT_OLD_DAYS })}>
        {OLD_CERTIFICATE_CHOICES.map((policy) => <option key={policy} value={policy}>{t(`${C}${policy}`)}</option>)}
      </select>
      {value.policy === 'after_days' && (
        <input type="number" id={`${id}_days`} min="1" max={MAX_OLD_DAYS} value={value.days} disabled={disabled} aria-label={t(`${C}days`)}
          aria-invalid={error ? 'true' : undefined} aria-describedby={error ? `${id}-error` : undefined}
          onChange={(e) => onChange({ ...value, days: e.target.value })} />
      )}
      {error && <span id={`${id}-error`} className="field-error" role="alert">{error}</span>}
    </div>
  )
}
