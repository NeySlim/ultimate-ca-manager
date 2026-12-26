/** Advanced, folded under the issue form: type, EKU, key usage, full subject, hybrid pair, custom extensions. */
import { useState } from 'react'
import { Icon } from '../../../components/atelier/Icon'
import { dnLabel } from '../../../lib/dnLabel'
import { keyLabel } from '../../../lib/certificateDetail'
import { emptyExtensionRow } from '../../../lib/customExtensions'
import { LEAF_KEY_USAGES } from '../../../lib/keyUsages'
import { ANY_EKU, COMMON_EKUS, OID_RE, P, SUBJECT_FIELDS, templateSubject } from './issueForm'
import { CERT_TYPE_KEYS } from './describeRequest'
import { FieldError, fieldHelpers } from './fields'

/** appliedUsages: the key usage bits of the certificate while none is chosen; hybrid: { available, on, classical, pq, choice }, the keys the policies leave to a hybrid pair. */
export function AdvancedPanel({ form, template, csrMode, defaultEkus, knownEkus, ekuLabel, appliedUsages, hybrid }) {
  const { id, t, d, set, errors, setErrors, clearError, focusLater } = form
  const [customOid, setCustomOid] = useState('')
  const [customOidError, setCustomOidError] = useState('')
  const setSubject = (key, value) => set((prev) => ({ subject: { ...prev.subject, [key]: value } }))
  const updateExt = (i, patch) => { clearError(`ext-${i}`, `extv-${i}`); set((prev) => ({ customExt: prev.customExt.map((r, j) => (j === i ? { ...r, ...patch } : r)) })) }
  const toggleEku = (oid, on) => set((prev) => ({ extra_ekus: on ? [...prev.extra_ekus, oid] : prev.extra_ekus.filter((x) => x !== oid) }))
  const toggleUsage = (name, on) => {
    clearError('keyUsage')
    // A first change starts from the bits applied; back to exactly those, the request names none again
    set((prev) => {
      const from = prev.key_usage.length ? prev.key_usage : appliedUsages
      const next = on ? [...from, name] : from.filter((x) => x !== name)
      return { key_usage: next.length === appliedUsages.length && next.every((x) => appliedUsages.includes(x)) ? [] : next }
    })
  }
  const addCustomOid = () => {
    const value = customOid.trim()
    const resolved = knownEkus.find((e) => e.name.toLowerCase() === value.toLowerCase())?.oid || value
    if (!OID_RE.test(resolved)) { setCustomOidError(t('certificates.eku.invalidOid')); return }
    if (resolved === ANY_EKU) { setCustomOidError(t('certificates.eku.anyNotAllowed')); return }
    if (!defaultEkus.includes(resolved) && !d.extra_ekus.includes(resolved)) toggleEku(resolved, true)
    setCustomOid('')
    setCustomOidError('')
  }
  const addExt = () => {
    const n = d.customExt.length
    set((prev) => ({ customExt: [...prev.customExt, emptyExtensionRow()] }))
    focusLater(`ext-oid-${n}`)
  }
  const removeExt = (i) => {
    const left = d.customExt.length - 1
    setErrors({})
    set((prev) => ({ customExt: prev.customExt.filter((_, j) => j !== i) }))
    focusLater(left ? `ext-oid-${Math.min(i, left - 1)}` : 'ext-add')
  }

  function advancedSummary() {
    if (csrMode) return t(`${P}advancedHintCsr`)
    // Folded, the line says when the template fills something in the panel
    return t(Object.keys(templateSubject(template)).length ? `${P}advancedHintTemplate` : `${P}advancedHint`)
  }
  const { head, below, sec, errorProps } = fieldHelpers(id, errors)
  const extras = d.extra_ekus.filter((oid) => !COMMON_EKUS.some(([, o]) => o === oid))
  const certTypeHint = template ? t('certificates.certTypeFromTemplate') : t(`${P}certTypeHint`)
  const extHint = `${t(`${P}extHint`)} ${template ? t('customExtensions.requestHint') : ''}`.trim()
  const kuHead = sec('hint-ku', t(`${P}keyUsage`), t(`${P}keyUsageHint`))
  const subjectHead = sec('hint-subject', t(`${P}subject`), t(`${P}subjectHint`))
  const extHead = sec('hint-ext', t('customExtensions.title'), extHint)
  return (
    <div className="field full advanced">
      <button type="button" className="advanced-toggle" aria-expanded={d.advanced} aria-controls={id('advanced')}
        onClick={() => set((prev) => ({ advanced: !prev.advanced }))}>
        {d.advanced ? <Icon name="down" /> : <Icon name="right" />}
        <span>{t(`${P}advanced`)}</span><small>{advancedSummary()}</small>
      </button>
      <div className="advanced-panel" id={id('advanced')} hidden={!d.advanced}>
          <div className="field">
            {head('hint-certType', t('certificates.certType'), certTypeHint, <label htmlFor={id('certType')}>{t('certificates.certType')}</label>)}
            <select id={id('certType')} value={d.cert_type} disabled={!!template} aria-describedby={id('hint-certType')}
              onChange={(e) => set({ cert_type: e.target.value })}>
              {Object.entries(CERT_TYPE_KEYS).map(([value, key]) => <option key={value} value={value}>{t(`certificates.certType${key}`)}</option>)}
            </select>
            {below('hint-certType', certTypeHint)}
            {!csrMode && (
              <label className="checkbox-line">
                <input type="checkbox" checked={d.ocsp_must_staple} onChange={(e) => set({ ocsp_must_staple: e.target.checked })} />
                <span>{t('certificates.ocspMustStaple')}</span>
              </label>
            )}
          </div>
          <fieldset className="field">
            <legend>{t(`${P}ekus`)}</legend>
            <div className="eku-list">
              {[...COMMON_EKUS.map(([, oid]) => oid), ...extras].map((oid) => {
                // The template or the type sets it: shown ticked, it cannot be taken off (the API only adds)
                const locked = defaultEkus.includes(oid)
                return (
                  <label className="checkbox-line" key={oid}>
                    <input type="checkbox" value={oid} checked={locked || d.extra_ekus.includes(oid)}
                      aria-disabled={locked ? 'true' : undefined} aria-describedby={locked ? id('hint-ekus') : undefined}
                      onClick={(e) => { if (locked) e.preventDefault() }}
                      onChange={(e) => { if (!locked) toggleEku(oid, e.target.checked) }} />
                    <span>{ekuLabel(oid)}<small className="mono">{oid}</small></span>
                  </label>
                )
              })}
            </div>
            <div className="inline-row">
              <label className="sr-only" htmlFor={id('oid')}>{t(`${P}otherOid`)}</label>
              <input id={id('oid')} className="mono" value={customOid} placeholder={t(`${P}otherOid`)} autoComplete="off" spellCheck="false"
                aria-invalid={customOidError ? 'true' : undefined} aria-describedby={customOidError ? id('err-oid') : undefined}
                onChange={(e) => { setCustomOid(e.target.value); setCustomOidError('') }}
                onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addCustomOid() } }} />
              <button type="button" className="btn" onClick={addCustomOid}>{t(`${P}addOid`)}</button>
            </div>
            <FieldError id={id('err-oid')} message={customOidError} />
            <small id={id('hint-ekus')}>{defaultEkus.length
              ? t(template ? `${P}ekusFromTemplate` : `${P}ekusFromType`, { list: defaultEkus.map(ekuLabel).join(', ') })
              : t(`${P}ekusNone`)}</small>
          </fieldset>

          {!csrMode && (
            <fieldset className="field full" {...kuHead.props}>
              {kuHead.legend}
              <div className="eku-list">
                {LEAF_KEY_USAGES.map((name, i) => (
                  <label className="checkbox-line" key={name}>
                    <input type="checkbox" id={id(`ku-${i}`)} checked={(d.key_usage.length ? d.key_usage : appliedUsages).includes(name)}
                      {...(i === 0 ? errorProps('keyUsage') : {})} onChange={(e) => toggleUsage(name, e.target.checked)} />
                    <span className="mono">{name}</span>
                  </label>
                ))}
              </div>
              {kuHead.intro}
              <FieldError id={id('err-keyUsage')} message={errors.keyUsage} />
            </fieldset>
          )}

          {!csrMode && (
            <fieldset className="field full" {...subjectHead.props}>
              {subjectHead.legend}{subjectHead.intro}
              <div className="subject-grid">
                {SUBJECT_FIELDS.map(([key, attr, max]) => (
                  <div className="field" key={key}>
                    <label htmlFor={id(`subject-${key}`)}>{attr ? dnLabel(t, attr) : t('common.email')}</label>
                    <input id={id(`subject-${key}`)} value={d.subject[key]} maxLength={max} autoComplete="off"
                      type={key === 'email' ? 'email' : 'text'} onChange={(e) => setSubject(key, e.target.value)} />
                  </div>
                ))}
              </div>
            </fieldset>
          )}

          {!csrMode && hybrid.available && (
            <fieldset className="field full">
              <legend>{t(`${P}hybrid`)}</legend>
              {head('hint-hybrid', t('certificates.hybrid.toggle'), t('certificates.hybrid.toggleHint'), (
                <label className="checkbox-line">
                  <input type="checkbox" checked={d.hybrid} onChange={(e) => set({ hybrid: e.target.checked })} aria-describedby={id('hint-hybrid')} />
                  <span>{t('certificates.hybrid.toggle')}</span>
                </label>
              ))}
              {below('hint-hybrid', t('certificates.hybrid.toggleHint'))}
              {hybrid.on && (
                <div className="subject-grid">
                  <div className="field">
                    <label htmlFor={id('hybrid-classical')}>{t('certificates.hybrid.classical')}</label>
                    <select id={id('hybrid-classical')} value={hybrid.choice.classical} onChange={(e) => set({ hybrid_classical: e.target.value })}>
                      {hybrid.classical.map((l) => <option key={l} value={l}>{keyLabel(l, t)}</option>)}
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor={id('hybrid-pq')}>{t('certificates.hybrid.pq')}</label>
                    <select id={id('hybrid-pq')} value={hybrid.choice.pq} onChange={(e) => set({ hybrid_pq: e.target.value })}>
                      {hybrid.pq.map((l) => <option key={l} value={l}>{keyLabel(l, t)}</option>)}
                    </select>
                  </div>
                </div>
              )}
            </fieldset>
          )}

          <fieldset className="field full" {...extHead.props}>
            {extHead.legend}{extHead.intro}
            <div className="row-list">
              {d.customExt.map((row, i) => (
                <div className="ext-row" key={i}>
                  <label className="sr-only" htmlFor={id(`ext-oid-${i}`)}>{t(`${P}extOid`, { n: i + 1 })}</label>
                  <input id={id(`ext-oid-${i}`)} className="mono" name="extOid" value={row.oid} placeholder="1.3.6.1.4.1.32473.1"
                    autoComplete="off" spellCheck="false" inputMode="decimal" {...errorProps(`ext-${i}`, 'hint-ext')}
                    onChange={(e) => updateExt(i, { oid: e.target.value })} />
                  <label className="sr-only" htmlFor={id(`ext-value-${i}`)}>{t(`${P}extValue`, { n: i + 1 })}</label>
                  <input id={id(`ext-value-${i}`)} className="mono" name="extValue" value={row.value} placeholder={t(`${P}extValuePlaceholder`)}
                    autoComplete="off" spellCheck="false" {...errorProps(`extv-${i}`)} onChange={(e) => updateExt(i, { value: e.target.value })} />
                  <label className="checkbox-line ext-critical">
                    <input type="checkbox" checked={row.critical} onChange={(e) => updateExt(i, { critical: e.target.checked })} />
                    <span>{t('customExtensions.critical')}</span>
                  </label>
                  <button type="button" className="icon-btn" aria-label={t(`${P}removeExt`, { n: i + 1 })} onClick={() => removeExt(i)}>
                    <Icon name="close" />
                  </button>
                  <FieldError id={id(`err-ext-${i}`)} message={errors[`ext-${i}`]} />
                  <FieldError id={id(`err-extv-${i}`)} message={errors[`extv-${i}`]} />
                </div>
              ))}
            </div>
            {d.customExt.some((r) => r.critical) && (
              <p className="notice warn" data-testid="custom-extensions-critical-warning">
                <Icon name="warning" /><span>{t('customExtensions.criticalWarning')}</span>
              </p>
            )}
            <button type="button" id={id('ext-add')} className="btn quiet add-row" onClick={addExt}>
              <Icon name="plus" />{t('customExtensions.add')}
            </button>
          </fieldset>
      </div>
    </div>
  )
}
