import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { settingsService } from '../../../services'
import { useNotification } from '../../../contexts'
import { changedBody, changedKeys, keepNewer, useFieldErrors, useSavePart } from '../../../hooks/useSaveParts'
import { useSettingsDraft } from '../useSettingsDraft'
import { fieldMessages } from '../fieldChecks'
import AuditSection from '../AuditSection'
import SectionWait from '../SectionWait'

export default function AuditPanel({ hasPermission }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const { settings, error, load, update, fieldErrors } = useSettingsDraft()
  const { clearError } = useFieldErrors()
  const [draft, setDraft] = useState(null)
  const [saved, setSaved] = useState(null)
  const [syslogError, setSyslogError] = useState(null)
  const [testing, setTesting] = useState(false)
  const [result, setResult] = useState(null)

  const loadSyslog = useCallback(async () => {
    setSyslogError(null)
    try {
      const response = await settingsService.getSyslogConfig()
      setSaved(response.data || response)
      setDraft(response.data || response)
    } catch (e) { setSyslogError(e) }
  }, [])
  useEffect(() => { loadSyslog() }, [loadSyslog])

  const changed = draft ? changedKeys(draft, saved, Object.keys({ ...saved, ...draft })).map((k) => `syslog.${k}`) : []
  useSavePart('syslog', {
    changed,
    // Server and port are checked together: turning the forwarding on needs both
    check: () => fieldMessages({ syslog: draft }, ['syslog.host', 'syslog.port'], t),
    save: async () => {
      try {
        const body = changedBody(draft, saved)
        // The framing shown goes with another transport: the server would pick that transport's own
        const response = await settingsService.updateSyslogConfig('protocol' in body || 'tls' in body ? { ...body, framing: draft.framing } : body)
        const stored = { ...draft, ...response?.data }
        setSaved(stored)
        setDraft((now) => keepNewer(now, draft, stored))
        return { ok: true }
      } catch (e) { return { ok: false, message: e.message || t('settings.syslogSaveFailed') } }
    },
    reset: () => setDraft(saved),
  })

  // The test sends to the saved forwarding; its result stays beside the button
  const test = async () => {
    if (!saved.enabled || !saved.host) {
      setResult({ ok: false, text: t('settings.syslogTestOff') })
      return
    }
    setTesting(true)
    try {
      const text = (await settingsService.testSyslog()).message || t('settings.syslogTestSuccess')
      setResult({ ok: true, text })
      showSuccess(text)
    } catch (e) {
      const text = e.message || t('settings.syslogTestFailed')
      setResult({ ok: false, text })
      showError(text)
    } finally {
      setTesting(false)
    }
  }

  if (!settings || !draft) return <SectionWait error={error || syslogError} onRetry={() => { if (error) load(); if (syslogError) loadSyslog() }} />
  return (
    <AuditSection settings={settings} fieldErrors={fieldErrors} updateSetting={update} hasPermission={hasPermission} syslogConfig={draft}
      updateSyslogConfig={(key, value) => { clearError(`syslog.${key}`); setResult(null); setDraft((d) => ({ ...d, [key]: value })) }}
      syslogTesting={testing} syslogTestResult={result} handleTestSyslog={test} />
  )
}
