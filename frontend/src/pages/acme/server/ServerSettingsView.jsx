/** The settings of the ACME server: their draft, what the form lists beside them, and the revocation of replaced certificates. */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../../../components/atelier'
import { Modal } from '../../../components/atelier/Form'
import { usePermission } from '../../../hooks'
import { changedBody, keepNewer } from '../../../hooks/useSaveParts'
import { acmeService, casService, templatesService } from '../../../services'
import ConfigTab from '../ConfigTab'
import { useServiceActions } from '../../protocols/useServiceActions'

export default function ServerSettingsView({ settings, onSaved }) {
  const { t } = useTranslation()
  const { canWrite } = usePermission()
  const [edits, setEdits] = useState({})
  const draft = { ...settings, ...edits }
  const [cas, setCas] = useState([])
  const [templates, setTemplates] = useState([])
  const [saving, setSaving] = useState(false)
  const [revokeSuperseded, setRevokeSuperseded] = useState(false)
  const [confirming, setConfirming] = useState(false)
  useEffect(() => {
    casService.getAll().then((res) => setCas(res.data || [])).catch(() => {})
    // A certificate profile binds no CA template, as an SCEP profile
    templatesService.getAll().then((res) => setTemplates((res.data || []).filter((tpl) => tpl.template_type !== 'ca'))).catch(() => {})
  }, [])

  const { run } = useServiceActions()
  const update = (key, value) => setEdits((e) => ({ ...e, [key]: value }))
  // Read again after a write; what was changed meanwhile stays to save
  const readBack = async (sent) => { if (await onSaved() !== false) setEdits((now) => keepNewer(now, sent)) }
  const save = async () => {
    setSaving(true)
    const answer = await run(() => acmeService.updateSettings(changedBody(draft, settings)), 'messages.success.update.settings', 'messages.errors.updateFailed.settings')
    if (answer) await readBack(edits)
    setSaving(false)
    return Boolean(answer)
  }
  const toggleRevoke = (on) => {
    if (on && revokeSuperseded && draft.superseded_count > 0) { setConfirming(true); return }
    update('revoke_on_renewal', on)
    if (on) setRevokeSuperseded(false)
  }
  const revokeReplaced = async () => {
    const saved = await run(() => acmeService.updateSettings({ ...changedBody(draft, settings), revoke_on_renewal: true, revoke_superseded: true }),
      ['acme.supersededRevoked', { count: draft.superseded_count }], 'messages.errors.updateFailed.settings')
    // Read again after a refusal too: some may be revoked
    await readBack(saved ? edits : {})
    if (!saved) return
    setConfirming(false)
    setRevokeSuperseded(false)
  }
  return (
    <>
      <ConfigTab acmeSettings={draft} saved={settings} savedProfiles={settings.profiles || {}} cas={cas} templates={templates}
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
