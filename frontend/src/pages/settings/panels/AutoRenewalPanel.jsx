import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { settingsService } from '../../../services'
import { useNotification } from '../../../contexts'
import { changedBody, changedKeys, keepNewer, useFieldErrors, useSavePart } from '../../../hooks/useSaveParts'
import { autoRenewalWaitingMessage } from '../../../lib/autoRenewalWaiting'
import { oldChoiceBody, oldChoiceOf } from '../../../lib/previousVersions'
import { fieldMessages } from '../fieldChecks'
import AutoRenewalSection from '../AutoRenewalSection'
import SectionWait from '../SectionWait'

// The fate of the old certificates is one choice: its days go with « after a number of days » only
const bodyOf = (draft, saved) => {
  const { old_certificate: policy, old_certificate_days: days, ...body } = changedBody(draft, saved)
  return { ...body, ...((policy !== undefined || days !== undefined) && oldChoiceBody(oldChoiceOf(draft))) }
}

export default function AutoRenewalPanel() {
  const { t } = useTranslation()
  const { showSuccess, showError, showInfo } = useNotification()
  const { errors, clearError } = useFieldErrors()
  const [draft, setDraft] = useState(null)
  const [saved, setSaved] = useState(null)
  const [error, setError] = useState(null)
  const [running, setRunning] = useState(false)
  const [result, setResult] = useState(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      const { data } = await settingsService.getAutoRenewalSettings()
      setSaved(data)
      setDraft(data)
    } catch (e) { setError(e) }
  }, [])
  useEffect(() => { load() }, [load])

  const changed = draft ? changedKeys(draft, saved, Object.keys({ ...saved, ...draft })).map((k) => `ar.${k}`) : []
  useSavePart('ar', {
    changed,
    check: () => fieldMessages({ ar: draft }, changed, t),
    save: async () => {
      try {
        const stored = { ...draft, ...(await settingsService.updateAutoRenewalSettings(bodyOf(draft, saved))).data }
        setSaved(stored)
        // Typed meanwhile: kept, still to save
        setDraft((now) => keepNewer(now, draft, stored))
        return { ok: true }
      } catch (e) { return { ok: false, message: e.message || t('settings.autoRenewalSettingsFailed') } }
    },
    reset: () => setDraft(saved),
  })

  const runNow = async () => {
    setRunning(true)
    setResult(null)
    try {
      const stats = (await settingsService.runAutoRenewalNow()).data || {}
      const done = t('settings.autoRenewalRunSuccess', { renewed: stats.renewed || 0, failed: stats.failed || 0 })
      showSuccess(done)
      const waiting = autoRenewalWaitingMessage(stats.waiting, t)
      if (waiting) showInfo(waiting)
      setResult({ ok: !stats.failed, text: waiting ? `${done}. ${waiting}` : done })
    } catch (e) {
      const text = e.message || t('settings.autoRenewalRunFailed')
      setResult({ ok: false, text })
      showError(text)
    } finally { setRunning(false) }
  }

  if (!draft) return <SectionWait error={error} onRetry={load} />
  return (
    <AutoRenewalSection arSettings={draft} fieldErrors={errors} arRunning={running} arRunResult={result} handleArRunNow={runNow}
      setArSettings={(next) => { clearError('ar.days_before_expiry'); clearError('ar.old_certificate_days'); setDraft(next) }} />
  )
}
