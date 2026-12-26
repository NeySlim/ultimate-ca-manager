/**
 * The form of a section: its fields, a bar that comes with the first change (what changed, undo, save) in the page head, and
 * the question asked before it is left with something pending or refused.
 */
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, HeadBar, Icon, LeaveQuestion, namedFields } from '../../components/atelier'
import { useNotification } from '../../contexts'
import { SaveFormContext, useSaveFormState } from '../../hooks/useSaveParts'
import { useLeaveGuard } from '../../hooks/useLeaveGuard'
import { changedLabels } from './fieldLabels'
import { revealField } from './revealField'
import '../../components/settings/settings.css'

// Enter saves from a text field; these take it for themselves
const NO_ENTER_SAVE = ['checkbox', 'radio', 'button', 'submit', 'reset', 'file', 'range', 'search', 'color']

export default function SaveForm({ children }) {
  const { t } = useTranslation()
  const { showSuccess } = useNotification()
  const root = useRef(null)
  const { context, changed, errors, refusal, saving, save, tellAfter, reset, pending } = useSaveFormState({ fallbackMessage: t('messages.errors.updateFailed.settings') })
  const dirty = changed.length > 0
  // While a save runs too: a field put back is about to be stored as it was sent
  const leave = useLeaveGuard(dirty || saving)
  const [announce, setAnnounce] = useState('')
  const [refused, setRefused] = useState(0)

  const labels = changedLabels(changed, t)
  const fields = namedFields(labels, t)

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
    tellAfter()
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
      <LeaveQuestion leave={leave} labels={labels} pending={pending} refusal={refusal} onSave={async () => await run() === 'saved'} onDiscard={reset} />
    </SaveFormContext.Provider>
  )
}
