import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { settingsService, systemService } from '../../../services'
import { acceptedJob } from '../../../services/jobs.service'
import { useNotification } from '../../../contexts'
import { useJob } from '../../../hooks'
import { useSortParam } from '../../../components/atelier'
import { downloadBlob } from '../../../lib/utils'
import { reportSilentFailure } from '../../../lib/silentFailure'
import { ceilingNotice } from '../backupCeiling'
import { backupPasswordProblem } from '../backupPassword'
import { useSettingsDraft } from '../useSettingsDraft'
import { BackupDialog } from '../BackupDialogs'
import BackupSection from '../BackupSection'
import RestoreFlow from '../RestoreFlow'
import SectionWait from '../SectionWait'

// The archives' sort keys, read by the server as `<key>_<asc|desc>`
const NEWEST = { key: 'created', asc: false }
const SORT_KEYS = ['created', 'size', 'name']
const orderOf = (sort) => `${sort.key}_${sort.asc ? 'asc' : 'desc'}`

export default function BackupPanel({ hasPermission }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning, showConfirm } = useNotification()
  const [backups, setBackups] = useState([])
  const [meta, setMeta] = useState({ total: 0, pages: 1, page: 1 })
  const [schedule, setSchedule] = useState({})
  const { sort, setSort } = useSortParam(NEWEST, SORT_KEYS, { scope: 'backup' })
  const urlOrder = orderOf(sort)
  const [query, setQuery] = useState(() => ({ page: 1, per_page: 20, search: '', sort: urlOrder }))
  const [selected, setSelected] = useState([])
  const [busy, setBusy] = useState(false)
  const [creating, setCreating] = useState(false)
  const [password, setPassword] = useState('')
  const [sending, setSending] = useState(false)
  const [ready, setReady] = useState(null)
  const [restoreFile, setRestoreFile] = useState(null)
  // A backup that outlasts the request runs as a job: followed here, its archive offered at the end
  const { job, running, follow, resume, cancel } = useJob()

  const loadSchedule = useCallback(async () => {
    try { setSchedule((await settingsService.getBackupSchedule())?.data || {}) } catch (error) { reportSilentFailure('loadBackupSchedule', error) }
  }, [])
  const { settings, error, load, update, store, fieldErrors } = useSettingsDraft({ onSaved: loadSchedule })

  // Only the latest request's answer is applied: a slower earlier search must not replace it
  const latest = useRef(0)
  const loadBackups = useCallback(async (asked) => {
    const request = ++latest.current
    try {
      const res = await systemService.listBackups(asked)
      if (request !== latest.current) return
      const data = res.data || res
      setBackups(Array.isArray(data) ? data : data.items || [])
      setMeta(Array.isArray(data) ? { total: data.length, pages: 1, page: 1 } : data.meta || { total: 0, pages: 1, page: 1 })
      setSelected([])
    } catch (e) { if (request === latest.current) reportSilentFailure('loadBackups', e) }
  }, [])
  const refresh = () => { loadSchedule(); loadBackups(query) }
  useEffect(() => { loadSchedule() }, [loadSchedule])
  useEffect(() => { loadBackups(query) }, [loadBackups, query])

  const updateQuery = (patch) => {
    if (patch.sort && patch.sort !== urlOrder) {
      const [key, dir] = patch.sort.split('_')
      setSort({ key, asc: dir === 'asc' })
    }
    // Anything but a page picked goes back to page one
    setQuery((q) => ({ ...q, page: 1, ...patch }))
  }
  // Back, or a link that changes the order, reads the archives again in it
  useEffect(() => { setQuery((q) => (q.sort === urlOrder ? q : { ...q, sort: urlOrder, page: 1 })) }, [urlOrder])

  const act = async (work, failKey) => {
    setBusy(true)
    try { await work() } catch (e) { showError(e.message || t(failKey)) } finally { setBusy(false) }
  }
  const removeSelected = async () => {
    const confirmed = await showConfirm(t('settings.backupBulkDeleteConfirm', { count: selected.length }),
      { title: t('settings.deleteBackup'), confirmText: t('common.delete'), variant: 'danger' })
    if (!confirmed) return
    act(async () => {
      const res = await systemService.bulkDeleteBackups(selected)
      showSuccess(t('settings.backupDeletedCount', { count: (res.data || res).deleted ?? selected.length }))
      refresh()
    }, 'messages.errors.deleteFailed.backup')
  }
  const remove = async (filename) => {
    const confirmed = await showConfirm(t('settings.confirmDeleteBackup', { filename }),
      { title: t('settings.deleteBackup'), confirmText: t('common.delete'), variant: 'danger' })
    if (!confirmed) return
    act(async () => {
      await systemService.deleteBackup(filename)
      showSuccess(t('messages.success.backup.deleted'))
      refresh()
    }, 'messages.errors.deleteFailed.backup')
  }
  const runRetention = async () => {
    const title = t('settings.backupCleanupNow')
    if (!await showConfirm(t('settings.backupRunRetentionConfirm'), { title, confirmText: title })) return
    act(async () => {
      const res = await systemService.runBackupRetention()
      const outcome = res.data || res
      showSuccess(t('settings.backupRetentionRemoved', { count: outcome.removed ?? 0 }))
      const notice = ceilingNotice(outcome, schedule, { afterRetention: true, shared: meta.storage === 'database' }, t)
      if (notice) showWarning(notice)
      refresh()
    }, 'common.error')
  }
  const clearPassword = async () => {
    const title = t('settings.clearBackupPassword')
    if (!await showConfirm(t('settings.clearBackupPasswordScheduleOff'), { title, confirmText: title, variant: 'danger' })) return
    act(async () => {
      // The schedule never stays on without a password: both go in one request
      await settingsService.updateBulk({ clear_backup_password: true, auto_backup_enabled: false })
      store({ auto_backup_enabled: false, backup_password_set: false })
      showSuccess(t('settings.backupPasswordCleared'))
      load()
      loadSchedule()
    }, 'messages.errors.updateFailed.settings')
  }
  const download = async (filename) => {
    try {
      downloadBlob(await systemService.downloadBackup(filename), filename)
      showSuccess(t('messages.success.backup.downloaded'))
    } catch (e) { showError(e.message || t('messages.errors.backup.downloadFailed')) }
  }

  const closeDialog = () => { setCreating(false); setPassword(''); setReady(null) }
  const created = (data) => {
    const notice = ceilingNotice(data, schedule, {}, t)
    if (notice) showWarning(notice)
    refresh()
  }
  const ended = (final) => {
    if (final.state === 'succeeded' && final.result?.data) {
      setReady(final.result.data)
      setCreating(true)
      showSuccess(t('messages.success.backup.ready'))
      created(final.result.data)
    } else if (final.state === 'cancelled') {
      setCreating(false)
      showWarning(t('settings.backupCancelled'))
    } else if (final.reason === 'executor_lost' || final.reason === 'not_taken') showError(t('settings.backupLost'))
    else showError(final.result?.message || t('messages.errors.backup.createFailed'))
  }
  // After a reload: a backup still running is shown and followed again
  const onEnd = useRef(ended)
  onEnd.current = ended
  useEffect(() => {
    let gone = false
    resume('backup').then((final) => { if (!gone && final) onEnd.current(final) }).catch(() => {})
    return () => { gone = true }
  }, [resume])
  useEffect(() => { if (running) setCreating(true) }, [running])

  const create = async () => {
    setSending(true)
    try {
      const response = await systemService.backup(password)
      const accepted = acceptedJob(response)
      if (accepted) {
        setPassword('')
        setSending(false)
        follow(accepted).then(ended).catch(() => showError(t('messages.errors.backup.createFailed')))
      } else if (response.data) {
        downloadBlob(await systemService.downloadBackup(response.data.filename), response.data.filename)
        showSuccess(t('messages.success.backup.created'))
        closeDialog()
        created(response.data)
      }
    } catch (e) { showError(e.message || t('messages.errors.backup.createFailed')) } finally { setSending(false) }
  }
  const stop = async () => {
    try { await cancel() } catch (e) { showError(e?.message || t('settings.backupCancelFailed')) }
  }

  if (!settings) return <SectionWait error={error} onRetry={load} />
  const progress = running && job?.progress?.total
    ? t('settings.backupProgress', { done: job.progress.done || 0, total: job.progress.total }) : t('settings.backupStarting')
  return (
    <>
      <BackupSection settings={settings} fieldErrors={fieldErrors} updateSetting={update} hasPermission={hasPermission}
        backups={backups} backupMeta={meta} backupSchedule={schedule} backupQuery={query} updateBackupQuery={updateQuery}
        selectedBackups={selected} clearBackupSelection={() => setSelected([])}
        toggleSelectBackup={(name) => setSelected((prev) => (prev.includes(name) ? prev.filter((n) => n !== name) : [...prev, name]))}
        toggleSelectAllBackups={() => setSelected((prev) => (prev.length === backups.length ? [] : backups.map((b) => b.filename)))}
        handleBulkDeleteBackups={removeSelected} handleRunRetention={runRetention} backupBusy={busy} backupRunning={running}
        onCreate={() => setCreating(true)} onRestoreFile={setRestoreFile}
        handleDownloadBackup={download} handleDeleteBackup={remove} handleClearBackupPassword={clearPassword} />
      {creating && (
        <BackupDialog running={running} progress={progress} job={job} ready={ready} password={password} setPassword={setPassword}
          problem={backupPasswordProblem(password, t)} loading={sending} onClose={closeDialog} onCreate={create} onCancelJob={stop} onDownload={download} />
      )}
      <RestoreFlow file={restoreFile} onFileDone={() => setRestoreFile(null)} />
    </>
  )
}
