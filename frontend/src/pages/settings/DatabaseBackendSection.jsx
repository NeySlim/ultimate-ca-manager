/**
 * Database Backend Section - manage SQLite ↔ PostgreSQL backend switching/migration.
 * Embedded in SettingsPage 'database' tab.
 */
import { useState, useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Facts, Notice } from '../../components/atelier'
import { AtelierDialog } from '../../components/atelier/AtelierDialog'
import { Input } from '../../components/atelier/Form'
import { SettingsGroup, SettingsTest } from '../../components/atelier/SettingsView'
import { useRefocusAfter } from '../../hooks/useRefocus'
import { formatBytes } from '../../lib/fileSize'
import { accountService, databaseService } from '../../services'
import { useNotification } from '../../contexts'
import { fact } from '../../components/atelier/facts'
import { useSectionLoad } from '../../hooks/useSectionLoad'

export default function DatabaseBackendSection() {
  const { t, i18n } = useTranslation()
  const { showError, showSuccess, showWarning } = useNotification()
  const testButton = useRef(null)

  const [status, setStatus] = useState(null)
  const [loading, setLoading] = useState(true)

  const [targetUrl, setTargetUrl] = useState('')
  const [testResult, setTestResult] = useState(null)
  const [testing, setTesting] = useState(false)
  // Disabled while it runs: the focus goes back to the test button, as in the mockup
  useRefocusAfter(testing, testButton)

  const [confirmAction, setConfirmAction] = useState(null) // 'switch' | 'migrate' | null
  const [working, setWorking] = useState(false)
  // The server asks the account holder again: the password, or the code of an account without one
  const [proofKind, setProofKind] = useState('password') // 'password' | 'code' | 'none'
  const [proofValue, setProofValue] = useState('')

  const loadStatus = async () => {
    try {
      const res = await databaseService.getStatus()
      setStatus(res.data)
    } catch (e) {
      showError(e.message || t('settings.backend.loadFailed'))
    } finally {
      setLoading(false)
    }
  }

  const loadProofKind = async () => {
    try {
      const profile = (await accountService.getProfile())?.data || {}
      if (profile.has_local_password === false) setProofKind(profile.two_factor_enabled ? 'code' : 'none')
    } catch { /* the server asks again and says why */ }
  }

  const track = useSectionLoad()
  useEffect(() => { track(Promise.all([loadStatus(), loadProofKind()])) }, [track]) // eslint-disable-line react-hooks/exhaustive-deps

  const openConfirm = (action) => { setProofValue(''); setConfirmAction(action) }
  const proof = () => ({ [proofKind]: proofKind === 'code' ? proofValue.trim() : proofValue })
  const refused = (e, fallback) => {
    const asked = e?.data?.details?.reauth
    if (['password', 'code', 'none'].includes(asked)) { setProofKind(asked); setProofValue('') }
    showError(e.message || fallback)
  }

  const handleTest = async () => {
    if (!targetUrl.trim()) {
      showError(t('settings.backend.urlRequired'))
      return
    }
    setTesting(true)
    setTestResult(null)
    try {
      const res = await databaseService.testConnection(targetUrl.trim())
      setTestResult(res.data)
    } catch (e) {
      setTestResult({ success: false, message: e.message })
    } finally {
      setTesting(false)
    }
  }

  const handleSwitch = async () => {
    setWorking(true)
    try {
      const res = await databaseService.switchBackend(targetUrl.trim(), proof())
      showSuccess(res.message || t('settings.backend.switchInitiated'))
      setConfirmAction(null)
    } catch (e) {
      refused(e, t('settings.backend.switchFailed'))
    } finally {
      setWorking(false)
    }
  }

  const handleMigrate = async () => {
    setWorking(true)
    try {
      const res = await databaseService.migrateData(targetUrl.trim(), proof())
      const stats = res.data?.stats || {}
      // The proof is what makes the manual Docker restart a decision rather
      // than a leap: the operator sees the same verified figures the native
      // path acted on before it restarted itself.
      const verified = t('settings.backend.migrationVerified', { tables: stats.tables_migrated, rows: stats.rows_migrated })
      const msg = res.data?.docker
        ? `${res.data?.next_step || res.message} (${verified})`
        : `${res.message} (${verified})`
      showSuccess(msg)
      // What the migration knowingly left behind. Carried all the way to the
      // API and then shown to nobody is the same as never having measured it.
      const dropped = Object.entries(stats.dropped_columns || {})
        .flatMap(([table, columns]) =>
          Object.entries(columns)
            .filter(([, entry]) => entry?.values)
            .map(([column, entry]) => `${table}.${column} (${entry.values})`))
      if (dropped.length) {
        showWarning(t('settings.backend.droppedColumns', {
          columns: dropped.join(', '),
        }))
      }
      const drift = Object.keys(stats.source_drift || {}).length
      if (drift) {
        showWarning(t('settings.backend.sourceDrift', { tables: drift }))
      }
      setConfirmAction(null)
    } catch (e) {
      refused(e, t('settings.backend.migrateFailed'))
    } finally {
      setWorking(false)
    }
  }

  if (loading) return null

  const isPg = status?.backend === 'postgresql'
  const canConfirm = !working && proofKind !== 'none' && proofValue.trim() !== ''
  const inDocker = status?.is_docker

  return (
    <>
      <SettingsGroup legend={t('settings.backend.currentTitle')} grid={false}>
        <Facts items={[
          [t('settings.backend.type'), isPg ? 'PostgreSQL' : 'SQLite'],
          fact(t('settings.backend.version'), status?.version),
          fact(t('settings.backend.tableCount'), status?.table_count),
          fact(t('settings.backend.size'), status ? formatBytes(status.size_bytes, i18n?.language) : null),
          fact(t('settings.backend.uri'), status?.uri_redacted, { kind: 'url' }),
          { label: t('settings.backend.health'), state: status?.healthy ? ['good', t('settings.backend.healthy')] : ['bad', t('settings.backend.unhealthy')] },
        ]} />
        {status?.error && <Notice tone="bad">{status.error}</Notice>}
      </SettingsGroup>

      <SettingsGroup legend={t('settings.backend.switchTitle')} hint={inDocker ? t('settings.backend.dockerHint') : t('settings.backend.switchHint')}>
        <Input id="set-db_target_url" full mono label={t('settings.backend.targetUrl')}
          placeholder="postgresql://user:password@host:5432/dbname" value={targetUrl}
          onChange={(e) => { setTargetUrl(e.target.value); setTestResult(null) }}
          hint={`${t('settings.backend.urlExample')}${t('work.sep')}postgresql://ucm:secret@db.example.com:5432/ucm`} />
        <Notice tone="warn"><strong>{t('settings.backend.warningTitle')}</strong>{' '}{t('settings.backend.warningBody')}</Notice>
        <div className="settings-actions">
          <Btn icon="upload" write onClick={() => openConfirm('migrate')} disabled={!testResult?.success || working}>
            {t('settings.backend.migrateData')}
          </Btn>
          {!inDocker && (
            <Btn icon="refresh" write onClick={() => openConfirm('switch')} disabled={!testResult?.success || working}>
              {t('settings.backend.switchOnly')}
            </Btn>
          )}
        </div>
      </SettingsGroup>
      {/* The test as the mockup's test zone: the button, then its result on the line */}
      <SettingsTest id="database" label={t('settings.backend.test')} icon="plug" onTest={handleTest} busy={testing || !targetUrl.trim()}
        buttonRef={testButton} write={false} result={testResult ? { ok: !!testResult.success, text: testResult.message } : null}
        hint={t('settings.backend.testHint')} />

      {confirmAction && (
        <AtelierDialog size="narrow" onClose={() => { if (!working) setConfirmAction(null) }}
          title={confirmAction === 'migrate' ? t('settings.backend.confirmMigrateTitle') : t('settings.backend.confirmSwitchTitle')}>
          <form noValidate onSubmit={(e) => {
            e.preventDefault()
            if (canConfirm) (confirmAction === 'migrate' ? handleMigrate : handleSwitch)()
          }}>
            {/* A row gap of the fields below, as the filters dialog spaces its introduction */}
            <p style={{ marginBottom: 18 }}>{confirmAction === 'migrate' ? t('settings.backend.confirmMigrateMessage') : t('settings.backend.confirmSwitchMessage')}</p>
            {proofKind === 'none' ? (
              <Notice tone="bad">{t('settings.backend.confirmNoProof')}</Notice>
            ) : (
              <div className="form-fields">
                {proofKind === 'code' ? (
                  <Input id="db-confirm-code" full label={t('settings.backend.confirmCode')} value={proofValue} data-autofocus
                    inputMode="numeric" autoComplete="one-time-code" placeholder="123456" onChange={(e) => setProofValue(e.target.value)} />
                ) : (
                  <Input id="db-confirm-password" full type="password" label={t('settings.backend.confirmPassword')} value={proofValue} data-autofocus
                    autoComplete="current-password" onChange={(e) => setProofValue(e.target.value)} />
                )}
              </div>
            )}
            <div className="modal-actions">
              <button type="button" className="btn" data-action="close-modal" disabled={working || undefined} onClick={() => setConfirmAction(null)}>{t('common.cancel')}</button>
              <Btn type="submit" tone="danger" disabled={!canConfirm || undefined}>
                {confirmAction === 'migrate' ? t('settings.backend.confirmMigrateButton') : t('settings.backend.confirmSwitchButton')}
              </Btn>
            </div>
          </form>
        </AtelierDialog>
      )}
    </>
  )
}
