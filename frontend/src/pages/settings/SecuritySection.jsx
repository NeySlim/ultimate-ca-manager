import { useTranslation } from 'react-i18next'
import { Btn, Facts, Pill, Notice, RecordList, RecordRow, Section, SkeletonPanel } from '../../components/atelier'
import { NumberInput, Select, Textarea, ToggleSwitch } from '../../components/atelier/Form'
import { SettingsGroup } from '../../components/atelier/SettingsView'
import { formatDate } from '../../lib/utils'
import { anchorPickerCas, withLevels } from '../../lib/caSelection'
import AdminLockLabel from './AdminLockLabel'
import AnomalyList from './AnomalyList'
import SectionWait from './SectionWait'
import SettingsFold from '../../components/settings/SettingsFold'
import { shownNumber, typedNumber } from './numberFields'
import { fact } from '../../components/atelier/facts'

// The API sends a list; the textarea edits one entry per line.
function networksText(value) {
  return Array.isArray(value) ? value.join('\n') : (value || '')
}

function networksList(value) {
  return networksText(value).split(/[\s,;]+/).filter(Boolean)
}

const withTime = { hour: '2-digit', minute: '2-digit' }

export default function SecuritySection({ settings, fieldErrors = {}, updateSetting, hasPermission, encryption, anomalies, anomaliesLoading, loadAnomalies, mtlsSettings, savedMtls, setMtlsSettings, mtlsError, onReadMtls, cas }) {
  const { t } = useTranslation()
  // Fields the API writes for admin:settings only are shown, but disabled.
  const canAdminSettings = Boolean(hasPermission('admin:settings'))
  const adminLocked = !canAdminSettings
  const lockedLabel = (key) => <AdminLockLabel text={t(key)} locked={adminLocked} mockup />
  const enc = encryption.status
  const session = encryption.secrets?.session_secret
  const onOff = (on) => (on ? ['good', t('common.enabled')] : ['muted', t('common.disabled')])
  // A CA selected or saved that the list does not hold (it failed to load) stays an option, not None
  const unlistedAnchors = [...new Set([mtlsSettings?.trusted_ca_id, savedMtls?.trusted_ca_id].filter(Boolean))]
    .filter((id) => !(cas || []).some((ca) => ca.refid === id))
  const encState = !enc ? undefined : enc.disabling ? ['warn', t('settings.encryptionDisabling')]
    : [enc.enabled ? 'good' : 'warn', t(enc.enabled ? 'common.enabled' : 'common.disabled')]
  const restricted = networksList(settings.admin_allowed_networks).length > 0
  return (
    <>
      <SettingsGroup legend={t('settings.signInTitle')}>
        <NumberInput id="set-session_timeout" label={lockedLabel('settings.sessionTimeout')} disabled={adminLocked}
          value={shownNumber(settings.session_timeout ?? 28800, (s) => Math.round((s || 28800) / 60))}
          onChange={(e) => updateSetting('session_timeout', typedNumber(e, (m) => m * 60))} error={fieldErrors.session_timeout} />
        <NumberInput id="set-session_max_lifetime" label={lockedLabel('settings.sessionDuration')} disabled={adminLocked}
          value={shownNumber(settings.session_max_lifetime ?? 86400, (s) => Math.round((s || 86400) / 3600))}
          onChange={(e) => updateSetting('session_max_lifetime', typedNumber(e, (h) => h * 3600))} error={fieldErrors.session_max_lifetime} />
        <NumberInput id="set-max_login_attempts" label={lockedLabel('settings.maxLoginAttempts')} disabled={adminLocked}
          value={shownNumber(settings.max_login_attempts ?? 5, (n) => n || 5)}
          onChange={(e) => updateSetting('max_login_attempts', typedNumber(e))} error={fieldErrors.max_login_attempts} />
        <NumberInput id="set-lockout_duration" label={lockedLabel('settings.lockoutDuration')} disabled={adminLocked}
          value={shownNumber(settings.lockout_duration ?? 900, (s) => Math.round((s || 900) / 60))}
          onChange={(e) => updateSetting('lockout_duration', typedNumber(e, (m) => m * 60))} error={fieldErrors.lockout_duration} />
        <ToggleSwitch id="set-enforce_2fa" checked={settings.enforce_2fa || false} onChange={(val) => updateSetting('enforce_2fa', val)}
          label={t('settings.enforce2fa')} disabled={adminLocked} />
      </SettingsGroup>
      <SettingsGroup legend={t('settings.passwordPolicy')}>
        <NumberInput id="set-min_password_length" label={lockedLabel('settings.minPasswordLength')} disabled={adminLocked}
          value={shownNumber(settings.min_password_length ?? 8, (n) => n || 8)} onChange={(e) => updateSetting('min_password_length', typedNumber(e))}
          error={fieldErrors.min_password_length} />
        <div className="field full check-row">
          <ToggleSwitch id="set-password_require_uppercase" checked={settings.password_require_uppercase || false}
            onChange={(val) => updateSetting('password_require_uppercase', val)} label={t('settings.requireUppercase')} disabled={adminLocked} />
          <ToggleSwitch id="set-password_require_numbers" checked={settings.password_require_numbers || false}
            onChange={(val) => updateSetting('password_require_numbers', val)} label={t('settings.requireNumbers')} disabled={adminLocked} />
          <ToggleSwitch id="set-password_require_special" checked={settings.password_require_special || false}
            onChange={(val) => updateSetting('password_require_special', val)} label={t('settings.requireSpecial')} disabled={adminLocked} />
        </div>
      </SettingsGroup>
      <SettingsGroup grid={false} wide
        legend={<>{t('settings.anomalyDetection')}{anomalies.length > 0 && <>{' '}<Pill tone="warn" label={String(anomalies.length)} /></>}</>}>
        {anomalies.length === 0 && !anomaliesLoading
          ? <p className="group-hint">{t('settings.noAnomaliesDesc')}</p> : <AnomalyList anomalies={anomalies} loading={anomaliesLoading} />}
        <div className="settings-actions">
          <Btn icon="refresh" onClick={loadAnomalies} disabled={anomaliesLoading}>{t('common.refresh')}</Btn>
        </div>
      </SettingsGroup>
      <SettingsFold title={t('settings.keyEncryption')} hint={t('settings.encryptionDesc')} grid={false} state={encState}>
        {enc ? (
          <>
            <Facts items={[
              // The API gives the key file's path whatever the source: a key from the environment names its variable
              enc.enabled && enc.key_source && (enc.key_source === 'env'
                ? { label: t('settings.keySource'), value: t('settings.keySourceEnv', { name: 'KEY_ENCRYPTION_KEY' }) }
                : fact(t('settings.keySource'), enc.key_file_path, { kind: 'url' })),
              enc.enabled && enc.kek_fingerprint && { label: t('settings.kekFingerprint'), value: enc.kek_fingerprint, kind: 'hex' },
              enc.enabled && enc.kek_fingerprint && [t('settings.dekVersion'), (
                <span className="row-actions">
                  <span>{enc.dek_version}</span>
                  {enc.rotation_in_progress && <Pill tone="warn" label={t('settings.dekRotationInProgress')} />}
                  {enc.rotation_available_after ? (
                    <Pill tone="muted" icon="clock" label={t('settings.rotationAvailableAfter', { date: formatDate(enc.rotation_available_after, withTime) })} />
                  ) : enc.rotation_waits_for_nodes ? (
                    <Pill tone="muted" icon="clock" label={t('settings.rotationAvailableAfterNodesReload')} />
                  ) : enc.rotation_available && !enc.rotation_in_progress && (
                    <Pill tone="good" label={t('settings.rotationAvailable')} />
                  )}
                </span>
              )],
              enc.total_keys > 0 && [t('settings.encryptedKeys'), enc.encrypted_count],
              enc.total_keys > 0 && [t('settings.unencryptedKeys'), enc.unencrypted_count],
              [t('settings.keyFilesOnDisk'), (
                <span className="row-actions">
                  <span>{enc.key_files_on_disk ?? 0}</span>
                  {enc.enabled && enc.key_files_on_disk > 0 && <Pill tone="warn" label={t('settings.keyFilesRemovalPending')} />}
                </span>
              )],
            ]} />
            {enc.retained_keys?.length > 0 && (
              <Section title={t('settings.retainedDataKeys')}>
                <RecordList>
                  {enc.retained_keys.map((key) => (
                    <RecordRow key={key.version} title={t('settings.retainedDataKey', { version: key.version, date: formatDate(key.retire_after, withTime) })} />
                  ))}
                </RecordList>
                {enc.key_file_kept_for_retained_keys && <p className="group-hint">{t('settings.keyFileRemovedWithRetainedKeys')}</p>}
              </Section>
            )}
            {enc.disabling && <Notice tone="warn">{t('settings.encryptionDisablingHint')}</Notice>}
            {enc.enable_available_after ? (
              <p className="group-hint">{t('settings.enableAvailableAfter', { date: formatDate(enc.enable_available_after, withTime) })}</p>
            ) : enc.enable_waits_for_nodes && (
              <p className="group-hint">{t('settings.enableAvailableAfterNodesReload')}</p>
            )}
            {hasPermission('admin:system') && (
              <div className="settings-actions">
                {!enc.enabled ? (
                  <Btn tone="primary" icon="lock" onClick={() => encryption.ask('enable')}
                    disabled={!!enc.enable_available_after || !!enc.enable_waits_for_nodes}>
                    {t('settings.enableEncryption')}
                  </Btn>
                ) : (
                  <>
                    {enc.key_source === 'file' && (
                      <Btn tone="primary" icon="download" write={false} onClick={encryption.downloadMasterKey}>{t('settings.backupMasterKey')}</Btn>
                    )}
                    {!enc.disabling && enc.unencrypted_count > 0 && (
                      <Btn tone="primary" icon="lock" onClick={encryption.encryptRemaining} disabled={encryption.busy}>
                        {t('settings.encryptRemainingKeys', { count: enc.unencrypted_count })}
                      </Btn>
                    )}
                    {!enc.disabling && (
                      <Btn icon="key" onClick={encryption.rotateDataKey}
                        disabled={encryption.busy || !!enc.rotation_available_after || !!enc.rotation_waits_for_nodes}>
                        {enc.rotation_in_progress ? t('settings.resumeDataKeyRotation') : t('settings.rotateDataKey')}
                      </Btn>
                    )}
                    {/* A key that stays configured (environment, HA) is kept unused */}
                    <Btn icon="lock" write onClick={() => encryption.ask('disable')}>
                      {enc.disabling ? t('settings.runDisableAgain') : t('settings.disableEncryption')}
                    </Btn>
                  </>
                )}
              </div>
            )}
          </>
        ) : (
          <SkeletonPanel label={t('common.loading')} />
        )}
      </SettingsFold>
      <SettingsFold title={t('settings.adminAllowlistTitle')} hint={t('settings.adminAllowlistDesc')}
        state={settings.admin_allowlist_disabled ? ['warn', t('settings.adminAllowlistDisabled')] : restricted ? ['good', t('settings.adminAllowlistActive')] : undefined}>
        <div className="field full"><Facts items={[fact(t('settings.adminAllowlistYourIp'), settings.admin_client_ip)]} /></div>
        <Textarea id="set-admin_allowed_networks" mono label={t('settings.adminAllowlistNetworks')} value={networksText(settings.admin_allowed_networks)}
          onChange={(e) => updateSetting('admin_allowed_networks', e.target.value)} rows={4} placeholder={'192.168.10.0/24\n2001:db8:10::/64'}
          hint={t('settings.adminAllowlistHelper')} disabled={settings.admin_allowed_networks_env_locked || !canAdminSettings} spellCheck={false} />
        {settings.admin_allowed_networks_env_locked && <Notice tone="warn">{t('settings.adminAllowlistEnvLocked')}</Notice>}
        {settings.admin_allowlist_disabled && <Notice tone="warn">{t('settings.adminAllowlistDisabledNote')}</Notice>}
      </SettingsFold>
      <SettingsFold title={t('settings.mtls.title')} state={mtlsError ? ['warn', t('common.unknown')] : mtlsSettings ? onOff(savedMtls?.enabled) : undefined}>
        {!mtlsSettings ? (
          <div className="field full"><SectionWait id="mtls" error={mtlsError} onRetry={onReadMtls} /></div>
        ) : (
          <>
            <ToggleSwitch id="set-mtls_enabled" checked={mtlsSettings.enabled || false}
              onChange={(val) => setMtlsSettings((prev) => ({ ...prev, enabled: val }))} label={t('settings.mtls.enable')}
              description={t('settings.mtls.reloadNote')} />
            {savedMtls?.enabled && !mtlsSettings.enabled && <Notice tone="warn">{t('settings.mtls.offWarning')}</Notice>}
            {/* A CA still saved with mTLS off holds its deletion: it stays reachable to be cleared */}
            {(mtlsSettings.enabled || mtlsSettings.trusted_ca_id || savedMtls?.trusted_ca_id) && (
              <Select id="set-mtls_trusted_ca_id" label={t('settings.mtls.trustedCA')} value={mtlsSettings.trusted_ca_id || ''}
                onChange={(val) => setMtlsSettings((prev) => ({ ...prev, trusted_ca_id: val }))}
                options={[
                  { value: '', label: t('common.none') },
                  ...withLevels(t, cas, anchorPickerCas(cas, mtlsSettings.trusted_ca_id, savedMtls?.trusted_ca_id), (ca) => ca.descr || ca.subject || ca.refid).map((ca) => ({ value: ca.refid, label: ca.levelLabel })),
                  ...unlistedAnchors.map((id) => ({ value: id, label: savedMtls?.trusted_ca?.refid === id ? savedMtls.trusted_ca.name : id })),
                ]} />
            )}
            {mtlsSettings.enabled && !mtlsSettings.trusted_ca_id && <Notice tone="warn">{t('settings.mtls.noCa')}</Notice>}
            {mtlsSettings.enabled && (
              <>
                <ToggleSwitch id="set-mtls_required" checked={mtlsSettings.required || false}
                  onChange={(val) => setMtlsSettings((prev) => ({ ...prev, required: val }))} label={t('settings.mtls.required')} />
                {mtlsSettings.required && <Notice tone="warn">{t('settings.mtls.requiredWarning')}</Notice>}
              </>
            )}
          </>
        )}
      </SettingsFold>
      <SettingsFold title={t('settings.hstsTitle')} hint={settings.hsts_env_locked?.length > 0 ? undefined : t('settings.hstsNote')} state={onOff(settings.hsts_enabled !== false)}>
        <ToggleSwitch id="set-hsts_enabled" checked={settings.hsts_enabled !== false} onChange={(val) => updateSetting('hsts_enabled', val)}
          label={t('settings.hstsEnabled')} description={t('settings.hstsEnabledDesc')}
          disabled={adminLocked || settings.hsts_env_locked?.includes('hsts_enabled')} />
        {settings.hsts_enabled !== false && (
          <>
            <ToggleSwitch id="set-hsts_include_subdomains" checked={settings.hsts_include_subdomains !== false}
              onChange={(val) => updateSetting('hsts_include_subdomains', val)} label={t('settings.hstsIncludeSubdomains')}
              description={t('settings.hstsIncludeSubdomainsDesc')} disabled={adminLocked || settings.hsts_env_locked?.includes('hsts_include_subdomains')} />
            <NumberInput id="set-hsts_max_age" label={lockedLabel('settings.hstsMaxAge')} value={shownNumber(settings.hsts_max_age ?? 31536000)}
              onChange={(e) => updateSetting('hsts_max_age', typedNumber(e))} hint={t('settings.hstsMaxAgeDesc')}
              disabled={adminLocked || settings.hsts_env_locked?.includes('hsts_max_age')} error={fieldErrors.hsts_max_age} />
          </>
        )}
        {settings.hsts_env_locked?.length > 0 && <Notice tone="warn">{t('settings.hstsEnvLocked')}</Notice>}
      </SettingsFold>
      <SettingsFold title={t('settings.ocspRevocationTitle')}>
        <NumberInput id="set-ocsp_response_validity_hours" label={t('settings.ocspResponseValidity')}
          value={shownNumber(settings.ocsp_response_validity_hours ?? 24)} onChange={(e) => updateSetting('ocsp_response_validity_hours', typedNumber(e))}
          hint={t('settings.ocspResponseValidityDesc')} error={fieldErrors.ocsp_response_validity_hours} />
        <ToggleSwitch id="set-ocsp_responder_auto_renew" checked={settings.ocsp_responder_auto_renew ?? true}
          onChange={(val) => updateSetting('ocsp_responder_auto_renew', val)} label={t('settings.ocspResponderAutoRenew')}
          description={t('settings.ocspResponderAutoRenewDesc')} disabled={canAdminSettings === false} />
        {(settings.ocsp_responder_auto_renew ?? true) && (
          <NumberInput id="set-ocsp_responder_renew_days" label={t('settings.ocspResponderRenewDays')}
            value={shownNumber(settings.ocsp_responder_renew_days ?? 30)} onChange={(e) => updateSetting('ocsp_responder_renew_days', typedNumber(e))}
            hint={t('settings.ocspResponderRenewDaysDesc')} disabled={canAdminSettings === false} error={fieldErrors.ocsp_responder_renew_days} />
        )}
        <ToggleSwitch id="set-crl_auto_delete_expired_revoked" checked={settings.crl_auto_delete_expired_revoked === true}
          onChange={(val) => updateSetting('crl_auto_delete_expired_revoked', val)} label={t('settings.crlAutoDeleteExpiredRevoked')}
          description={t('settings.crlAutoDeleteExpiredRevokedDesc')} disabled={adminLocked} />
        <ToggleSwitch id="set-crl_auto_purge_stale_serials" checked={settings.crl_auto_purge_stale_serials === true}
          onChange={(val) => updateSetting('crl_auto_purge_stale_serials', val)} label={t('settings.crlAutoPurgeStaleSerials')}
          description={t('settings.crlAutoPurgeStaleSerialsDesc')} disabled={adminLocked} />
      </SettingsFold>
      <SettingsFold title={t('settings.keyRecoveryTitle')}>
        <ToggleSwitch id="set-key_recovery_dual_control" checked={settings.key_recovery_dual_control !== false}
          onChange={(val) => updateSetting('key_recovery_dual_control', val)} label={t('settings.keyRecoveryDualControl')}
          description={t('settings.keyRecoveryDualControlDesc')} disabled={adminLocked || settings.key_recovery_dual_control_locked} />
        {settings.key_recovery_dual_control_locked && <Notice tone="warn">{t('settings.keyRecoveryDualControlLocked')}</Notice>}
        <NumberInput id="set-key_recovery_approval_hours" label={lockedLabel('settings.keyRecoveryApprovalHours')} disabled={adminLocked}
          value={shownNumber(settings.key_recovery_approval_hours ?? 168)} onChange={(e) => updateSetting('key_recovery_approval_hours', typedNumber(e))}
          hint={t('settings.keyRecoveryApprovalHoursDesc')} error={fieldErrors.key_recovery_approval_hours} />
      </SettingsFold>
      {session && (
        <SettingsFold title={t('settings.sessionKeyTitle')} grid={false}>
          <div className="settings-stack">
            <div className="row-actions">
              <Pill tone={session.source === 'database' ? 'good' : 'muted'}
                label={session.source === 'database' ? t('settings.sessionKeyFromDatabase') : t('settings.sessionKeyFromEnvironment')} />
              {session.previous_accepted_until && (
                <Pill tone="muted" icon="clock" label={t('settings.sessionKeyPreviousUntil', { date: formatDate(session.previous_accepted_until, withTime) })} />
              )}
            </div>
            {/* What a rotation really does depends on whether the key can be stored encrypted;
                in HA (409 ha_mode) and in Docker (409) the environment-file rotation is refused */}
            <p className="group-hint">
              {session.rotation === 'database' ? t('settings.sessionKeyRotateStoredDesc')
                : session.rotation === 'blocked' ? t('settings.sessionKeyRotateBlocked')
                  : session.ha ? t('settings.sessionKeyRotateHaRefused')
                    : session.docker ? t('settings.sessionKeyRotateDockerRefused') : t('settings.sessionKeyRotateFileDesc')}
            </p>
            {hasPermission('admin:system') && (
              <div className="settings-actions">
                <Btn icon="refresh" onClick={encryption.rotateSessionKey}
                  disabled={encryption.sessionBusy || !!session.previous_accepted_until || session.rotation === 'blocked'
                    || ((session.ha || session.docker) && session.rotation !== 'database')}>
                  {t('settings.rotateSessionKey')}
                </Btn>
              </div>
            )}
          </div>
        </SettingsFold>
      )}
    </>
  )
}
