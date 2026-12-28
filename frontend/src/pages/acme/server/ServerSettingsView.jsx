/** The settings of the ACME server: their draft, what the form lists beside them, and the revocation of replaced certificates. */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon, SkeletonPanel } from '../../../components/atelier'
import { Modal } from '../../../components/atelier/Form'
import { usePermission } from '../../../hooks'
import { changedBody, useEdits } from '../../../hooks/useSaveParts'
import { acmeService, casService, templatesService } from '../../../services'
import SectionWait from '../../settings/SectionWait'
import ConfigTab from '../ConfigTab'
import { useServiceActions } from '../../protocols/useServiceActions'
import { useNotification } from '../../../contexts'

export default function ServerSettingsView({ settings: read, onSaved }) {
  const { t } = useTranslation()
  const { canWrite } = usePermission()
  const { edits, setEdits, written, settle } = useEdits(read)
  const settings = { ...read, ...written }
  const draft = { ...settings, ...edits }
  // null until read: a list not read is not an empty one
  const [cas, setCas] = useState(null)
  const [casError, setCasError] = useState(null)
  const [templates, setTemplates] = useState(null)
  const [templatesError, setTemplatesError] = useState(null)
  const [saving, setSaving] = useState(false)
  const [revokeSuperseded, setRevokeSuperseded] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const readCas = () => { setCasError(null); casService.getAll().then((res) => setCas(res.data || [])).catch(setCasError) }
  // A certificate profile binds no CA template, as an SCEP profile
  const readTemplates = () => {
    setTemplatesError(null)
    templatesService.getAll().then((res) => setTemplates((res.data || []).filter((tpl) => tpl.template_type !== 'ca'))).catch(setTemplatesError)
  }
  // Reading the templates is a right of its own: without it the profiles are edited all the same
  const templatesDenied = templatesError?.status === 403
  useEffect(() => { readCas(); readTemplates() }, [])

  const { run } = useServiceActions()
  const { showSuccess, showWarning } = useNotification()
  const update = (key, value) => setEdits((e) => ({ ...e, [key]: value }))
  const save = async () => {
    setSaving(true)
    const answer = await run(() => acmeService.updateSettings(changedBody(draft, settings)), 'messages.success.update.settings', 'messages.errors.updateFailed.settings')
    if (answer) {
      settle(edits)
      await onSaved()
    }
    setSaving(false)
    return Boolean(answer)
  }
  const toggleRevoke = (on) => {
    if (on && revokeSuperseded && draft.superseded_count > 0) { setConfirming(true); return }
    update('revoke_on_renewal', on)
    if (on) setRevokeSuperseded(false)
  }
  const revokeReplaced = async () => {
    const sent = edits
    const saved = await run(() => acmeService.updateSettings({ ...changedBody(draft, settings), revoke_on_renewal: true, revoke_superseded: true }),
      null, 'messages.errors.updateFailed.settings')
    if (saved) {
      settle({ ...sent, revoke_on_renewal: true })
      // A certificate a policy holds is left valid: the answer says how many of each
      const { revoked_count: revoked, held_count: held } = saved.data || {}
      if (held) showWarning(t('acme.supersededHeld', { count: held }))
      if (revoked || !held) showSuccess(t('acme.supersededRevoked', { count: revoked ?? 0 }))
    }
    // Read again after a refusal too: some may be revoked
    await onSaved()
    if (!saved) return
    setConfirming(false)
    setRevokeSuperseded(false)
  }
  if (!cas) return casError ? <SectionWait id="acme-lists" error={casError} onRetry={readCas} /> : <SkeletonPanel label={t('common.loading')} />
  return (
    <>
      <ConfigTab acmeSettings={draft} saved={settings} savedProfiles={settings.profiles || {}} cas={cas} templates={templatesDenied ? [] : templates} templatesDenied={templatesDenied}
        templatesWait={<SectionWait id="acme-templates" error={templatesError} onRetry={readTemplates} />}
        updateSetting={update} onSaveConfig={save} onReset={() => { setEdits({}); setRevokeSuperseded(false) }}
        saving={saving} revokeSuperseded={revokeSuperseded} onRevokeSupersededChange={setRevokeSuperseded}
        onToggleRevokeOnRenewal={toggleRevoke} canWrite={canWrite('acme')} />
      <Modal open={confirming} onClose={() => setConfirming(false)} title={t('acme.revokeSupersededConfirmTitle')} size="sm" testId="acme-revoke-superseded-dialog">
        <div className="notice warn"><Icon name="warning" /><span><strong>{t('common.warning')}</strong> {t('acme.revokeSupersededConfirmDesc', { count: draft.superseded_count })}</span></div>
        <div className="modal-actions">
          <button type="button" className="btn" data-action="close-modal" data-autofocus="" onClick={() => setConfirming(false)}>{t('common.cancel')}</button>
          <button type="button" className="btn danger" data-write="" onClick={revokeReplaced}>
            {t('acme.revokeSupersededConfirmAction', { count: draft.superseded_count })}
          </button>
        </div>
      </Modal>
    </>
  )
}
