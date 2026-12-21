import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../../components/atelier'
import { Input, Select } from '../../components/atelier/Form'
import { useNotification } from '../../contexts'
import ProviderTypeGrid from './ProviderTypeGrid'
import { WithTip } from '../../components/atelier/HelpTip'
import { hintAsTip } from '../../components/atelier/hintRule'
import { credentialText, dnsProviderProblem, emptyDnsProvider, secretMissingIn } from './dnsProviderEntry'

/**
 * The fields of a DNS provider (name, type cards, the type's credentials, default), shared by the
 * provider dialog and the proxy setup. `prefillName`: choosing a type names an untouched entry after it;
 * `lockType`: the entry is saved already and its type cannot change.
 */
export function DnsProviderFields({ formData, setFormData, provider, providerTypes, idPrefix = 'acme-dns', prefillName = false, autoFocus = true, lockType = false }) {
  const { t } = useTranslation()
  const existingCredentialKeys = provider?.credential_keys || []
  const savedFlags = provider?.credential_flags || {}
  const selectedType = providerTypes.find(pt => pt.type === formData.provider_type)
  const flagValue = (field) => formData.credentials[field.name] ?? savedFlags[field.name] ?? field.default ?? false
  const schema = selectedType?.credentials_schema || []
  const fieldText = (field, part) => credentialText(t, formData.provider_type, field, part)
  const secretMissing = (field) => secretMissingIn(formData, provider, schema, field)

  const updateCredential = (key, value) => {
    setFormData(prev => ({
      ...prev,
      credentials: { ...prev.credentials, [key]: value }
    }))
  }
  const pickType = (val) => setFormData(prev => {
    const before = providerTypes.find(pt => pt.type === prev.provider_type)?.name
    const named = prefillName && (!prev.name.trim() || prev.name === before)
    return { ...prev, provider_type: val, credentials: {}, ...(named ? { name: providerTypes.find(pt => pt.type === val)?.name || '' } : {}) }
  })

  return (
    <>
      <Input id={`${idPrefix}-name`} label={t('common.providerName')} full value={formData.name}
        onChange={(e) => setFormData(prev => ({ ...prev, name: e.target.value }))} required placeholder={t('acme.providerNamePlaceholder')} {...(autoFocus ? { 'data-autofocus': '' } : {})} />
      <ProviderTypeGrid label={t('common.providerType')} providers={providerTypes} value={formData.provider_type}
        onChange={pickType} disabled={!!provider || lockType} />
      {selectedType?.credentials_schema?.length > 0 && (
        <fieldset className="field full">
          <legend>{t('acme.credentials')}</legend>
          <div className="form-fields">
            {selectedType.credentials_schema.map(field => {
              const hasExistingValue = existingCredentialKeys.includes(field.name)
              const isPasswordType = field.type === 'password'
              const label = fieldText(field, 'label')
              const help = fieldText(field, 'help')
              const fid = `${idPrefix}-cred-${field.name}`
              if (field.type === 'select') {
                return (
                  <Select key={field.name} id={fid} label={label} full value={formData.credentials[field.name] || field.default || ''}
                    onChange={(val) => updateCredential(field.name, val)} options={field.options || []} required={field.required && !hasExistingValue} />
                )
              }
              if (field.type === 'checkbox') {
                return (
                  <div key={field.name} className="field full">
                    <WithTip tip={hintAsTip(help)} id={`hint-${fid}`} label={label} hint={help}>
                      <label className="checkbox-line">
                        <input type="checkbox" id={fid} checked={flagValue(field)} aria-describedby={help ? `hint-${fid}` : undefined}
                          onChange={(e) => updateCredential(field.name, e.target.checked)} />
                        {label}
                      </label>
                    </WithTip>
                    {help && !hintAsTip(help) && <small id={`hint-${fid}`}>{help}</small>}
                  </div>
                )
              }
              return (
                <Input key={field.name} id={fid} label={label} full type={isPasswordType ? 'password' : 'text'} autoComplete={isPasswordType ? 'new-password' : 'off'}
                  value={formData.credentials[field.name] || ''} onChange={(e) => updateCredential(field.name, e.target.value)}
                  required={field.required} placeholder={field.placeholder} hasExistingValue={hasExistingValue && !secretMissing(field)} helperText={help}
                  {...(secretMissing(field) ? { required: true, error: t('common.secretRequiredForTarget') } : {})} />
              )
            })}
          </div>
        </fieldset>
      )}
      {formData.provider_type === 'manual' && (
        <p className="notice"><Icon name="help" /><span>{t('acme.manualDnsInfo')}</span></p>
      )}
      <label className="checkbox-line field full">
        <input type="checkbox" checked={formData.is_default} onChange={(e) => setFormData(prev => ({ ...prev, is_default: e.target.checked }))} />
        {t('acme.setAsDefault')}
      </label>
    </>
  )
}

export default function DnsProviderForm({ provider, providerTypes, onSubmit, onCancel }) {
  const { t } = useTranslation()
  const { showWarning } = useNotification()
  const [formData, setFormData] = useState(() => emptyDnsProvider(provider))

  const handleSubmit = (e) => {
    e.preventDefault()
    const problem = dnsProviderProblem({ formData, provider, providerTypes, t })
    if (problem) {
      showWarning(problem)
      return
    }
    onSubmit(formData)
  }

  return (
    <form onSubmit={handleSubmit}>
      <div className="form-fields">
        <DnsProviderFields formData={formData} setFormData={setFormData} provider={provider} providerTypes={providerTypes} />
      </div>
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" onClick={onCancel}>{t('common.cancel')}</button>
        <button type="submit" className="btn primary"><Icon name="check" />{provider ? t('common.update') : t('common.create')}</button>
      </div>
    </form>
  )
}
