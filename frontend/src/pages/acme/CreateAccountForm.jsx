import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../../components/atelier'
import { Input, Select } from '../../components/atelier/Form'
import { useNotification } from '../../contexts'
import { serverAccountKeyOptions } from './accountKeyTypes'

/** `keyTypes`: what the server makes (`account_key_types` of its settings); until it has said, it picks the key itself. */
export default function CreateAccountForm({ keyTypes = [], onSubmit, onCancel }) {
  const { t } = useTranslation()
  const { showWarning } = useNotification()
  const [formData, setFormData] = useState({
    email: '',
    key_type: undefined,
    agree_tos: false,
  })

  const keyType = keyTypes.includes(formData.key_type) ? formData.key_type : keyTypes[0]

  const handleSubmit = (e) => {
    e.preventDefault()
    if (!formData.agree_tos) {
      showWarning(t('acme.agreeToTermsRequired'))
      return
    }
    onSubmit({ ...formData, key_type: keyType })
  }

  return (
    <form onSubmit={handleSubmit}>
      <div className="form-fields">
        <Input id="acme-account-email" label={t('common.emailAddress')} type="email" full value={formData.email}
          onChange={(e) => setFormData(prev => ({ ...prev, email: e.target.value }))} required helperText={t('acme.contactEmailHelper')} data-autofocus="" />
        <Select id="acme-account-key" label={t('common.keyType')} full value={keyType} disabled={!keyTypes.length} placeholder={keyTypes.length ? undefined : t('common.default')}
          onChange={(val) => setFormData(prev => ({ ...prev, key_type: val }))} options={serverAccountKeyOptions(keyTypes, t)} />
        <label className="checkbox-line field full">
          <input type="checkbox" checked={formData.agree_tos} onChange={(e) => setFormData(prev => ({ ...prev, agree_tos: e.target.checked }))} />
          {t('acme.agreeToTerms')}
        </label>
      </div>
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" onClick={onCancel}>{t('common.cancel')}</button>
        <button type="submit" className="btn primary"><Icon name="plus" />{t('acme.createAccount')}</button>
      </div>
    </form>
  )
}
