import { useState, useEffect, useCallback, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { Pill, RecordList } from '../../components/atelier'
import { Input, ToggleSwitch, Notice } from '../../components/atelier/Form'
import { SettingsGroup } from '../../components/atelier/SettingsView'
import { windowsProfilesService, mtlsService } from '../../services'
import { useNotification } from '../../contexts'
import { groupEntriesByRealm } from '../../lib/windowsProfile'
import CopyableUrl from './CopyableUrl'
import SectionWait from './SectionWait'
import { changedBody, keepNewer, changedKeys, useSavePart } from '../../hooks/useSaveParts'

// The switches and the SPN as the form edits them
const sharedOf = (s) => ({
  xcep_enabled: Boolean(s.xcep_enabled), wstep_enabled: Boolean(s.wstep_enabled), kerberos_enabled: Boolean(s.kerberos_enabled), kerberos_spn: s.kerberos_spn || '',
})

function KeytabStatus({ settings, t }) {
  if (!settings.keytab_set) return null
  if (!settings.keytab_valid) {
    return <Pill tone="bad" label={t('xcepWstep.keytabInvalid', { error: settings.keytab_error })} />
  }
  const realms = groupEntriesByRealm(settings.keytab_entries).map(g => g.realm)
  return (
    <Pill tone="good" label={t('xcepWstep.keytabServed', { count: (settings.keytab_entries || []).length, realms: realms.join(', ') })} />
  )
}

/**
 * Switches and SPN shared by every profile, the served keytab, and the URLs given once to all of them.
 * `reloadKey` reads them again; `onPending` hears how many changes wait for their save.
 */
export default function WindowsSettingsPanel({ hasPermission, onLoaded, onPending, reloadKey }) {
  const { t } = useTranslation()
  const { showWarning, showError } = useNotification()
  const baseUrl = typeof window !== 'undefined' ? window.location.origin : ''
  const [settings, setSettings] = useState(null)
  const [draft, setDraft] = useState({})
  const [loadError, setLoadError] = useState(null)
  const canWrite = hasPermission('write:xcep')

  const read = useRef({})
  // `sent`: what a save has just stored; any other change survives the read. `unread(message)`: told instead of shown
  const load = useCallback(async (sent, unread = showError) => {
    setLoadError(null)
    try {
      const response = await windowsProfilesService.getSettings()
      setSettings(response.data)
      const stored = sharedOf(response.data)
      const before = read.current
      read.current = stored
      setDraft((now) => keepNewer(now, sent || before, stored))
      onLoaded?.(response.data)
    } catch (error) {
      setLoadError(error)
      if (sent) {
        // Not read again: what was written is what is stored
        setSettings((s) => ({ ...s, ...changedBody(sent, sharedOf(s)) }))
        read.current = sent
      }
      unread(error.message || t('messages.errors.loadFailed.generic'))
    }
  }, [onLoaded, showError, t])

  useEffect(() => { load() }, [load, reloadKey])

  // null while unknown (not readable by this account, or not answered): no notice is drawn then
  const [mtlsEnabled, setMtlsEnabled] = useState(null)
  const canReadMtls = hasPermission('read:settings')
  useEffect(() => {
    if (!canReadMtls) return undefined
    let cancelled = false
    mtlsService.getSettings()
      .then((response) => { if (!cancelled) setMtlsEnabled(Boolean(response.data?.enabled)) })
      .catch(() => {})
    return () => { cancelled = true }
  }, [canReadMtls])

  const hasWstep = Boolean(settings && 'wstep_enabled' in settings)
  const hasKerberos = Boolean(settings && 'kerberos_enabled' in settings)
  const set = (field) => (value) => setDraft(prev => ({ ...prev, [field]: value }))

  const handleSave = async () => {
    try {
      // A switch the account may not write, or the server does not have, is not editable: never among the changes
      const response = await windowsProfilesService.updateSettings(changedBody(draft, loaded))
      if (response.data?.listener_reload === 'failed') showWarning(response.message)
      let after
      await load(draft, (message) => { after = () => showError(message) })
      return { ok: true, after }
    } catch (error) {
      return { ok: false, message: error.message || t('messages.errors.updateFailed.settings') }
    }
  }

  const loaded = settings ? sharedOf(settings) : {}
  const changed = settings ? changedKeys(draft, loaded, Object.keys(loaded)) : []
  useEffect(() => { onPending?.(changed.length) }, [onPending, changed.length])
  useSavePart('xcepWstep', { changed, save: handleSave, reset: () => setDraft(loaded) })

  if (!settings) return loadError && <SectionWait id="windows" error={loadError} onRetry={() => load()} />

  const defaultProfile = settings.default_profile
  const kerberosSet = Boolean(draft.kerberos_enabled || draft.kerberos_spn || settings.keytab_set)
  const defaultWithoutRealm = Boolean(defaultProfile && defaultProfile.enabled && !defaultProfile.realm)

  return (
    <>
      <SettingsGroup legend={t('xcepWstep.sharedTitle')} hint={t('xcepWstep.sharedDescription')}>
        {defaultWithoutRealm && (
          <Notice tone="warn"><strong>{t('xcepWstep.noRealmTitle')}</strong>{' '}{t('xcepWstep.noRealmKerberosRefused', { name: defaultProfile.name })}</Notice>
        )}
        {hasKerberos && draft.kerberos_enabled && !settings.library_available && (
          <Notice tone="warn">
            <strong>{t('xcepWstep.kerberosLibraryWarningTitle')}</strong>{' '}{t('xcepWstep.kerberosLibraryWarningDesc')}{' '}{t('xcepWstep.kerberosLibraryWarningFix')}
            <span className="command-line"><code>apt-get install libkrb5-dev build-essential python3-dev && pip install pyspnego[kerberos]</code></span>
          </Notice>
        )}
        <ToggleSwitch id="set-xcep_enabled" label={t('xcepWstep.xcepTitle')} description={t('xcepWstep.xcepDescription')}
          checked={Boolean(draft.xcep_enabled)} disabled={!canWrite} onChange={set('xcep_enabled')} />
        {hasWstep && (
          <ToggleSwitch id="set-wstep_enabled" label={t('xcepWstep.wstepTitle')} description={t('xcepWstep.wstepDescription')}
            checked={Boolean(draft.wstep_enabled)} disabled={!hasPermission('write:wstep')} onChange={set('wstep_enabled')} />
        )}
        {hasKerberos && (
          <>
            <ToggleSwitch id="set-kerberos_enabled" label={t('xcepWstep.kerberosTitle')} description={t('xcepWstep.kerberosDescription')}
              checked={Boolean(draft.kerberos_enabled)} disabled={!hasPermission('write:kerberos')} onChange={set('kerberos_enabled')} />
            {kerberosSet && (
              <>
                <Input id="set-kerberos_spn" label={t('xcepWstep.spn')} value={draft.kerberos_spn} disabled={!hasPermission('write:kerberos')}
                  onChange={(e) => set('kerberos_spn')(e.target.value)} placeholder={t('xcepWstep.spnPlaceholder')} />
                <div className="field">
                  <span>{t('xcepWstep.keytab')}</span>
                  <span className="row-actions">
                    <KeytabStatus settings={settings} t={t} />
                    {!settings.keytab_set && <Pill tone="warn" label={t('xcepWstep.keytabNoneServed')} />}
                  </span>
                </div>
              </>
            )}
          </>
        )}
      </SettingsGroup>

      {settings.xcep_enabled && (
        <SettingsGroup legend={t('xcepWstep.urlsTitle')} hint={t('xcepWstep.urlsRoutedByRealmOrCertificate')} grid={false} wide>
          <RecordList>
            <CopyableUrl
              label={t('xcepWstep.urlUsernamePassword')}
              value={`${baseUrl}/ADPolicyProvider_CEP_UsernamePassword/service.svc`}
              description={t('xcepWstep.urlUsernamePasswordDesc')}
            />
            <CopyableUrl
              label={t('xcepWstep.urlKerberos')}
              value={`${baseUrl}/ADPolicyProvider_CEP_Kerberos/service.svc`}
              description={t('xcepWstep.urlKerberosDesc')}
            />
            <CopyableUrl
              label={t('xcepWstep.urlCertificate')}
              value={`${baseUrl}/ADPolicyProvider_CEP_Certificate/service.svc`}
              description={t('xcepWstep.urlCertificateDesc')}
            />
          </RecordList>
          {mtlsEnabled === false && (
            <Notice tone="warn">
              {t('xcepWstep.urlCertificateMtlsOff')}{' '}
              <Link className="text-link" to="/settings?tab=security#set-mtls_enabled">{t('xcepWstep.urlCertificateMtlsLink')}</Link>
            </Notice>
          )}
        </SettingsGroup>
      )}
    </>
  )
}
