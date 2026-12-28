import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { settingsService } from '../../../services'
import { useAuth, useNotification } from '../../../contexts'
import { useMobile } from '../../../contexts/MobileContext'
import { usePermission } from '../../../hooks'
import { changedBody, changedKeys, keepNewer, useFieldErrors, useSavePart } from '../../../hooks/useSaveParts'
import { secretRequiredForTarget, smtpSecretTargets } from '../../../lib/secretTarget'
import { fieldMessages, hasRecipient, refusalMessage } from '../fieldChecks'
import { emailBody, readEmail, storedEmail } from '../emailFields'
import { expiryCheckOutcome } from '../expiryCheck'
import { followConsent } from '../smtpAuthorize'
import EmailSection from '../EmailSection'
import SectionWait from '../SectionWait'

const keysOf = (saved, draft) => Object.keys({ ...saved, ...draft })

export default function EmailPanel({ hasPermission }) {
  const { t } = useTranslation()
  const { user } = useAuth()
  const { isMobile } = useMobile()
  const { canWrite } = usePermission()
  const { showSuccess, showError, showInfo, showWarning, showConfirm } = useNotification()
  const { errors, clearError } = useFieldErrors()
  const [mail, setMail] = useState({ draft: null, saved: null })
  const latest = useRef(mail)
  latest.current = mail
  const [error, setError] = useState(null)
  // null until read: alerts that could not be are not editable
  const [alerts, setAlerts] = useState(null)
  const [savedAlerts, setSavedAlerts] = useState(null)
  const [alertsError, setAlertsError] = useState(null)
  const [presets, setPresets] = useState({})
  const [editing, setEditing] = useState(false)
  const [recipient, setRecipient] = useState('')
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState(null)

  const notify = useRef(null)
  notify.current = (e) => showError(refusalMessage(e, t, t('messages.errors.loadFailed.settings')))
  // `sent`: what a save has just stored; any other change, or a newer one, survives the read. `unread(e)`: it is not read again
  const load = useCallback(async (sent, unread) => {
    setError(null)
    try {
      const saved = readEmail((await settingsService.getEmailSettings())?.data)
      setMail((m) => ({ saved, draft: m.draft ? keepNewer(m.draft, sent || m.saved, saved) : saved }))
      return saved
    } catch (e) {
      setError(e)
      if (sent) {
        // Not read again: what was written is what is stored
        setMail((m) => {
          const saved = storedEmail(sent, m.saved)
          return { saved, draft: keepNewer(m.draft, sent, saved) }
        })
        unread?.(e)
      }
      return null
    }
  }, [])
  const loadAlerts = useCallback(async () => {
    setAlertsError(null)
    try {
      const res = await settingsService.getExpiryAlerts()
      setAlerts(res.data || res)
      setSavedAlerts(res.data || res)
    } catch (e) { setAlertsError(e) }
  }, [])
  useEffect(() => {
    load()
    loadAlerts()
    // Optional: the form has its own fallbacks
    settingsService.getSmtpOAuthProviders().then((res) => setPresets(res?.data?.providers || res?.providers || {})).catch(() => {})
  }, [load, loadAlerts])

  const update = (key, value) => {
    clearError(key)
    setMail((m) => ({ ...m, draft: { ...m.draft, [key]: value } }))
  }
  const changed = mail.draft ? changedKeys(mail.draft, mail.saved, keysOf(mail.saved, mail.draft)) : []
  const save = async () => {
    const { draft, saved } = latest.current
    const mayMove = hasPermission('admin:settings')
    const targets = smtpSecretTargets(saved, draft, mayMove)
    if (secretRequiredForTarget(targets.password) || secretRequiredForTarget(targets.oauth)) {
      return { ok: false, message: t('common.secretRequiredForTarget') }
    }
    try {
      await settingsService.updateEmailSettings(emailBody(draft, saved, mayMove))
      let after
      await load(draft, (e) => { after = () => notify.current(e) })
      return { ok: true, after }
    } catch (e) {
      return { ok: false, message: refusalMessage(e, t, t('messages.errors.updateFailed.settings')) }
    }
  }
  useSavePart('email', {
    changed, save,
    check: () => fieldMessages({ settings: mail.draft }, changed, t),
    reset: () => setMail((m) => ({ ...m, draft: m.saved })),
  })

  const alertsChanged = alerts ? changedKeys(alerts, savedAlerts, keysOf(savedAlerts, alerts)).map((k) => `expiry.${k}`) : []
  useSavePart('expiry', {
    changed: alertsChanged,
    check: () => fieldMessages({ expiry: alerts }, alertsChanged, t),
    save: async () => {
      try {
        await settingsService.updateExpiryAlerts(changedBody(alerts, savedAlerts))
        setSavedAlerts(alerts)
        return { ok: true }
      } catch (e) { return { ok: false, message: refusalMessage(e, t, t('common.saveFailed')) } }
    },
    reset: () => setAlerts(savedAlerts),
  })
  const checkAlerts = async () => {
    try {
      const res = await settingsService.checkExpiryAlerts()
      const outcome = expiryCheckOutcome(res.data || res)
      if (outcome.skipped) showInfo(t('settings.expiryCheckSkipped'))
      else if (outcome.undelivered) showError(t('settings.expiryCheckUndelivered', { count: outcome.count, list: outcome.undelivered }))
      else if (outcome.noRecipient) showWarning(t('settings.expiryCheckNoRecipient'))
      else showSuccess(t('settings.expiryCheckResult', { count: outcome.count }))
    } catch (e) { showError(e.message || t('common.error')) }
  }

  // The sender is often an unattended mailbox: the signed-in user by default
  const defaultRecipient = user?.email || mail.draft?.smtp_from_email
  const test = async () => {
    const to = recipient || defaultRecipient
    if (!to) { setTestResult({ success: false, message: t('settings.testRecipientRequired') }); return }
    setTesting(true)
    setTestResult(null)
    try {
      await settingsService.testEmail(to)
      setTestResult({ success: true, message: `${t('settings.testEmailSuccess')} → ${to}` })
      showSuccess(t('messages.success.email.testSent'))
    } catch (e) {
      // `data.error` is a boolean in the API's error bodies: text only when it is one
      const said = typeof e?.data?.error === 'string' ? e.data.error : null
      setTestResult({ success: false, message: e?.data?.message || said || e.message || t('messages.errors.email.testFailed') })
    } finally { setTesting(false) }
  }

  // Changes of the account: the consent runs on what is stored, so they are saved before it
  const oauthDirty = changed.some((k) => k.startsWith('smtp_oauth_') || k === 'smtp_auth_method')
  const pickProvider = (key) => {
    update('smtp_oauth_provider', key)
    const preset = presets[key]
    if (!preset) return
    if (preset.smtp_host) update('smtp_host', preset.smtp_host)
    if (preset.smtp_port) update('smtp_port', preset.smtp_port)
    if (typeof preset.smtp_use_ssl === 'boolean' || typeof preset.smtp_use_tls === 'boolean') {
      update('smtp_security', preset.smtp_use_ssl ? 'ssl' : (preset.smtp_use_tls ? 'starttls' : 'none'))
    }
    // The tenant of each Microsoft variant: a personal account has only one, whose field is hidden
    if (key === 'microsoft') update('smtp_oauth_tenant_id', 'consumers')
    else if (key === 'microsoft365' && !mail.draft.smtp_oauth_tenant_id) update('smtp_oauth_tenant_id', 'common')
  }
  const authorize = async () => {
    try {
      if (oauthDirty) {
        const saved = await save()
        if (!saved.ok) { showError(saved.message); return }
        saved.after?.()
      }
      const res = await settingsService.getSmtpOAuthAuthorizeUrl(mail.draft.smtp_oauth_redirect_uri || '')
      const url = res?.data?.authorize_url || res?.authorize_url
      if (!url) throw new Error(t('settings.smtpOauthFailure'))
      followConsent(url, {
        onEnd: (ok) => {
          if (ok) { showSuccess(t('settings.smtpOauthSuccess')); load() } else showError(t('settings.smtpOauthFailure'))
        },
        onClosed: async () => Boolean((await load())?.has_oauth_refresh_token),
      })
    } catch (e) { showError(e.message || t('settings.smtpOauthFailure')) }
  }
  const turnOn = async () => {
    try {
      await settingsService.updateEmailSettings({ enabled: true })
      showSuccess(t('messages.success.update.settings'))
      await load()
    } catch (e) { showError(e.message || t('messages.errors.updateFailed.settings')) }
  }
  const revoke = async () => {
    const title = t('settings.smtpOauthRevoke')
    if (!await showConfirm(t('settings.smtpOauthRevokeConfirm'), { title, confirmText: title, variant: 'danger' })) return
    try {
      await settingsService.revokeSmtpOAuth()
      showSuccess(t('messages.success.update.settings'))
      load()
    } catch (e) { showError(e.message || t('messages.errors.updateFailed.settings')) }
  }

  if (!mail.draft) return <SectionWait error={error} onRetry={() => load()} />
  return (
    <EmailSection hasPermission={hasPermission} canWrite={canWrite} settings={mail.draft} savedEmail={mail.saved} fieldErrors={errors} updateSetting={update} onTurnOn={turnOn} isMobile={isMobile}
      testRecipient={recipient} setTestRecipient={setRecipient} defaultTestRecipient={defaultRecipient} emailTesting={testing} emailTestResult={testResult} handleTestEmail={test}
      oauthDirty={oauthDirty} applyOAuthProviderPreset={pickProvider} handleSmtpOAuthAuthorize={authorize} handleSmtpOAuthRevoke={revoke}
      expiryAlerts={alerts} expiryAlertsError={alertsError} onReadExpiryAlerts={loadAlerts} expiryStoredOn={Boolean(savedAlerts?.enabled)} expiryWithoutRecipient={Boolean(savedAlerts?.enabled) && !hasRecipient(savedAlerts)}
      setExpiryAlerts={(next) => { clearError('expiry.recipients'); setAlerts(next) }} triggerExpiryCheck={checkAlerts}
      showTemplateEditor={editing} setShowTemplateEditor={setEditing} />
  )
}
