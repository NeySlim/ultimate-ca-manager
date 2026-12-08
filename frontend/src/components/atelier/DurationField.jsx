/**
 * The duration of a certificate (#477): a whole amount and its unit (seconds to years, days by
 * default), the reminder of the duration and of the end it would have if issued now, then the
 * error. Under 60 seconds the field says so itself; the page checks the other bounds at the save.
 */
import { useTranslation } from 'react-i18next'
import { Icon } from './Icon'
import { WithTip } from './HelpTip'
import { hintAsTip } from './hintRule'
import { DURATION_UNITS, durationHintId, durationHintText, durationOwnError, durationSeconds } from '../../lib/duration'

const join = (...c) => c.filter(Boolean).join(' ')

/** The reminder under a duration; nothing when the amount is unreadable. */
export function DurationHint({ id, value, now, t: given }) {
  const { t: own } = useTranslation()
  const text = durationHintText(durationSeconds(value), given || own, now === undefined ? undefined : { now })
  if (!text) return null
  return <small id={id} className="validity-hint" data-testid="validity-hint">{text}</small>
}

/** The amount and the unit side by side; `inputProps` go to the amount (aria-describedby, aria-invalid). */
export function DurationInputs({ id, value, onChange, units = DURATION_UNITS, disabled, inputProps = {}, t: given }) {
  const { t: own } = useTranslation()
  const t = given || own
  const shown = units.includes(value?.unit) ? units : [...units, value?.unit].filter(Boolean)
  return (
    <div className="duration-control">
      {/* A whole number as the mockup types one: a text input in numeric mode */}
      <input id={id} inputMode="numeric" autoComplete="off" spellCheck={false} value={value?.amount ?? ''} disabled={disabled || undefined}
        {...inputProps} onChange={(e) => onChange({ ...value, amount: e.target.value })} />
      <select id={`${id}-unit`} value={value?.unit || 'days'} disabled={disabled || undefined} aria-label={t('common.duration.unit')}
        onChange={(e) => onChange({ ...value, unit: e.target.value })}>
        {shown.map((u) => <option key={u} value={u}>{t(`common.duration.units.${u}`)}</option>)}
      </select>
    </div>
  )
}

/** A labelled duration of the mockup's form: `.field`, its hint (a long one in the « ? »), the reminder, then the error that names it. */
export function DurationField({ id, label, value, onChange, hint, hintMode, error, units, disabled, full, short, now, t: given }) {
  const { t: own } = useTranslation()
  const t = given || own
  const shownError = error || durationOwnError(value, t)
  const approx = durationHintId(value, `approx-${id}`)
  const described = [hint && `hint-${id}`, approx, shownError && `err-${id}`].filter(Boolean).join(' ') || undefined
  const tip = hintAsTip(hint, hintMode)
  return (
    <div className={join('field', 'duration-field', full && 'full', short && 'short')}>
      <WithTip tip={tip} id={`hint-${id}`} label={label} hint={hint}><label htmlFor={id}>{label}</label></WithTip>
      <DurationInputs id={id} value={value} onChange={onChange} units={units} disabled={disabled} t={t}
        inputProps={{ 'aria-describedby': described, 'aria-invalid': shownError ? 'true' : undefined }} />
      <DurationHint id={`approx-${id}`} value={value} now={now} t={t} />
      {hint && !tip && <small id={`hint-${id}`}>{hint}</small>}
      {shownError && <p className="field-error" id={`err-${id}`}><Icon name="warning" /><span>{shownError}</span></p>}
    </div>
  )
}

export default DurationField
