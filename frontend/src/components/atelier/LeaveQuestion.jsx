/** The question asked before a form with changes pending is left: keep editing, throw them away, or save first. */
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLeaveGuard } from '../../hooks/useLeaveGuard'
import { AtelierDialog } from './AtelierDialog'
import { Btn } from './Btn'
import { Icon } from './Icon'

// The fields a bar and the question name; the others are counted
const NAMED = 3
export const namedFields = (labels, t) => (
  [labels.slice(0, NAMED).join(', '), labels.length > NAMED && t('settings.save.more', { count: labels.length - NAMED })].filter(Boolean).join(' '))

// A form is saved again while something typed during the save is left; one that never settles keeps its page
const SAVES = 4

/** Waits until what was set before the call is on screen; false once the component is gone. */
function useDrawn() {
  const [turn, setTurn] = useState(0)
  const there = useRef(true)
  const waiting = useRef(null)
  const tell = () => { waiting.current?.(there.current); waiting.current = null }
  useEffect(tell, [turn])
  useEffect(() => {
    there.current = true
    return () => { there.current = false; tell() }
  }, [])
  return () => (there.current ? new Promise((resolve) => { waiting.current = resolve; setTurn((n) => n + 1) }) : Promise.resolve(false))
}

/**
 * @param {object} p.leave  useLeaveGuard
 * @param {string[]} p.labels  the names of what is pending
 * @param {() => Promise<boolean>} [p.onSave]  whether it was saved: a refusal stays on the form
 * @param {() => boolean} [p.pending]  whether something is still to save; the guard's own `active` by default
 * @param {() => void} [p.onDiscard]
 */
export function LeaveQuestion({ leave, labels, refusal, onSave, onDiscard, pending = () => leave.active }) {
  const { t } = useTranslation()
  const [saving, setSaving] = useState(false)
  const drawn = useDrawn()
  const latest = useRef(null)
  latest.current = { leave, onSave, pending }
  // Nothing pending but a save under way: it is what was last pending that is being saved
  const named = useRef(labels)
  if (labels.length) named.current = labels
  if (!leave.blocked) return null
  // The save heard may be one already running, without what was typed since: left only once nothing is pending
  const saveAll = async () => {
    for (let i = 0; i < SAVES; i += 1) {
      if (!await latest.current.onSave()) return false
      if (!await drawn() || !latest.current.pending()) return true
    }
    return false
  }
  const saveFirst = async () => {
    setSaving(true)
    const saved = await saveAll()
    setSaving(false)
    const { leave: now } = latest.current
    if (saved && now.blocked) now.proceed()
    else now.stay()
  }
  return (
    <AtelierDialog size="narrow" title={t('settings.leave.title')} onClose={leave.stay} testId="leave-form">
      <p>{t('settings.leave.text', { fields: namedFields(named.current, t) })}</p>
      {refusal && <p className="field-error"><Icon name="warning" /><span>{refusal}</span></p>}
      <div className="modal-actions">
        <button type="button" className="btn" data-autofocus="" disabled={saving || undefined} onClick={leave.stay}>{t('settings.leave.stay')}</button>
        <Btn tone="danger" write={false} disabled={saving || undefined} onClick={() => { onDiscard?.(); leave.proceed() }}>{t('settings.leave.discard')}</Btn>
        {onSave && <Btn tone="primary" disabled={saving || undefined} onClick={saveFirst}>{saving ? t('sectioned.saving') : t('settings.leave.save')}</Btn>}
      </div>
    </AtelierDialog>
  )
}

/** The question of a form drawn only while it has something pending. */
export function PendingLeave(p) {
  return <LeaveQuestion leave={useLeaveGuard(true)} {...p} />
}

export default LeaveQuestion
