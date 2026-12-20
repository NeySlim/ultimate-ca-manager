import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../../components/atelier'
import { Input, SecretInput, Modal } from '../../components/atelier/Form'
import { scepService } from '../../services'
import { useNotification } from '../../contexts'
import { secretInputProps, secretRequiredForTarget } from '../../lib/secretTarget'

const EMPTY_FORM = { name: '', tenant_id: '', client_id: '', client_secret: '' }

/**
 * The fields of an app registration (name, tenant, client, secret) with their help, shared by this form
 * and the SCEP setup: `saved` is the registration on file (its secret kept when the field stays blank),
 * `help` replaces the form's own notice, `idPrefix` names the inputs.
 */
export function IntuneAppFields({ formData, update, saved = null, secretTarget, help, idPrefix = 'scep-intune', autoFocus = true, disabled }) {
  const { t } = useTranslation()
  return (
    <>
      {help === undefined
        ? <div className="notice"><Icon name="help" /><span><strong>{t('scep.intuneHelpTitle')}</strong> {t('scep.intuneHelpDesc')}</span></div>
        : help}
      <div className="form-fields">
        <Input id={`${idPrefix}-name`} label={t('common.name')} full value={formData.name} onChange={(e) => update('name', e.target.value)} required
          maxLength={100} disabled={disabled} {...(autoFocus ? { 'data-autofocus': '' } : {})} />
        <Input id={`${idPrefix}-tenant`} label={t('scep.intuneTenantId')} value={formData.tenant_id} onChange={(e) => update('tenant_id', e.target.value)}
          placeholder="contoso.onmicrosoft.com" required disabled={disabled} />
        <Input id={`${idPrefix}-client`} label={t('scep.intuneClientId')} value={formData.client_id} onChange={(e) => update('client_id', e.target.value)} required disabled={disabled} />
        <SecretInput id={`${idPrefix}-secret`} label={t('scep.intuneClientSecret')} full value={formData.client_secret} onChange={(e) => update('client_secret', e.target.value)}
          placeholder={saved?.client_secret_set ? '••••••••' : ''} required={!saved?.client_secret_set} disabled={disabled} {...secretInputProps(t, secretTarget)} />
      </div>
    </>
  )
}

// The form of an Intune app registration: one Entra app, shared by the SCEP profiles that
// validate Intune challenges with it (issue #358). `app` null creates one.
export default function IntuneAppForm({ app, onClose, onSaved }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const editing = app
  const showModal = true
  const setShowModal = (open) => { if (!open) onClose() }
  const [formData, setFormData] = useState(() => (app
    ? { name: app.name, tenant_id: app.tenant_id, client_id: app.client_id, client_secret: '' } : EMPTY_FORM))
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)

  const update = (field, value) => setFormData(prev => ({ ...prev, [field]: value }))

  const secretTarget = {
    saved: editing, current: formData, fields: ['tenant_id', 'client_id'],
    secret: formData.client_secret, secretSaved: Boolean(editing?.client_secret_set),
  }

  const handleSubmit = async (event) => {
    event.preventDefault()
    if (secretRequiredForTarget(secretTarget)) {
      showError(t('common.secretRequiredForTarget'))
      return
    }
    setSaving(true)
    try {
      const payload = { name: formData.name, tenant_id: formData.tenant_id, client_id: formData.client_id }
      // A blank secret on edit keeps the stored one
      if (formData.client_secret) payload.client_secret = formData.client_secret
      if (editing) {
        await scepService.updateIntuneApp(editing.id, payload)
        showSuccess(t('scep.intuneAppUpdated'))
      } else {
        await scepService.createIntuneApp(payload)
        showSuccess(t('scep.intuneAppCreated'))
      }
      onSaved()
    } catch (error) {
      showError(error.message || t('common.saveFailed'))
    } finally {
      setSaving(false)
    }
  }

  const handleTest = async () => {
    setTesting(true)
    try {
      const response = await scepService.testIntuneApp({
        app_id: editing?.id,
        tenant_id: formData.tenant_id,
        client_id: formData.client_id,
        client_secret: formData.client_secret,
      })
      showSuccess(response.data?.message || t('scep.intuneTestSuccess'))
      if (editing) onSaved({ keepOpen: true })
    } catch (error) {
      showError(error.message || t('scep.intuneTestFailed'))
    } finally {
      setTesting(false)
    }
  }

  return (
    <Modal open={showModal} onClose={() => setShowModal(false)} title={editing ? t('scep.editIntuneApp', { name: editing.name }) : t('scep.newIntuneApp')}
      testId="scep-intune-dialog">
      <form onSubmit={handleSubmit}>
        <IntuneAppFields formData={formData} update={update} saved={editing} secretTarget={secretTarget} />
        <div className="modal-actions">
          <button type="button" className="btn" style={{ marginRight: 'auto' }} onClick={handleTest} disabled={!formData.tenant_id || !formData.client_id || testing || undefined}>
            <Icon name="plug" />{testing ? t('common.testing') : t('scep.intuneTestConnection')}
          </button>
          <button type="button" className="btn" data-action="close-modal" onClick={() => setShowModal(false)}>{t('common.cancel')}</button>
          <button type="submit" className="btn primary" disabled={saving || undefined}>{saving ? t('common.saving') : (editing ? t('common.save') : t('common.create'))}</button>
        </div>
      </form>
    </Modal>
  )
}
