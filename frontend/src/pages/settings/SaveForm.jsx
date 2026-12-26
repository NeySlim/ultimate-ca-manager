/**
 * The form of a section: its fields, a bar that comes with the first change (what changed, undo, save) in the page head, and
 * the question asked before it is left with something pending or refused.
 */
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AtelierDialog, Btn, HeadBar, Icon } from '../../components/atelier'
import { useNotification } from '../../contexts'
import { SaveFormContext, useSaveFormState } from '../../hooks/useSaveParts'
import { useLeaveGuard } from '../../hooks/useLeaveGuard'
import { changedLabels } from './fieldLabels'
import { revealField } from './revealField'
import '../../components/settings/settings.css'

// The fields the bar and the question name; the others are counted
const NAMED = 3
// Enter saves from a text field; these take it for themselves
const NO_ENTER_SAVE = ['checkbox', 'radio', 'button', 'submit', 'reset', 'file', 'range', 'search', 'color']

export default function SaveForm({ children }) {
  const { t } = useTranslation()
  const { showSuccess } = useNotification()
  const root = useRef(null)
  const { context, changed, errors, refusal, saving, save, reset } = useSaveFormState({ fallbackMessage: t('messages.errors.updateFailed.settings') })
  const dirty = changed.length > 0
  const leave = useLeaveGuard(dirty)
  const [announce, setAnnounce] = useState('')
  const [refused, setRefused] = useState(0)

  const labels = changedLabels(changed, t)
  const fields = [labels.slice(0, NAMED).join(', '), labels.length > NAMED && t('settings.save.more', { count: labels.length - NAMED })].filter(Boolean).join(' ')

  // The bar goes with the last change: the focus it held goes to the section's title, else the page's
  const inBar = () => Boolean(document.activeElement?.closest?.('.settings-savebar'))
  const leaveBar = () => {
    const title = root.current?.querySelector('h2[tabindex]') || document.getElementById('main-title')
    title?.focus({ preventScroll: true })
  }
  const run = async () => {
    // Read before the save: its button, disabled meanwhile, loses the focus
    const held = inBar()
    const outcome = await save()
    if (outcome === 'saved') {
      if (held) leaveBar()
      setAnnounce('')
      showSuccess(t('sectioned.savedToast'))
    } else if (outcome === 'invalid') setRefused((n) => n + 1)
    return outcome
  }
  const undo = () => { if (inBar()) leaveBar(); reset(); setAnnounce('') }

  const count = Object.keys(errors).length
  useEffect(() => {
    if (!refused) return
    setAnnounce(t('sectioned.fieldsToCorrect', { count }))
    const field = root.current?.querySelector('[aria-invalid="true"]')
    if (field) revealField(field)
  }, [refused]) // eslint-disable-line react-hooks/exhaustive-deps

  const saveOnEnter = (e) => {
    const field = e.target
    if (e.key !== 'Enter' || e.defaultPrevented || e.isComposing || e.shiftKey || e.ctrlKey || e.metaKey || e.altKey) return
    if (field.tagName !== 'INPUT' || NO_ENTER_SAVE.includes(field.type) || field.closest('dialog')) return
    e.preventDefault()
    if (dirty) run()
  }

  return (
    <SaveFormContext.Provider value={context}>
      <div className="settings-form" ref={root} onKeyDown={saveOnEnter}>
        {children}
        <HeadBar>
          {(head) => dirty && (
            <div className={head ? 'settings-savebar dirty in-head' : 'settings-savebar dirty'} id="settings-savebar" role="group" aria-label={t('sectioned.pendingTitle')}>
              <p className="settings-state" id="settings-state" title={refusal || fields}>
                <Icon name="warning" />
                <span className="settings-state-text" role={refusal ? 'alert' : undefined}>
                  <strong>{t(refusal ? 'sectioned.saveFailedTitle' : 'sectioned.pendingTitle')}</strong>{t('work.sep')}{refusal || fields}
                </span>
              </p>
              <span className="settings-save-buttons">
                <button type="button" className="btn" id="settings-reset" disabled={saving || undefined} onClick={undo}>{t('sectioned.undo')}</button>
                <Btn tone="primary" id="settings-save" icon="check" disabled={saving || undefined} onClick={run}>
                  {saving ? t('sectioned.saving') : t('common.save')}
                </Btn>
              </span>
            </div>
          )}
        </HeadBar>
        <p className="sr-only" id="settings-announce" role="status" aria-live="polite">{announce}</p>
      </div>
      {leave.blocked && (
        <AtelierDialog size="narrow" title={t('settings.leave.title')} onClose={leave.stay} testId="leave-form">
          <p>{t('settings.leave.text', { fields })}</p>
          {refusal && <p className="field-error"><Icon name="warning" /><span>{refusal}</span></p>}
          <div className="modal-actions">
            <button type="button" className="btn" data-autofocus="" disabled={saving || undefined} onClick={leave.stay}>{t('settings.leave.stay')}</button>
            <Btn tone="danger" write={false} disabled={saving || undefined} onClick={() => { reset(); leave.proceed() }}>{t('settings.leave.discard')}</Btn>
            <Btn tone="primary" disabled={saving || undefined}
              onClick={async () => { if (await run() === 'saved') leave.proceed(); else leave.stay() }}>
              {saving ? t('sectioned.saving') : t('settings.leave.save')}
            </Btn>
          </div>
        </AtelierDialog>
      )}
    </SaveFormContext.Provider>
  )
}
