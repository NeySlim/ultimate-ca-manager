/** Whether a backup exists and the next one will: what the reader comes for, then creating one and restoring. */
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Icon, Notice } from '../../components/atelier'
import { FieldError } from '../../components/atelier/SettingsView'
import { formatSize } from '../../lib/fileSize'
import { relativeAgo } from '../../lib/relativeTime'
import { restoreLegacyCeilingExceeded, restoreMaxBytes } from './restoreLimits'

const FREQUENCIES = { daily: 'settings.daily', weekly: 'settings.weekly', monthly: 'settings.monthly' }

/** [tone, icon, sentence] of the newest archive; null until the schedule is read. Never "good": UCM cannot tell whether a copy left the server. */
function lastBackup(schedule, t) {
  if (schedule.stored_count === undefined) return null
  if (!schedule.stored_count) return ['bad', 'warning', t('settings.backupNever')]
  const age = schedule.last_archive_age_seconds
  if (typeof age !== 'number') return ['warn', 'warning', t('settings.backupNoneProven')]
  return ['', 'archive', t('settings.backupLast', { ago: relativeAgo(new Date(Date.now() - age * 1000), t, { minutes: true }) })]
}

export default function BackupStatus({ schedule, shared = false, limits, canCreate, canRestore, running, onCreate, onRestoreFile }) {
  const { t } = useTranslation()
  const [fileError, setFileError] = useState(null)
  const input = useRef(null)
  const last = lastBackup(schedule, t)

  const pick = async (e) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    const max = restoreMaxBytes(limits)
    if (max && file.size > max) { setFileError(t('settings.restoreTooLarge', { size: formatSize(max) })); return }
    const legacy = await restoreLegacyCeilingExceeded(file, limits)
    if (legacy) { setFileError(t('settings.restoreTooLargeLegacy', { size: formatSize(legacy) })); return }
    setFileError(null)
    onRestoreFile(file)
  }

  return (
    <div className="backup-status" data-testid="backup-status">
      <div className="backup-state">
        {last && <p className={`backup-last ${last[0]}`.trim()}><Icon name={last[1]} /><strong>{last[2]}</strong></p>}
        {/* An archive beside what it protects goes with it (the cluster's store has its own note) */}
        {!shared && schedule.stored_count > 0 && <p data-testid="backup-local">{t('settings.backupLocalNote')}</p>}
        {last && (
          <p className="muted">
            {schedule.enabled ? t('settings.backupPlanned', { frequency: t(FREQUENCIES[schedule.frequency] || FREQUENCIES.daily).toLowerCase(), count: schedule.retention_days }) : t('settings.backupNotPlanned')}
          </p>
        )}
      </div>
      <div className="settings-actions">
        {canCreate && (
          <Btn tone="primary" icon="archive" write onClick={onCreate}>{running ? t('settings.backupInProgress') : t('settings.createBackup')}</Btn>
        )}
        {canRestore && (
          <>
            {/* The browser's own file input stays out of sight */}
            <input ref={input} id="set-restore_file" type="file" accept=".ucmbkp,.tar.gz" hidden onChange={pick} />
            <Btn icon="upload" write onClick={() => input.current?.click()} aria-describedby={fileError ? 'err-set-restore_file' : undefined}>{t('settings.restoreFromFile')}</Btn>
          </>
        )}
      </div>
      {fileError && <FieldError id="err-set-restore_file" message={fileError} />}
      {schedule.enabled && schedule.password_set === false && <Notice tone="bad">{t('settings.backupScheduleNoPassword')}</Notice>}
      {schedule.enabled && schedule.password_set !== false && schedule.last_outcome === 'failed' && (
        <Notice tone="bad">{t('settings.backupLastFailed', { reason: schedule.last_outcome_reason || '' })}</Notice>
      )}
    </div>
  )
}
