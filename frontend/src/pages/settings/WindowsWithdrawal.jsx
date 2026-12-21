import { useState, useEffect, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Pill } from '../../components/atelier'
import { Modal, ModalActions, Notice } from '../../components/atelier/Form'
import { SettingsGroup } from '../../components/atelier/SettingsView'
import { windowsProfilesService } from '../../services'
import { useNotification } from '../../contexts'

/**
 * Withdraw Windows enrollment (#511): offered once no profile remains and a switch, the SPN or a
 * template flag is left. The flagged templates come ticked; only the ticked ones are cleared.
 * Not offered when only template flags are left and the account cannot clear them.
 * `reloadKey` reads the state again; `onWithdrawn` hears that the shared settings changed.
 */
export default function WindowsWithdrawal({ hasPermission, reloadKey, onWithdrawn }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning } = useNotification()
  const [info, setInfo] = useState(null)
  const [open, setOpen] = useState(false)
  const [ticked, setTicked] = useState([])
  const [busy, setBusy] = useState(false)
  // The scopes of the three switches it turns off, as the shared settings ask them
  const canWithdraw = ['write:xcep', 'write:wstep', 'write:kerberos'].every((p) => hasPermission(p))
  // Clearing flags needs the list, which only read:templates receives
  const canClearTemplates = hasPermission('write:templates') && hasPermission('read:templates')

  const load = useCallback(async () => {
    try {
      const response = await windowsProfilesService.getWithdrawal()
      setInfo(response.data)
    } catch (error) {
      showError(error.message || t('messages.errors.loadFailed.generic'))
    }
  }, [showError, t])

  useEffect(() => { load() }, [load, reloadKey])

  if (!info || info.profiles > 0) return null
  if (!info.settings_left && !info.templates_flagged) return null
  // Named only with read:templates; without it the API gives their count alone
  const templates = info.templates || []

  const start = () => {
    setTicked(canClearTemplates ? templates.map((tpl) => tpl.id) : [])
    setOpen(true)
  }
  const toggle = (id) => setTicked((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))

  const withdraw = async () => {
    setBusy(true)
    try {
      const response = await windowsProfilesService.withdraw(ticked)
      if (response.data?.listener_reload === 'failed') showWarning(response.message)
      else showSuccess(t('xcepWstep.withdraw.done'))
      setOpen(false)
      onWithdrawn?.()
      load()
    } catch (error) {
      showError(error.message || t('xcepWstep.withdraw.failed'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <SettingsGroup legend={t('xcepWstep.withdraw.title')} hint={t('xcepWstep.withdraw.description')} grid={false} wide>
        {info.templates_flagged > 0 && (
          <Notice tone="warn">{t('xcepWstep.withdraw.templatesLeft', { count: info.templates_flagged })}</Notice>
        )}
        {canWithdraw && (info.settings_left || canClearTemplates) && (
          <div className="settings-actions">
            <Btn tone="danger" icon="close" onClick={start}>{t('xcepWstep.withdraw.action')}</Btn>
          </div>
        )}
      </SettingsGroup>

      <Modal open={open} onClose={() => { if (!busy) setOpen(false) }} title={t('xcepWstep.withdraw.title')} testId="windows-withdrawal">
        <p>{t('xcepWstep.withdraw.effects')}</p>
        {templates.length > 0 ? (
          <>
            <p>{t('xcepWstep.withdraw.templatesIntro')}</p>
            {!canClearTemplates && <Notice tone="warn">{t('xcepWstep.withdraw.templatesNeedWrite')}</Notice>}
            <div className="columns-list">
              {templates.map((tpl) => (
                <label key={tpl.id} className="checkbox-line">
                  <input type="checkbox" checked={ticked.includes(tpl.id)} disabled={!canClearTemplates || busy}
                    onChange={() => toggle(tpl.id)} />
                  {tpl.name}
                  {tpl.autoenroll_enabled && <> <Pill label={t('templates.autoenrollBadge')} /></>}
                  {tpl.ad_derived_subject && <> <Pill label={t('templates.adDerivedBadge')} /></>}
                  {tpl.loses_cn_pattern && ticked.includes(tpl.id) && <> <Pill tone="warn" label={t('xcepWstep.withdraw.losesCnPattern')} /></>}
                </label>
              ))}
            </div>
          </>
        ) : info.templates_flagged > 0 ? (
          <Notice tone="warn">{t('xcepWstep.withdraw.templatesLeft', { count: info.templates_flagged })}</Notice>
        ) : (
          <p className="small muted">{t('xcepWstep.withdraw.noTemplates')}</p>
        )}
        <ModalActions>
          <button type="button" className="btn" data-action="close-modal" disabled={busy || undefined} onClick={() => setOpen(false)}>{t('common.cancel')}</button>
          <button type="button" className="btn danger" data-write="true" disabled={busy || undefined} onClick={withdraw}>{t('xcepWstep.withdraw.confirm')}</button>
        </ModalActions>
      </Modal>
    </>
  )
}
