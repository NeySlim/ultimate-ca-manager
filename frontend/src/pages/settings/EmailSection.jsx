import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useNotification } from '../../contexts'
import { useClipboard } from '../../hooks/useClipboard'
import { Btn, Pill, Notice } from '../../components/atelier'
import { Input, NumberInput, SecretInput, Select, ToggleSwitch, SegmentedField, ListInput } from '../../components/atelier/Form'
import { SettingsGroup, SettingsTest } from '../../components/atelier/SettingsView'
import EmailTemplateDialog from './EmailTemplateDialog'
import { secretInputProps, smtpSecretTargets } from '../../lib/secretTarget'
import { useRefocusAfter } from '../../hooks/useRefocus'
import { shownNumber, typedNumber } from './numberFields'
import AdminLockLabel from './AdminLockLabel'
import SectionWait from './SectionWait'

const OAUTH_CONSOLES = {
  google: { consoleUrl: 'https://console.cloud.google.com/apis/credentials', consoleLabel: 'Google Cloud Console → APIs & Services → Credentials' },
  microsoft: { consoleUrl: 'https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade', consoleLabel: 'Azure Portal → App registrations' },
  microsoft365: { consoleUrl: 'https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade', consoleLabel: 'Azure Portal → App registrations' },
}
const ALERT_DAYS = [90, 60, 30, 14, 7, 3, 1]
// Moving off a CA takes months: its thresholds start a year ahead
const CA_ALERT_DAYS = [365, 180, 90, 30, 14, 7, 1]
const toggled = (days, d) => (days.includes(d) ? days.filter((x) => x !== d) : [...days, d].sort((a, b) => b - a))
const isEmail = (v) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v)

export default function EmailSection({ hasPermission, settings, fieldErrors = {}, savedEmail, updateSetting, onTurnOn, canWrite, isMobile, testRecipient = '', setTestRecipient, emailTestResult, emailTesting, handleTestEmail, defaultTestRecipient, oauthDirty, applyOAuthProviderPreset, handleSmtpOAuthAuthorize, handleSmtpOAuthRevoke, expiryAlerts, expiryAlertsError, onReadExpiryAlerts, expiryWithoutRecipient = false, expiryStoredOn = false, setExpiryAlerts, triggerExpiryCheck, showTemplateEditor, setShowTemplateEditor }) {
  const { t } = useTranslation()
  const testButton = useRef(null)
  useRefocusAfter(emailTesting, testButton)
  const secretTargets = smtpSecretTargets(savedEmail, settings, hasPermission ? hasPermission('admin:settings') : true)
  const { showSuccess } = useNotification()
  const { copy } = useClipboard()
  const method = settings.smtp_auth_method
  const provider = settings.smtp_oauth_provider || 'google'
  const oauth = (key) => (e) => updateSetting(key, e.target.value)
  // Where mail and its reset links go: the API moves it for admin:settings only
  const locked = hasPermission ? !hasPermission('admin:settings') : false
  const lockedLabel = (key) => <AdminLockLabel text={t(key)} locked={locked} mockup />
  const defaultRedirect = `${typeof window !== 'undefined' ? window.location.origin : ''}/api/v2/settings/email/oauth/callback`
  return (
    <>
      <SettingsGroup legend={t('settings.smtpConfig')}>
        {savedEmail?.smtp_host && savedEmail.enabled === false && (
          <Notice tone="warn" role="status">
            {t('settings.emailOff')}{' '}
            {canWrite('settings') && <Btn write onClick={onTurnOn}>{t('protocols.status.turnOn')}</Btn>}
          </Notice>
        )}
        {savedEmail?.smtp_host && !savedEmail.smtp_port && <Notice tone="warn" role="status">{t('settings.emailNoPort')}</Notice>}
        {savedEmail?.smtp_host && !savedEmail.smtp_from_email?.trim() && <Notice tone="warn" role="status">{t('settings.emailNoSender')}</Notice>}
        <Input id="set-smtp_host" label={lockedLabel('settings.smtpHost')} disabled={locked} value={settings.smtp_host || ''}
          onChange={(e) => updateSetting('smtp_host', e.target.value)} placeholder={t('settings.smtpHostPlaceholder')} />
        <NumberInput id="set-smtp_port" label={lockedLabel('settings.smtpPort')} disabled={locked} value={shownNumber(settings.smtp_port)}
          onChange={(e) => updateSetting('smtp_port', typedNumber(e))} error={fieldErrors.smtp_port} hint={t('settings.smtpSecurityHint')} />
        <Select id="set-smtp_security" short label={lockedLabel('settings.smtpSecurity')} disabled={locked} value={settings.smtp_security}
          onChange={(mode) => updateSetting('smtp_security', mode)}
          options={[['starttls', 'smtpSecurityStarttls'], ['ssl', 'smtpSecuritySsl'], ['none', 'smtpSecurityNone']]
            .map(([value, labelKey]) => ({ value, label: t(`settings.${labelKey}`) }))} />
        <Input id="set-smtp_from_email" label={lockedLabel('settings.fromEmail')} disabled={locked} type="email" value={settings.smtp_from_email || ''}
          onChange={(e) => updateSetting('smtp_from_email', e.target.value)} error={fieldErrors.smtp_from_email}
          placeholder={t('settings.fromEmailPlaceholder')} />
        <Select id="set-smtp_auth_method" label={lockedLabel('settings.smtpAuthMethod')} disabled={locked} value={method}
          onChange={(next) => updateSetting('smtp_auth_method', next)}
          options={['password', 'oauth2', 'none'].map((value) => ({ value, label: t(`settings.smtpAuthMethod_${value}`) }))} />
        <Select id="set-smtp_content_type" label={t('settings.emailFormat')} value={settings.smtp_content_type}
          onChange={(fmt) => updateSetting('smtp_content_type', fmt)}
          options={['html', 'text', 'both'].map((value) => ({ value, label: t(`settings.emailFormat_${value}`) }))} />
        {/* Authentication: what the chosen method asks */}
        {method === 'none' && <Notice>{t('settings.smtpNoAuthHint')}</Notice>}
        {/* Saving without authentication deletes the stored OAuth2 credentials (api/v2/settings/email) */}
        {method === 'none' && (settings.has_oauth_client_secret || settings.has_oauth_refresh_token) && (
          <Notice tone="warn">{t('settings.smtpNoAuthClearsOauth')}</Notice>
        )}
        {method === 'password' && (
          <>
            <Input id="set-smtp_username" label={lockedLabel('settings.smtpUsername')} disabled={locked} value={settings.smtp_username || ''}
              onChange={(e) => updateSetting('smtp_username', e.target.value)} />
            <SecretInput id="set-smtp_password" label={t('settings.smtpPassword')}
              value={settings.smtp_password === '********' ? '' : (settings.smtp_password || '')}
              onChange={(e) => updateSetting('smtp_password', e.target.value)} hasExistingValue={settings.smtp_password === '********'}
              {...secretInputProps(t, secretTargets.password)} />
          </>
        )}
        {method === 'oauth2' && (
          <>
            {/* Mailbox / username (XOAUTH2 uses email address as user) */}
            <Input id="set-smtp_username" label={lockedLabel('settings.smtpUsername')} disabled={locked} value={settings.smtp_username || ''}
              onChange={(e) => updateSetting('smtp_username', e.target.value)} />
            {/* Provider: a preset that fills the endpoints */}
            <SegmentedField id="set-smtp_oauth_provider" label={lockedLabel('settings.smtpOauthProvider')} disabled={locked}
              options={['google', 'microsoft', 'microsoft365', 'custom'].map((p) => ({ value: p, label: t(`settings.smtpOauthProvider_${p}`) }))}
              pressed={(p) => provider === p} onPick={applyOAuthProviderPreset} />
            {OAUTH_CONSOLES[provider] && (
              <Notice>
                <strong>{t(`settings.smtpOauthSetup_${provider}_title`)}</strong>{' '}
                <span className="pre-line">{t(`settings.smtpOauthSetup_${provider}_steps`)}</span>{' '}
                <a className="text-link" href={OAUTH_CONSOLES[provider].consoleUrl} target="_blank" rel="noopener noreferrer">
                  {OAUTH_CONSOLES[provider].consoleLabel} ↗
                </a>
              </Notice>
            )}
            {provider === 'microsoft365' && (
              <Input id="set-smtp_oauth_tenant_id" label={lockedLabel('settings.smtpOauthTenant')} disabled={locked} value={settings.smtp_oauth_tenant_id || ''}
                onChange={oauth('smtp_oauth_tenant_id')} placeholder="common" hint={t('settings.smtpOauthTenantHintM365')} />
            )}
            <Input id="set-smtp_oauth_client_id" label={lockedLabel('settings.smtpOauthClientId')} disabled={locked} value={settings.smtp_oauth_client_id || ''}
              onChange={oauth('smtp_oauth_client_id')} />
            <SecretInput id="set-smtp_oauth_client_secret" label={t('settings.smtpOauthClientSecret')}
              value={settings.smtp_oauth_client_secret === '********' ? '' : (settings.smtp_oauth_client_secret || '')}
              onChange={oauth('smtp_oauth_client_secret')} hasExistingValue={settings.has_oauth_client_secret}
              {...secretInputProps(t, secretTargets.oauth)} />
            {provider === 'custom' && (
              <>
                <Input id="set-smtp_oauth_authorize_url" label={lockedLabel('settings.smtpOauthAuthorizeUrl')} disabled={locked} value={settings.smtp_oauth_authorize_url || ''}
                  onChange={oauth('smtp_oauth_authorize_url')} />
                <Input id="set-smtp_oauth_token_url" label={lockedLabel('settings.smtpOauthTokenUrl')} disabled={locked} value={settings.smtp_oauth_token_url || ''}
                  onChange={oauth('smtp_oauth_token_url')} />
                <Input id="set-smtp_oauth_scope" label={t('settings.smtpOauthScope')} value={settings.smtp_oauth_scope || ''}
                  onChange={oauth('smtp_oauth_scope')} />
              </>
            )}
            <Input id="set-smtp_oauth_redirect_uri" full label={lockedLabel('settings.smtpOauthRedirectUri')} disabled={locked} value={settings.smtp_oauth_redirect_uri || ''}
              onChange={oauth('smtp_oauth_redirect_uri')} placeholder={defaultRedirect} hint={t('settings.smtpOauthRedirectUriHint')} />
            <div className="settings-actions">
              <Btn disabled={locked || undefined} onClick={() => updateSetting('smtp_oauth_redirect_uri', defaultRedirect)}>
                {t('settings.smtpOauthRedirectUriUseDefault')}
              </Btn>
              <Btn tone="quiet" icon="copy" disabled={!settings.smtp_oauth_redirect_uri}
                onClick={async () => {
                  const val = settings.smtp_oauth_redirect_uri || ''
                  // Plain HTTP has no async clipboard API: only say it was copied once it really was.
                  if (val && await copy(val)) showSuccess(t('common.copiedToClipboard'))
                }}>
                {t('common.copy')}
              </Btn>
            </div>
            {/* Unverified-app warning notice, only shown before authorization */}
            {!settings.has_oauth_refresh_token && ['google', 'microsoft', 'microsoft365'].includes(provider) && (
              <Notice tone="warn"><strong>{t('settings.smtpOauthUnverifiedTitle')}</strong>{' '}{t('settings.smtpOauthUnverifiedBody')}</Notice>
            )}
            {/* Authorization status and actions */}
            <div className="settings-actions">
              <Pill tone={settings.has_oauth_refresh_token ? 'good' : 'muted'}
                label={settings.has_oauth_refresh_token ? t('settings.smtpOauthStatusAuthorized') : t('settings.smtpOauthStatusNotAuthorized')} />
              <Btn tone="primary" icon="key" onClick={handleSmtpOAuthAuthorize} disabled={locked || !settings.smtp_oauth_client_id}
                title={oauthDirty ? t('settings.smtpOauthAutoSaveHint') : undefined}>
                {oauthDirty ? t('settings.smtpOauthSaveAndAuthorize') : t('settings.smtpOauthAuthorize')}
              </Btn>
              {settings.has_oauth_refresh_token && (
                <Btn tone="danger" icon="block" onClick={handleSmtpOAuthRevoke}>{t('settings.smtpOauthRevoke')}</Btn>
              )}
            </div>
          </>
        )}
      </SettingsGroup>

      {/* The test sends through the saved relay */}
      {canWrite('settings') && settings.smtp_host && (
        <SettingsTest id="email" label={t('settings.testEmail')} onTest={handleTestEmail} busy={emailTesting} buttonRef={testButton}
          result={emailTestResult ? { ok: emailTestResult.success, text: emailTestResult.message } : null} hint={t('settings.testEmailSavedHint')}>
          <Input id="set-test_recipient" label={t('settings.testRecipient')} type="email" value={testRecipient}
            onChange={(e) => setTestRecipient(e.target.value)} placeholder={defaultTestRecipient || 'admin@example.com'} />
        </SettingsTest>
      )}

      <SettingsGroup legend={t('settings.expiryAlerts')}>
        {!settings.smtp_host && <p className="group-hint">{t('settings.smtpRequiredForAlerts')}</p>}
        {/* No server: alerts stored on can still be switched off */}
        {!settings.smtp_host && !expiryStoredOn ? null : !expiryAlerts ? (
          <div className="field full"><SectionWait id="expiry" error={expiryAlertsError} onRetry={onReadExpiryAlerts} /></div>
        ) : (
          <>
            {/* The stored state, not the draft: on with no address sends nothing */}
            {expiryWithoutRecipient && <Notice tone="warn">{t('settings.expiryAlertsNoRecipient')}</Notice>}
            <ToggleSwitch id="set-expiry_enabled" checked={expiryAlerts.enabled}
              onChange={(val) => setExpiryAlerts((prev) => ({ ...prev, enabled: val }))} label={t('settings.enableExpiryAlerts')} />
            {/* Alerts off: their thresholds, recipients and options wait, greyed, for the switch */}
            <SegmentedField id="set-expiry_alert_days" label={t('settings.alertDays')} hint={t('settings.alertDaysHelp')} disabled={!expiryAlerts.enabled}
              options={ALERT_DAYS.map((d) => ({ value: d, label: t('time.short.days', { count: d }) }))}
              pressed={(d) => expiryAlerts.alert_days.includes(d)}
              onPick={(d) => setExpiryAlerts((prev) => ({ ...prev, alert_days: toggled(prev.alert_days, d) }))} />
            <SegmentedField id="set-expiry_ca_alert_days" label={t('settings.caAlertDays')} hint={t('settings.caAlertDaysHelp')} disabled={!expiryAlerts.enabled}
              options={CA_ALERT_DAYS.map((d) => ({ value: d, label: t('time.short.days', { count: d }) }))}
              pressed={(d) => (expiryAlerts.ca_alert_days || []).includes(d)}
              onPick={(d) => setExpiryAlerts((prev) => ({ ...prev, ca_alert_days: toggled(prev.ca_alert_days || [], d) }))} />
            <ListInput id="set-expiry_recipients" full label={t('settings.alertRecipients')} value={expiryAlerts.recipients || []} disabled={!expiryAlerts.enabled}
              onChange={(list) => setExpiryAlerts((prev) => ({ ...prev, recipients: list }))} validate={isEmail}
              invalidMessage={(bad) => t('settings.alertRecipientsInvalid', { list: bad.join(', ') })}
              placeholder={t('settings.alertRecipientsPlaceholder')} hint={t('settings.alertRecipientsHint')}
              {...(fieldErrors['expiry.recipients'] && { error: fieldErrors['expiry.recipients'] })} />
            <ToggleSwitch id="set-expiry_include_revoked" checked={expiryAlerts.include_revoked} disabled={!expiryAlerts.enabled}
              onChange={(val) => setExpiryAlerts((prev) => ({ ...prev, include_revoked: val }))} label={t('settings.includeRevoked')} />
            <ToggleSwitch id="set-expiry_exclude_acme" checked={!!expiryAlerts.exclude_acme} disabled={!expiryAlerts.enabled}
              onChange={(val) => setExpiryAlerts((prev) => ({ ...prev, exclude_acme: val }))} label={t('settings.excludeAcme')}
              description={t('settings.excludeAcmeDesc')} />
            {canWrite('settings') && settings.smtp_host && (
              <div className="settings-actions">
                <Btn icon="bell" onClick={triggerExpiryCheck}>{t('settings.checkNow')}</Btn>
              </div>
            )}
          </>
        )}
      </SettingsGroup>

      {/* The group's legend names the template: its sentence and its button under it, the name not said twice */}
      <SettingsGroup legend={t('settings.emailTemplate')} hint={isMobile ? t('settings.templateDesktopOnly') : undefined} grid={false}>
        <div className="settings-actions">
          <Btn icon="file" id="email-template-edit" onClick={() => setShowTemplateEditor(true)} disabled={isMobile}>{t('settings.editTemplate')}</Btn>
        </div>
      </SettingsGroup>
      {showTemplateEditor && (
        <EmailTemplateDialog locked={locked} onClose={() => setShowTemplateEditor(false)} />
      )}
    </>
  )
}
