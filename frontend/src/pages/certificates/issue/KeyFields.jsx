/** The key of an issuance: generated in UCM or brought by a CSR, then its algorithm among those the policies allow. */
import { Icon } from '../../../components/atelier/Icon'
import { RadioOption } from '../../../components/atelier/Form'
import { keyLabel } from '../../../lib/certificateDetail'
import { isBrainpool } from '../../../lib/keyAlgorithms'
import { P } from './issueForm'
import { FieldError, fieldHelpers } from './fields'

export function KeyFields({ form, csrMode, canUseCsr, cabfCa, labels, noKeyAllowed, hybrid, template, defaultKeyType }) {
  const { id, t, d, set, errors, clearError } = form
  const { head, below, errorProps } = fieldHelpers(id, errors)
  const hintOf = () => {
    if (csrMode) return t(`${P}keyHintCsr`)
    if (noKeyAllowed) return t(`${P}hintAlgorithmsNone`)
    if (hybrid.on) return t(`${P}keyHintHybrid`)
    if (d.keyBy === 'template' && template?.key_type) return t(`${P}keyHintTemplate`, { key: keyLabel(template.key_type, t) })
    if (defaultKeyType) return t(d.ca_id ? `${P}keyHintServer` : `${P}keyHintServerAny`, { key: keyLabel(defaultKeyType, t) })
    return t(`${P}keyHintNone`)
  }
  const keyHint = hintOf()
  return (
    <>
      <fieldset className="field full">
        <legend>{t(`${P}keySource`)}</legend>
        <div className="choice-grid">
          {/* The CA/Browser Forum refusal changes the outcome: it stays in view */}
          <RadioOption id={id('keySource-generate')} name={id('keySource')} checked={!csrMode} onPick={() => set({ keySource: 'generate' })}
            option={{ value: 'generate', label: t(`${P}keyGenerate`), hint: t(cabfCa ? `${P}keyGenerateCabfHint` : `${P}keyGenerateHint`), hintMode: cabfCa ? 'inline' : undefined }} />
          {canUseCsr && (
            <RadioOption id={id('keySource-csr')} name={id('keySource')} checked={csrMode}
              onPick={() => { clearError('key'); set({ keySource: 'csr' }) }}
              option={{ value: 'csr', label: t(`${P}keyCsr`), hint: t(`${P}keyCsrHint`) }} />
          )}
        </div>
      </fieldset>

      {csrMode && (
        <div className="field full">
          {head('hint-csr', t(`${P}csr`), t(`${P}csrHint`), <label htmlFor={id('csr')}>{t(`${P}csr`)}</label>)}
          <textarea id={id('csr')} className="mono" rows={5} spellCheck="false" value={d.csr}
            placeholder="-----BEGIN CERTIFICATE REQUEST-----" {...errorProps('csr', 'hint-csr')}
            onChange={(e) => { clearError('csr'); set({ csr: e.target.value }) }} />
          {below('hint-csr', t(`${P}csrHint`))}
          <label className="text-link">
            <input type="file" accept=".csr,.pem,.req,.txt" className="sr-only"
              onChange={async (e) => {
                const file = e.target.files?.[0]
                if (file) { clearError('csr'); set({ csr: await file.text() }) }
              }} />
            {t(`${P}csrFile`)}
          </label>
          <FieldError id={id('err-csr')} message={errors.csr} />
        </div>
      )}

      <div className="field">
        {head('hint-key', t(`${P}keyAlgorithm`), keyHint, <label htmlFor={id('key')}>{t(`${P}keyAlgorithm`)}</label>)}
        <select id={id('key')} value={csrMode || noKeyAllowed ? '' : (hybrid.on ? hybrid.choice.classical : d.key)}
          disabled={csrMode || hybrid.on} {...errorProps('key', 'hint-key')}
          onChange={(e) => set({ key: e.target.value, keyBy: 'user' })}>
          {noKeyAllowed && !csrMode ? <option value="">{t(`${P}noneMasc`)}</option> : (
            <>
              {(csrMode || (!d.key && !hybrid.on)) && <option value="">{t(csrMode ? `${P}keyFromCsr` : `${P}keyServerDefault`)}</option>}
              {!csrMode && (hybrid.on ? hybrid.classical : labels).map((l) => <option key={l} value={l}>{keyLabel(l, t)}</option>)}
              {!csrMode && d.key && !hybrid.on && !labels.includes(d.key) && <option value={d.key}>{keyLabel(d.key, t)}</option>}
            </>
          )}
        </select>
        {below('hint-key', keyHint)}
        {!csrMode && !hybrid.on && isBrainpool(d.key) && <small className="brainpool" role="note"><Icon name="warning" /><span>{t('common.keyGroups.brainpoolWarning')}</span></small>}
        <FieldError id={id('err-key')} message={errors.key || (noKeyAllowed && !csrMode ? t('certificates.noKeyTypeAllowedByPolicy') : '')} />
      </div>
    </>
  )
}
