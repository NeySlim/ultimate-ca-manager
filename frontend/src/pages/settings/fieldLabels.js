/**
 * The settings' fields: their label, the section that holds each and its place on the page (`set-<key>`).
 * Named by the save bar and found by the settings search. Keys: a setting name, or `<part>.<field>` for a
 * part saved by its own route. `near`: the fields it depends on, the
 * first one drawn is shown in its place while that choice is off.
 */
const f = (key, labelKey, ...near) => ({ key, labelKey, near })

const FIELDS = {
  general: [
    f('base_url', 'settings.baseUrl'), f('timezone', 'settings.timezone'), f('date_format', 'settings.dateFormat'), f('show_time', 'settings.showTime'),
    f('protocol_base_url', 'settings.protocolBaseUrl'), f('http_protocol_port', 'settings.httpProtocolPort'),
    f('acme_public_vhost', 'settings.acmePublicVhost'), f('acme_public_port', 'settings.acmePublicPort'),
    f('acme_public_tls_cert_id', 'settings.acmePublicTlsCertId'), f('metrics_token', 'settings.metrics.token'),
  ],
  appearance: [
    f('theme_family', 'settings.colorTheme'), f('theme_mode', 'settings.appearanceMode'), f('force_desktop', 'settings.forceDesktopLayout'),
    f('language', 'settings.interfaceLanguage'), f('instance_theme_family', 'settings.instanceTheme.family'),
    f('instance_theme_mode', 'settings.instanceTheme.mode'),
  ],
  security: [
    f('session_timeout', 'settings.sessionTimeout'), f('session_max_lifetime', 'settings.sessionDuration'),
    f('max_login_attempts', 'settings.maxLoginAttempts'), f('lockout_duration', 'settings.lockoutDuration'),
    f('enforce_2fa', 'settings.enforce2fa'), f('min_password_length', 'settings.minPasswordLength'),
    f('password_require_uppercase', 'settings.requireUppercase'), f('password_require_numbers', 'settings.requireNumbers'),
    f('password_require_special', 'settings.requireSpecial'), f('admin_allowed_networks', 'settings.adminAllowlistNetworks'),
    f('mtls.enabled', 'settings.mtls.enable'), f('mtls.trusted_ca_id', 'settings.mtls.trustedCA', 'mtls_enabled'),
    f('mtls.required', 'settings.mtls.required', 'mtls_enabled'), f('hsts_enabled', 'settings.hstsEnabled'),
    f('hsts_include_subdomains', 'settings.hstsIncludeSubdomains', 'hsts_enabled'), f('hsts_max_age', 'settings.hstsMaxAge', 'hsts_enabled'),
    f('ocsp_response_validity_hours', 'settings.ocspResponseValidity'), f('ocsp_responder_auto_renew', 'settings.ocspResponderAutoRenew'),
    f('ocsp_responder_renew_days', 'settings.ocspResponderRenewDays', 'ocsp_responder_auto_renew'),
    f('crl_auto_delete_expired_revoked', 'settings.crlAutoDeleteExpiredRevoked'), f('crl_auto_purge_stale_serials', 'settings.crlAutoPurgeStaleSerials'),
    f('key_recovery_dual_control', 'settings.keyRecoveryDualControl'), f('key_recovery_approval_hours', 'settings.keyRecoveryApprovalHours'),
  ],
  email: [
    f('smtp_host', 'settings.smtpHost'), f('smtp_port', 'settings.smtpPort'), f('smtp_security', 'settings.smtpSecurity'),
    f('smtp_from_email', 'settings.fromEmail'), f('smtp_auth_method', 'settings.smtpAuthMethod'), f('smtp_content_type', 'settings.emailFormat'),
    f('smtp_username', 'settings.smtpUsername', 'smtp_auth_method'), f('smtp_password', 'settings.smtpPassword', 'smtp_auth_method'),
    f('smtp_oauth_provider', 'settings.smtpOauthProvider', 'smtp_auth_method'), f('smtp_oauth_tenant_id', 'settings.smtpOauthTenant', 'smtp_auth_method'),
    f('smtp_oauth_client_id', 'settings.smtpOauthClientId', 'smtp_auth_method'), f('smtp_oauth_client_secret', 'settings.smtpOauthClientSecret', 'smtp_auth_method'),
    f('smtp_oauth_authorize_url', 'settings.smtpOauthAuthorizeUrl', 'smtp_auth_method'), f('smtp_oauth_token_url', 'settings.smtpOauthTokenUrl', 'smtp_auth_method'),
    f('smtp_oauth_scope', 'settings.smtpOauthScope', 'smtp_auth_method'), f('smtp_oauth_redirect_uri', 'settings.smtpOauthRedirectUri', 'smtp_auth_method'),
    f('expiry.enabled', 'settings.enableExpiryAlerts', 'smtp_host'), f('expiry.alert_days', 'settings.alertDays', 'smtp_host'),
    f('expiry.ca_alert_days', 'settings.caAlertDays', 'smtp_host'),
    f('expiry.recipients', 'settings.alertRecipients', 'smtp_host'), f('expiry.include_revoked', 'settings.includeRevoked', 'smtp_host'),
    f('expiry.exclude_acme', 'settings.excludeAcme', 'smtp_host'),
  ],
  audit: [
    f('audit_retention_days', 'settings.logRetention'), f('syslog.enabled', 'settings.enableSyslog'), f('syslog.host', 'settings.syslogHost', 'syslog_enabled'),
    f('syslog.port', 'settings.syslogPort', 'syslog_enabled'), f('syslog.protocol', 'settings.syslogProtocol', 'syslog_enabled'), f('syslog.framing', 'settings.syslogFraming', 'syslog_protocol', 'syslog_enabled'),
    f('syslog.tls', 'settings.syslogProtocol', 'syslog_protocol', 'syslog_enabled'), f('syslog.tls_verify', 'settings.syslogTlsVerify', 'syslog_protocol', 'syslog_enabled'),
    f('syslog.categories', 'settings.syslogCategories', 'syslog_enabled'), f('system_name', 'settings.systemName', 'syslog_enabled'),
  ],
  ct: [
    f('ct.enabled', 'settings.ctEnabled'), f('ct.auto_submit', 'settings.ctAutoSubmit'), f('ct.embed_sct', 'settings.ctEmbedSct', 'ct_enabled'),
    f('ct.required', 'settings.ctRequired', 'ct_enabled'), f('ct.log_urls', 'settings.ctLogUrls', 'ct_log_url'),
  ],
  backup: [
    f('auto_backup_enabled', 'settings.enableAutoBackups', 'backup_frequency'), f('backup_frequency', 'settings.backupFrequency'),
    f('backup_password', 'settings.autoBackupPassword', 'backup_frequency'), f('backup_retention_days', 'settings.retentionPeriod'),
    f('backup_max_total_mb', 'settings.backupMaxTotalMb'), f('backup_kdf', 'settings.backupKdf', 'backup_frequency'),
  ],
  database: [f('db_target_url', 'settings.backend.targetUrl')],
  updates: [
    f('update_check_channel', 'settings.updates.checkChannel'), f('update_channel', 'settings.autoUpdateChannel'),
    f('update_auto_install', 'settings.autoUpdateEnable'), f('update_hour', 'settings.autoUpdateHour', 'update_auto_install'),
    f('update_popup', 'settings.updatePopupEnable'),
  ],
  renewal: [
    f('ar.enabled', 'settings.autoRenewalEnabled'), f('ar.days_before_expiry', 'settings.autoRenewalDays'),
    f('ar.renewal_sources', 'settings.autoRenewalSources', 'ar_sources'), f('ar.notify_on_renewal', 'settings.autoRenewalNotifyOnRenewal'),
    f('ar.old_certificate', 'previousVersions.choice.label'), f('ar.old_certificate_days', 'previousVersions.choice.days', 'ar_old_certificate'),
    f('ar.notify_on_failure', 'settings.autoRenewalNotifyOnFailure'), f('ar.notify_emails', 'settings.autoRenewalNotifyEmails'),
  ],
  autoenrollment: [
    f('xcep_enabled', 'xcepWstep.xcepTitle'), f('wstep_enabled', 'xcepWstep.wstepTitle'),
    f('kerberos_enabled', 'xcepWstep.kerberosTitle'), f('kerberos_spn', 'xcepWstep.spn', 'kerberos_enabled'),
  ],
}

/** Every field with its section and the id of its control. */
export const ALL_FIELDS = Object.entries(FIELDS).flatMap(([section, list]) => list.map((field) => ({
  ...field, section, id: `set-${field.key.replace('.', '_')}`, nearIds: field.near.map((name) => `set-${name}`),
})))
const BY_KEY = Object.fromEntries(ALL_FIELDS.map((field) => [field.key, field]))
export const fieldById = (id) => ALL_FIELDS.find((field) => field.id === id)

/** The labels of the changed fields, in order and once each. */
export function changedLabels(keys, t) {
  return [...new Set(keys.map((key) => (BY_KEY[key] ? t(BY_KEY[key].labelKey) : key)))]
}
