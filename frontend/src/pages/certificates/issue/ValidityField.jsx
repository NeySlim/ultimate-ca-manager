/** How long the certificate lasts: a duration, an end date, or no end under an authority without one. */
import { Icon } from '../../../components/atelier/Icon'
import { DurationHint, DurationInputs } from '../../../components/atelier/DurationField'
import { durationHintId } from '../../../lib/duration'
import { LAST_FINITE_DATE } from '../../../lib/expiry'
import { formatDate } from '../../../lib/utils'
import { P, num } from './issueForm'
import { FieldError, fieldHelpers } from './fields'

/** limit: { expiry, max, bound }, what the chosen authority leaves. */
export function ValidityField({ form, limit, canNoExpiry, noExpiry, today }) {
  const { id, t, d, set, errors, clearError } = form
  const { head, below, errorProps } = fieldHelpers(id, errors)
  const duration = { amount: d.validity_days, unit: d.validity_unit || 'days' }
  const daysHint = limit.bound
    ? t(`${P}validityHintCa`, { max: num(limit.max), date: formatDate(limit.expiry, { time: false }) })
    : t(`${P}validityHintEnd`)
  return (
    <div className="field">
      <div className="label-row">
        {head('hint-days', t(d.validityMode === 'date' ? `${P}validityDate` : `${P}validity`), daysHint,
          <label htmlFor={id(d.validityMode === 'date' ? 'date' : 'days')}>
            {t(d.validityMode === 'date' ? `${P}validityDate` : `${P}validity`)}
          </label>)}
        <button type="button" className="text-link" aria-label={t(d.validityMode === 'date' ? `${P}useDays` : `${P}useDate`)}
          title={t(d.validityMode === 'date' ? `${P}useDays` : `${P}useDate`)}
          onClick={() => { clearError('days'); set((prev) => ({ validityMode: prev.validityMode === 'date' ? 'days' : 'date' })) }}>
          {d.validityMode === 'date' ? <Icon name="rows" /> : <Icon name="clock" />}
        </button>
      </div>
      {canNoExpiry && (
        <label className="check" htmlFor={id('no-expiry')}>
          <input id={id('no-expiry')} type="checkbox" checked={noExpiry}
            onChange={(e) => { clearError('days'); set({ no_expiry: e.target.checked }) }} />
          <span>{t('common.noExpiryOption')}</span>
        </label>
      )}
      {noExpiry ? (
        <small className="hint" role="note">{t('common.noExpiryHint')}</small>
      ) : d.validityMode === 'date' ? (
        <input id={id('date')} type="date" value={d.expiry_date} min={today} max={limit.expiry || LAST_FINITE_DATE}
          {...errorProps('days', 'hint-days')}
          onChange={(e) => { clearError('days'); set({ expiry_date: e.target.value }) }} />
      ) : (
        <DurationInputs id={id('days')} value={duration} t={t}
          inputProps={errorProps('days', 'hint-days', durationHintId(duration, id('approx-days')))}
          onChange={(v) => { clearError('days'); set({ validity_days: v.amount, validity_unit: v.unit, daysBy: 'user' }) }} />
      )}
      {!noExpiry && d.validityMode !== 'date' && <DurationHint id={id('approx-days')} value={duration} t={t} />}
      {below('hint-days', daysHint)}
      <FieldError id={id('err-days')} message={errors.days} />
    </div>
  )
}
