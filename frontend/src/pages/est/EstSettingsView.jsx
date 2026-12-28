/**
 * The settings of the EST service: the service and its CA, the CA labels, HTTP Basic. `edits` are the values
 * changed and not yet saved ({field: value, rows}): the view asks before it is left with them.
 */
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon, IconBtn, SettingsView, SkeletonPanel } from '../../components/atelier'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks'
import { changedBody, useEdits } from '../../hooks/useSaveParts'
import { pickerCas, unlistedPickerCas, withLevels } from '../../lib/caSelection'
import { durationBody, durationErrorText, durationFromStored, durationProblem } from '../../lib/duration'
import { estService } from '../../services'
import { Notice, soleLegendsOff } from '../protocols/atelierParts'
import { repeatedRows } from '../protocols/protocolStates'
import { BASIC_REFUSALS, basicProblems } from './estBasic'

// Rows carry a stable id so editing a label neither reorders the list nor collides mid-typing;
// the API's object keeps the first row of a repeated label, and a repeated label blocks the save
let nextRowId = 0
const newRow = (key = '', val = '') => ({ id: ++nextRowId, key, val })
const toObject = (rows) => {
  const seen = new Set()
  return Object.fromEntries(rows.filter((r) => !seen.has(r.key) && seen.add(r.key)).map((r) => [r.key, r.val]))
}
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b)

// The API returns labels enriched ({label: {ca_refid, ca_name}}); the PATCH takes {label: ca_refid}
const flatLabels = (labels) => Object.fromEntries(Object.entries(labels || {}).map(([label, v]) => [label, (v && typeof v === 'object') ? (v.ca_refid || '') : v]))
const draftOf = (c) => ({
  enabled: !!c.enabled, ca_id: c.ca_id != null ? String(c.ca_id) : '', validity: durationFromStored(c.validity_days, c.validity_seconds),
  response_include_chain: !!c.response_include_chain, certificate_names: c.certificate_names || 'own', username: c.username || '', password: '',
})

// The duration apart: its two fields go together
const bodyOf = (d, labels) => ({
  enabled: d.enabled, ca_id: d.ca_id ? parseInt(d.ca_id, 10) : null, response_include_chain: d.response_include_chain,
  certificate_names: d.certificate_names,
  username: d.username.trim(), password: d.password, labels,
})

export default function EstSettingsView({ config: read, cas, onSaved }) {
  const { edits, setEdits: onEdits, written, settle } = useEdits(read)
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const { hasPermission } = usePermission()
  const canEdit = hasPermission('write:est')
  const [saving, setSaving] = useState(false)
  const [failed, setFailed] = useState([])
  const [announce, setAnnounce] = useState('')
  const [tried, setTried] = useState(false)
  const [refused, setRefused] = useState({})
  const [savedRows] = useState(() => new Map())
  const stateRef = useRef(null)
  if (!cas) return <SkeletonPanel label={t('common.loading')} />

  // A password is written, never shown
  const { rows: writtenRows, password: typed, ...fields } = written
  const saved = { ...draftOf(read), ...fields }
  const config = { ...read, ca_id: saved.ca_id, username: saved.username, password_set: read.password_set || Boolean(typed) }
  const draft = { ...saved, ...edits }
  const savedLabels = writtenRows ? toObject(writtenRows) : flatLabels(read.labels)
  // The saved labels keep the same rows from one render to the next
  const mark = JSON.stringify(savedLabels)
  if (!savedRows.has(mark)) savedRows.set(mark, Object.entries(savedLabels).map(([key, val]) => newRow(key, val)))
  const rows = edits.rows || writtenRows || savedRows.get(mark)
  const setRows = (change) => onEdits({ ...edits, rows: change(rows) })
  const labels = toObject(rows)
  const repeated = repeatedRows(rows)
  // A label typed twice is a change too, though the object it makes is the saved one
  const changed = [...Object.keys(saved).filter((k) => !same(draft[k], saved[k])), ...(same(labels, savedLabels) && !repeated.size ? [] : ['labels'])]

  const save = async () => {
    if (!canEdit) return false
    const sent = edits
    setTried(true)
    const basic = Object.entries(basicProblems(draft, config))[0]
    const problem = repeated.size ? t('est.labelsRepeated') : durationProblem(draft.validity) ? durationErrorText(draft.validity, t) : basic && t(basic[1])
    if (problem) {
      setAnnounce(problem)
      if (basic) requestAnimationFrame(() => document.getElementById(`set-${basic[0]}`)?.focus())
      return false
    }
    setSaving(true)
    setFailed([])
    try {
      // Days or seconds, never both: whole days clear the exact seconds of a shorter duration (#477).
      // An empty password is no change: the saved one stays
      await estService.updateConfig({
        ...changedBody(bodyOf(draft, labels), bodyOf(saved, savedLabels)),
        ...(changed.includes('validity') && { ...(draft.validity.unit === 'days' && { validity_seconds: null }), ...durationBody(draft.validity) }),
      })
      showSuccess(t('messages.success.update.settings'))
      setAnnounce(t('messages.success.update.settings'))
      setTried(false)
      settle(sent)
      await onSaved()
      stateRef.current?.focus()
      return true
    } catch (error) {
      const known = BASIC_REFUSALS[error?.data?.details?.reason]
      if (known) setRefused({ [known[0]]: known[1] })
      setFailed([known ? t('est.basicAuth') : t('est.serverSettings')])
      showError(known ? t(known[1]) : error.message || t('messages.errors.updateFailed.settings'))
      return false
    } finally {
      setSaving(false)
    }
  }

  const onChange = (key, value) => {
    onEdits({ ...edits, [key]: value })
    if (key === 'username' || key === 'password') setRefused({})
  }
  const fieldErrors = Object.fromEntries(Object.entries({ ...refused, ...(tried ? basicProblems(draft, config) : {}) }).map(([k, key]) => [k, t(key)]))
  // Saved before the check, or restored: Basic stays off until a password is saved or the username cleared
  const basicOff = Boolean((config.username || config.allow_empty_username) && !config.password_set)
  const off = !canEdit
  const idle = off || !draft.enabled
  const labelOptions = withLevels(t, cas, pickerCas(cas, ...Object.values(labels)).filter((ca) => ca.refid), (ca) => ca.name || ca.subject)
  const unlistedLabels = unlistedPickerCas(cas, ...Object.values(labels))
  const updateRow = (id, patch) => setRows((rs) => rs.map((r) => (r.id === id ? { ...r, ...patch } : r)))
  const labelErrors = tried && repeated.size ? 'error' : ''
  const sections = [
    {
      id: 'service', label: t('est.serverSettings'), icon: 'plug',
      groups: [{
        legend: t('est.serverSettings'),
        fields: [
          { key: 'enabled', label: t('est.enableEst'), checkbox: true, disabled: off },
          {
            // A saved CA holds its deletion: it can be cleared with the service off
            key: 'ca_id', label: t('common.issuingCA'), disabled: idle && (off || !config.ca_id),
            hint: unlistedPickerCas(cas, config.ca_id) > 0 ? t('cas.notListedForSigning', { count: unlistedPickerCas(cas, config.ca_id) }) : undefined,
            options: [['', t('common.acmeSelectCA')], ...withLevels(t, cas, pickerCas(cas, config.ca_id), (ca) => ca.name || ca.subject).map((ca) => [String(ca.id), ca.levelLabel])],
          },
          { key: 'validity', label: t('est.validityDays'), hint: t('est.validityDaysHelp'), duration: true, disabled: idle,
            error: tried ? durationErrorText(draft.validity, t) : '' },
          { key: 'certificate_names', label: t('est.certificateNames'), hint: t('est.certificateNamesHelp'), disabled: idle,
            options: [['own', t('est.namesOwn')], ['any', t('est.namesAny')]] },
          { key: 'response_include_chain', label: t('est.responseIncludeChain'), hint: t('est.responseIncludeChainHelp'), checkbox: true, disabled: idle },
        ],
      }],
      children: draft.certificate_names === 'any' && <Notice tone="warn" id="est-any-names">{t('est.namesAnyWarning')}</Notice>,
    },
    {
      id: 'labels', label: t('est.labels'), icon: 'branch', desc: t('est.labelsDesc'), error: labelErrors && t('est.labelsRepeated'),
      extraKeys: [['labels', t('est.labels')]],
      groups: [],
      children: (
        <fieldset className="settings-group stacked" aria-label={t('est.labels')}>
          <div className="row-list" id="est-labels">
            {rows.map((row, i) => {
              const duplicate = repeated.has(row.id) ? t('common.duplicateKey', { key: row.key }) : ''
              return (
                <div className="ext-row" key={row.id}>
                  <label className="sr-only" htmlFor={`est-label-${i}`}>{t('est.labelName')} {i + 1}</label>
                  <input id={`est-label-${i}`} value={row.key} placeholder={t('est.labelPlaceholder')} disabled={off || undefined}
                    aria-invalid={duplicate ? 'true' : undefined} aria-describedby={duplicate ? `est-label-err-${i}` : undefined}
                    onChange={(e) => updateRow(row.id, { key: e.target.value })} />
                  <label className="sr-only" htmlFor={`est-label-ca-${i}`}>{t('common.issuingCA')} {i + 1}</label>
                  <select id={`est-label-ca-${i}`} value={row.val} disabled={off || undefined} onChange={(e) => updateRow(row.id, { val: e.target.value })}>
                    <option value="">{t('common.acmeSelectCA')}</option>
                    {labelOptions.map((ca) => <option key={ca.refid} value={ca.refid}>{ca.levelLabel}</option>)}
                  </select>
                  <IconBtn icon="close" label={t('est.removeLabel', { label: row.key || i + 1 })} disabled={off || undefined}
                    onClick={() => setRows((rs) => rs.filter((r) => r.id !== row.id))} />
                  {duplicate && <p className="field-error" id={`est-label-err-${i}`}><Icon name="warning" /><span>{duplicate}</span></p>}
                </div>
              )
            })}
          </div>
          {unlistedLabels > 0 && <p className="muted small">{t('cas.notListedForSigning', { count: unlistedLabels })}</p>}
          {canEdit && (
            <button type="button" className="btn quiet add-row" id="est-label-add" onClick={() => setRows((rs) => [...rs, newRow()])}>
              <Icon name="plus" />{t('est.addLabel')}
            </button>
          )}
        </fieldset>
      ),
    },
    {
      id: 'basic', label: t('est.basicAuth'), icon: 'lock', desc: t('est.basicAuthDesc'),
      groups: [{
        legend: t('est.basicAuth'),
        fields: [
          { key: 'username', label: t('est.username'), hint: t('est.usernameHint'), disabled: idle },
          { key: 'password', label: t('est.password'), type: 'password', placeholder: config.password_set ? '••••••••' : '', disabled: idle,
            hint: config.password_set ? t('est.passwordKept') : undefined },
        ],
      }],
      children: basicOff && <Notice tone="warn" id="est-basic-off">{t('est.basicWithoutPassword')}</Notice>,
    },
  ]
  return (
    <SettingsView sections={soleLegendsOff(sections)} values={draft} errors={fieldErrors} changed={changed} onChange={onChange} onSave={save}
      onReset={() => { onEdits({}); setTried(false); setRefused({}) }} saving={saving} failed={failed} announce={announce}
      stateRef={stateRef} tocLabel={t('protocols.sectionsOf', { name: 'EST' })} />
  )
}
