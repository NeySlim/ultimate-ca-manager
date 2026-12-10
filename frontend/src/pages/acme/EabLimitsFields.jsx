/** The fields of the validation types, ACME profiles and issuance quotas of an EAB credential (#491). */
import { useTranslation } from 'react-i18next'
import { NumberInput, Select, SegmentedField } from '../../components/atelier/Form'
import { Btn, IconBtn } from '../../components/atelier'
import { DurationInputs } from '../../components/atelier/DurationField'
import { DURATION_UNITS, durationSeconds, durationWords } from '../../lib/duration'
import { EAB_TYPES, quotaProblems, typeLabel } from './eabLimits'

const ALL = '__all__'

// A press on « all » lifts the restriction; a press on a value toggles it in the list
const toggled = (list, value, every) => {
  if (value === ALL) return null
  const from = list ?? every
  return from.includes(value) ? from.filter((v) => v !== value) : [...from, value]
}

function QuotaRow({ id, quota, onChange, onRemove, showErrors }) {
  const { t } = useTranslation()
  const problems = showErrors ? quotaProblems(quota) : {}
  const windowWords = quotaProblems(quota).window ? '' : durationWords(durationSeconds(quota.window), t)
  return (
    <div className="eab-quota-row" data-testid={id}>
      <NumberInput id={`${id}-count`} label={t('acme.eab.quotaCount')} value={quota.count}
        onChange={(e) => onChange({ ...quota, count: e.target.value })} error={problems.count ? t(problems.count) : undefined} />
      <div className="field duration-field">
        <label htmlFor={`${id}-window`}>{t('acme.eab.quotaWindow')}</label>
        <DurationInputs id={`${id}-window`} value={quota.window} units={DURATION_UNITS} onChange={(window) => onChange({ ...quota, window })}
          inputProps={{ 'aria-invalid': problems.window ? 'true' : undefined }} />
        {/* A sliding window, not a validity: no end date */}
        {windowWords && <small id={`${id}-window-hint`} className="validity-hint">{t('acme.eab.quotaWindowHint', { duration: windowWords })}</small>}
        {problems.window && <p className="field-error">{t(problems.window)}</p>}
      </div>
      <Select id={`${id}-type`} label={t('acme.eab.quotaType')} value={quota.type} onChange={(type) => onChange({ ...quota, type })}
        options={[{ value: '', label: t('acme.eab.allTypes') }, ...EAB_TYPES.map((k) => ({ value: k, label: typeLabel(k, t) }))]} />
      <IconBtn icon="close" label={t('acme.eab.removeQuota')} onClick={onRemove} />
    </div>
  )
}

export default function EabLimitsFields({ id, value, onChange, profileNames = [], showErrors }) {
  const { t } = useTranslation()
  const profiles = [...new Set([...profileNames, ...(value.profiles || [])])]
  const set = (part) => onChange({ ...value, ...part })
  const setQuota = (i, quota) => set({ quotas: value.quotas.map((q, j) => (j === i ? quota : q)) })
  return (
    <>
      <SegmentedField id={`${id}-types`} label={t('acme.eab.validationTypes')} hint={t('acme.eab.validationTypesHelp')}
        options={[{ value: ALL, label: t('acme.eab.allTypes') }, ...EAB_TYPES.map((k) => ({ value: k, label: typeLabel(k, t) }))]}
        pressed={(v) => (v === ALL ? value.types === null : value.types !== null && value.types.includes(v))}
        onPick={(v) => set({ types: toggled(value.types, v, EAB_TYPES) })} />
      {value.types?.length === 0 && <p className="field-error full" role="status">{t('acme.eab.nothingAllowed')}</p>}
      <SegmentedField id={`${id}-profiles`} label={t('acme.eab.profiles')}
        hint={profiles.length ? t('acme.eab.profilesHelp') : t('acme.eab.noProfiles')}
        options={[{ value: ALL, label: t('acme.eab.allProfiles') }, ...profiles.map((p) => ({ value: p, label: p }))]}
        pressed={(v) => (v === ALL ? value.profiles === null : value.profiles !== null && value.profiles.includes(v))}
        onPick={(v) => set({ profiles: toggled(value.profiles, v, profiles) })} />
      {value.profiles?.length === 0 && <p className="field-error full" role="status">{t('acme.eab.nothingAllowed')}</p>}
      <fieldset className="field full eab-quotas">
        <legend>{t('acme.eab.quotas')}</legend>
        <small>{t('acme.eab.quotasHelp')}</small>
        {value.quotas.map((q, i) => (
          <QuotaRow key={i} id={`${id}-quota-${i}`} quota={q} showErrors={showErrors}
            onChange={(quota) => setQuota(i, quota)} onRemove={() => set({ quotas: value.quotas.filter((_, j) => j !== i) })} />
        ))}
        <div>
          <Btn icon="plus" onClick={() => set({ quotas: [...value.quotas, { count: '10', window: { amount: '1', unit: 'hours' }, type: '' }] })}>
            {t('acme.eab.addQuota')}
          </Btn>
        </div>
      </fieldset>
    </>
  )
}
