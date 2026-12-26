import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon, IconBtn, Pill } from '../../components/atelier'
import { DurationHint, DurationInputs } from '../../components/atelier/DurationField'
import { durationBody, durationFromStored, durationHintId, durationHintText, durationOwnError, durationSeconds } from '../../lib/duration'
import { templateValidationType } from '../../lib/templateExtensions'

/**
 * Editor for ACME certificate profiles (draft-ietf-acme-profiles).
 *
 * The API stores a map {name: {description, validity_days or validity_seconds, digest, template_id}};
 * rows carry
 * a stable id so editing a profile name neither reorders the list nor collides
 * with another entry mid-typing (same approach as MappingEditor, see #222).
 * The map is only rebuilt on emit — duplicate names collapse there (last row
 * wins) while both rows stay visible until the user resolves it.
 */
let nextRowId = 0

const toRows = (obj) => Object.entries(obj || {}).map(([name, spec]) => ({
  id: ++nextRowId,
  name,
  description: spec?.description ?? '',
  // In days, or in the unit the exact seconds of a shorter profile read in (#477)
  validity: durationFromStored(spec?.validity_days ?? 90, spec?.validity_seconds),
  digest: spec?.digest ?? 'sha256',
  template_id: spec?.template_id ? String(spec.template_id) : '',
}))

const toObject = (rows) => Object.fromEntries(rows.map(r => [r.name, {
  description: r.description,
  // Whole days clear the exact seconds of a shorter profile; any other unit sends them (#477)
  ...(r.validity.unit === 'days' || durationSeconds(r.validity) === null
    ? { validity_days: Number(r.validity.amount) || 90, validity_seconds: null } : durationBody(r.validity)),
  digest: r.digest,
  // A bound template's KU/EKU govern issuance under the profile; null = none
  template_id: Number(r.template_id) || null,
}]))

const DIGESTS = ['sha256', 'sha384', 'sha512']

export default function ProfilesEditor({ value, onChange, disabled, templates = [], saved = {} }) {
  const { t } = useTranslation()
  const [rows, setRows] = useState(() => toRows(value))
  const lastEmitted = useRef(JSON.stringify(value || {}))

  // Re-sync only on external changes (settings reload) — our own emits
  // round-trip through the parent and must not rebuild the rows.
  useEffect(() => {
    const incoming = JSON.stringify(value || {})
    if (incoming !== lastEmitted.current) {
      lastEmitted.current = incoming
      setRows(toRows(value))
    }
  }, [value])

  const emit = (next) => {
    setRows(next)
    const obj = toObject(next)
    lastEmitted.current = JSON.stringify(obj)
    onChange(obj)
  }

  const updateRow = (id, patch) => emit(rows.map(r => (r.id === id ? { ...r, ...patch } : r)))
  const removeRow = (id) => emit(rows.filter(r => r.id !== id))
  const addRow = () => emit([...rows, {
    id: ++nextRowId, name: '', description: '', validity: { amount: '90', unit: 'days' }, digest: 'sha256', template_id: '',
  }])

  // A deactivated template is refused on a new binding: offered only under the name the server has it bound to,
  // and kept visible, marked, on a row that still carries it
  const templateOptions = (row) => [
    { value: '', label: t('acme.noTemplate') },
    // Bound now or as saved, but not in the list read: by its number, never as none
    ...[...new Set([row.template_id, String(saved[row.name]?.template_id ?? '')])]
      .filter((id) => id && !templates.some((tpl) => String(tpl.id) === id))
      .map((id) => ({ value: id, label: t('acme.templateNumber', { id }) })),
    ...templates.filter(tpl => tpl.is_active !== false || String(tpl.id) === row.template_id
      || String(tpl.id) === String(saved[row.name]?.template_id ?? ''))
      .map(tpl => ({ value: String(tpl.id), label: tpl.is_active === false ? `${tpl.name} (${t('common.inactive')})` : tpl.name })),
  ]

  // The bound template's CA/B Forum type, read only: ACME validates control of the name, nothing more
  const validationType = (row) => {
    const type = templateValidationType(templates.find((tpl) => String(tpl.id) === row.template_id))
    return type && type !== 'conflict' ? type : null
  }

  // One row per profile, in the mockup's row list (inputs, then the remove button), labelled for screen readers
  return (
    <div className="profiles-editor">
      <div className="row-list">
        {rows.map((row, i) => (
          <div key={row.id} className="profile-row">
            <label className="sr-only" htmlFor={`acme-profile-name-${i}`}>{t('acme.profileName')} {i + 1}</label>
            <input id={`acme-profile-name-${i}`} value={row.name} placeholder={t('acme.profileNamePlaceholder')} disabled={disabled || undefined}
              onChange={(e) => updateRow(row.id, { name: e.target.value })} />
            <label className="sr-only" htmlFor={`acme-profile-desc-${i}`}>{t('common.description')} {i + 1}</label>
            <input id={`acme-profile-desc-${i}`} value={row.description} placeholder={t('acme.profileDescriptionPlaceholder')} disabled={disabled || undefined}
              onChange={(e) => updateRow(row.id, { description: e.target.value })} />
            <label className="sr-only" htmlFor={`acme-profile-days-${i}`}>{t('acme.profileValidity')} {i + 1}</label>
            <DurationInputs id={`acme-profile-days-${i}`} value={row.validity} disabled={disabled}
              inputProps={{
                'aria-describedby': [durationHintId(row.validity, `acme-profile-days-approx-${i}`), durationOwnError(row.validity, t) && `acme-profile-days-err-${i}`].filter(Boolean).join(' ') || undefined,
                'aria-invalid': durationOwnError(row.validity, t) ? 'true' : undefined,
              }}
              onChange={(validity) => updateRow(row.id, { validity })} />
            <label className="sr-only" htmlFor={`acme-profile-digest-${i}`}>{t('acme.profileDigest')} {i + 1}</label>
            <select id={`acme-profile-digest-${i}`} value={row.digest} disabled={disabled || undefined} onChange={(e) => updateRow(row.id, { digest: e.target.value })}>
              {DIGESTS.map(d => <option key={d} value={d}>{d}</option>)}
            </select>
            <label className="sr-only" htmlFor={`acme-profile-template-${i}`}>{t('acme.profileTemplate')} {i + 1}</label>
            <select id={`acme-profile-template-${i}`} value={row.template_id} disabled={disabled || undefined} onChange={(e) => updateRow(row.id, { template_id: e.target.value })}>
              {templateOptions(row).map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
            <IconBtn icon="close" label={t('acme.removeProfile', { name: row.name || i + 1 })} disabled={disabled || undefined} onClick={() => removeRow(row.id)} />
            {(validationType(row) || durationHintText(durationSeconds(row.validity), t) || durationOwnError(row.validity, t)) && (
              <div className="profile-validation">
                <DurationHint id={`acme-profile-days-approx-${i}`} value={row.validity} />
                {durationOwnError(row.validity, t) && <small className="field-error" id={`acme-profile-days-err-${i}`}>{durationOwnError(row.validity, t)}</small>}
                {validationType(row) && (
                  <>
                    <span data-testid="acme-profile-validation-type" title={t(`templates.validation.types.${validationType(row)}`)}>
                      <Pill label={t(`templates.validation.short.${validationType(row)}`)} tone="muted" icon="policy" />
                    </span>
                    {validationType(row) !== 'dv' && <small>{t('acme.validationTypeNotice')}</small>}
                  </>
                )}
              </div>
            )}
          </div>
        ))}
      </div>
      <button type="button" className="btn quiet add-row" onClick={addRow} disabled={disabled || undefined}>
        <Icon name="plus" />{t('acme.addProfile')}
      </button>
    </div>
  )
}
