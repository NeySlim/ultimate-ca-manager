/** The question asked before a form with changes pending is left: keep editing, throw them away, or save first. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLeaveGuard } from '../../hooks/useLeaveGuard'
import { AtelierDialog } from './AtelierDialog'
import { Btn } from './Btn'
import { Icon } from './Icon'

// The fields a bar and the question name; the others are counted
const NAMED = 3
export const namedFields = (labels, t) => (
  [labels.slice(0, NAMED).join(', '), labels.length > NAMED && t('settings.save.more', { count: labels.length - NAMED })].filter(Boolean).join(' '))

/**
 * @param {object} p.leave  useLeaveGuard
 * @param {string[]} p.labels  the names of what is pending
 * @param {() => Promise<boolean>} [p.onSave]  whether it was saved: a refusal stays on the form
 * @param {() => void} [p.onDiscard]
 */
export function LeaveQuestion({ leave, labels, refusal, onSave, onDiscard }) {
  const { t } = useTranslation()
  const [saving, setSaving] = useState(false)
  if (!leave.blocked) return null
  const saveFirst = async () => {
    setSaving(true)
    const saved = await onSave()
    setSaving(false)
    if (saved) leave.proceed()
    else leave.stay()
  }
  return (
    <AtelierDialog size="narrow" title={t('settings.leave.title')} onClose={leave.stay} testId="leave-form">
      <p>{t('settings.leave.text', { fields: namedFields(labels, t) })}</p>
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
