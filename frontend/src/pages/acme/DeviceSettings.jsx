/**
 * The settings of the devices' certificates (#515): above the list, one line (state, CA, directory to
 * put in the devices' profile) and what is wrong with them; in a dialog, the fields and the values
 * the Apple profile needs.
 */
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, IconBtn, Pill, Toolbar } from '../../components/atelier'
import { Fold, Modal } from '../../components/atelier/Form'
import { acmeService } from '../../services'
import { useNotification } from '../../contexts'
import { useClipboard } from '../../hooks'
import { pickerCas, unlistedPickerCas, withLevels } from '../../lib/caSelection'
import { CheckLine, Field, Notice } from '../protocols/atelierParts'

const KEYS = ['enabled', 'issuing_ca_id', 'profile', 'identifier_in_san']
const draftOf = (s) => Object.fromEntries(KEYS.map((k) => [k, s?.[k] ?? (k === 'issuing_ca_id' ? null : k === 'profile' ? '' : false)]))

// The keys of Apple's com.apple.security.acme payload: names and values are the payload's own
const payloadOf = (url, t) => [
  ['DirectoryURL', url],
  ['ClientIdentifier', t('acme.devices.payload.clientIdentifier')],
  ['KeyType', 'ECSECPrimeRandom'],
  ['KeySize', t('acme.devices.payload.keySize')],
  ['HardwareBound', 'true'],
  ['Attest', 'true'],
  ['Subject', t('acme.devices.payload.subject')],
  ['SubjectAltName', t('acme.devices.payload.san')],
]

export default function DeviceSettings({ cas, profileNames = [], canWrite }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const { copy } = useClipboard()
  const [saved, setSaved] = useState(null)
  const [draft, setDraft] = useState(draftOf(null))
  const [saving, setSaving] = useState(false)
  const [refused, setRefused] = useState(null)
  const [open, setOpen] = useState(false)

  const show = useCallback((settings) => { setSaved(settings); setDraft(draftOf(settings)); setRefused(null) }, [])
  useEffect(() => {
    acmeService.getDeviceSettings().then((res) => show(res?.data || {}))
      .catch((error) => { show({}); showError(error.message || t('acme.devices.loadFailed')) })
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  if (!saved) return null

  const off = !canWrite || undefined
  const set = (key, value) => setDraft((d) => ({ ...d, [key]: value }))
  const changes = Object.fromEntries(KEYS.filter((k) => draft[k] !== draftOf(saved)[k]).map((k) => [k, draft[k]]))
  const dirty = Object.keys(changes).length > 0
  // A CA in CA/Browser Forum mode issues TLS server certificates only
  const offered = pickerCas((cas || []).filter((ca) => !ca.cabf_mode || ca.id === draft.issuing_ca_id), draft.issuing_ca_id)
  const unlisted = unlistedPickerCas(cas, draft.issuing_ca_id)
  const profiles = [...new Set([...profileNames, ...(draft.profile ? [draft.profile] : [])])]
  const close = () => { setOpen(false); show(saved) }
  const copyUrl = async () => { if (await copy(saved.directory_url)) showSuccess(t('common.copied')) }
  const http = saved.directory_url?.startsWith('http://')
  const refusedOn = (field) => (refused?.field === field ? refused.message : undefined)

  const save = async (e) => {
    e.preventDefault()
    setSaving(true)
    try {
      const res = await acmeService.updateDeviceSettings(changes)
      show(res.data)
      setOpen(false)
      showSuccess(t('acme.devices.settingsSaved'))
    } catch (error) {
      const field = error.data?.details?.field
      setRefused({ field, message: error.message })
      if (!field) showError(error.message || t('acme.devices.saveFailed'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <Toolbar>
        <Pill label={t(saved.enabled ? 'common.enabled' : 'common.disabled')} tone={saved.enabled ? 'good' : 'muted'} />
        {saved.issuing_ca_name && <span>{saved.issuing_ca_name}</span>}
        {saved.profile && <span className="muted">{saved.profile}</span>}
        <code className="mono" data-testid="acme-device-directory">{saved.directory_url}</code>
        <IconBtn icon="copy" label={t('acme.devices.copyDirectory')} onClick={copyUrl} />
        <span className="spacer" />
        <Btn icon="settings" id="acme-device-settings" onClick={() => setOpen(true)}>{t('common.settings')}</Btn>
      </Toolbar>
      {saved.enabled && saved.problem && <Notice tone="warn" role="status">{saved.problem}</Notice>}
      {(saved.warnings || []).filter((w) => w.code !== 'acme_disabled' || saved.enabled).map((w) => (
        <Notice key={w.code} tone="warn">{t(`acme.devices.warning.${w.code}`, w)}</Notice>
      ))}
      <Modal open={open} onClose={close} title={t('acme.devices.settings')} testId="acme-device-settings-dialog">
        <form noValidate onSubmit={save}>
          <div className="form-fields">
            <div className="field full">
              <CheckLine id="acme-device-enabled" checked={draft.enabled} disabled={off} onChange={(v) => set('enabled', v)}>{t('acme.devices.enable')}</CheckLine>
              <small>{t('acme.devices.enableDesc')}</small>
            </div>
            <Field id="acme-device-ca" label={t('acme.issuingCA')} error={refusedOn('issuing_ca_id')}
              hint={unlisted > 0 ? t('cas.notListedForSigning', { count: unlisted }) : undefined}>
              {(p) => (
                <select {...p} value={draft.issuing_ca_id ?? ''} disabled={off} onChange={(e) => set('issuing_ca_id', e.target.value ? Number(e.target.value) : null)}>
                  <option value="">{t('common.acmeSelectCA')}</option>
                  {withLevels(t, cas, offered, (ca) => ca.name || ca.common_name || ca.descr).map((ca) => <option key={ca.id} value={ca.id}>{ca.levelLabel}</option>)}
                </select>
              )}
            </Field>
            <Field id="acme-device-profile" label={t('acme.devices.profile')} hint={t('acme.devices.profileHint')} error={refusedOn('profile')}>
              {(p) => (
                <select {...p} value={draft.profile} disabled={off} onChange={(e) => set('profile', e.target.value)}>
                  <option value="">{t('acme.devices.profileNone')}</option>
                  {profiles.map((name) => <option key={name} value={name}>{name}</option>)}
                </select>
              )}
            </Field>
            <div className="field full">
              <CheckLine id="acme-device-san" checked={draft.identifier_in_san} disabled={off} onChange={(v) => set('identifier_in_san', v)}>{t('acme.devices.identifierInSan')}</CheckLine>
              <small>{t('acme.devices.identifierInSanDesc')}</small>
            </div>
            <div className="field full">
              <span>{t('acme.devices.directory')}</span>
              <div className="command-line" style={{ margin: 0 }}>
                <code className="mono">{saved.directory_url}</code>
                <IconBtn icon="copy" label={t('acme.devices.copyDirectory')} onClick={copyUrl} />
              </div>
              <small>{t(http ? 'acme.devices.directoryHttp' : 'acme.devices.directoryDesc')}</small>
            </div>
            <Fold id="acme-device-payload" title={t('acme.devices.payload.title')} sub={t('acme.devices.payload.sub')}>
              <div className="field full">
                <table className="props" data-testid="acme-device-payload-values">
                  <tbody>
                    {payloadOf(saved.directory_url, t).map(([key, value]) => <tr key={key}><th scope="row" className="mono">{key}</th><td>{value}</td></tr>)}
                  </tbody>
                </table>
                <p className="muted small">{t('acme.devices.payload.trust')}</p>
              </div>
            </Fold>
          </div>
          <div className="modal-actions">
            <button type="button" className="btn" data-action="close-modal" data-write="false" onClick={close}>{t(canWrite ? 'common.cancel' : 'common.close')}</button>
            {canWrite && <button type="submit" className="btn primary" disabled={!dirty || saving || undefined} aria-busy={saving || undefined}>{t('common.save')}</button>}
          </div>
        </form>
      </Modal>
    </>
  )
}
