/**
 * A restore from the file picked to its report: the password, the upload, the job on the server, and the
 * sign-in a committed restore asks for, since it signs every session out.
 */
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { systemService } from '../../services'
import { useAuth, useNotification } from '../../contexts'
import { isTransientError, jobPercent } from '../../hooks'
import { holdSignOut } from '../../services/apiClient'
import { loginUrl } from '../../navigation/safeNext'
import { BACKUP_PASSWORD_MIN } from './backupPassword'
import { RestoreDialog } from './BackupDialogs'
import RestoreReport from './RestoreReport'
import { UNCANCELLABLE_PHASES, useRestoreJob } from './useRestoreJob'

export default function RestoreFlow({ file, onFileDone }) {
  const { t } = useTranslation()
  const { user } = useAuth()
  const { showError, showWarning } = useNotification()
  const [open, setOpen] = useState(false)
  const [password, setPassword] = useState('')
  const [sending, setSending] = useState(false)
  const [uploaded, setUploaded] = useState(null)
  const [report, setReport] = useState(null)

  // Off the page the report can no longer show: the held sign-out goes with it
  const mounted = useRef(true)
  const holding = useRef(false)
  const hold = () => { holding.current = true; holdSignOut() }
  const release = () => { if (holding.current) { holding.current = false; holdSignOut(false) } }
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; release() }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // A server error stays until closed: a committed restore's asks a restart
  const failed = (message, status) => (status >= 500 ? showError(message, 0) : showError(message))
  const job = useRestoreJob({
    account: user?.username,
    onReport: (data) => { setOpen(false); setReport(data) },
    onFailure: (final) => {
      release()
      setOpen(false)
      if (final.state === 'cancelled') showWarning(t('settings.restoreCancelled'))
      else if (final.reason === 'executor_lost' || final.reason === 'not_taken') showError(t('settings.restoreLost'))
      else failed(final.result?.message || t('messages.errors.backup.restoreFailed'), final.result?.code)
    },
    // Followed no longer and no commit seen: its end shows at the next visit
    onLost: (error) => {
      release()
      setOpen(false)
      showError(isTransientError(error) ? t('settings.restoreContactLost') : error?.message || t('messages.errors.backup.restoreFailed'))
    },
  })
  useEffect(() => { if (file || job.running || job.signInNeeded) setOpen(true) }, [file, job.running, job.signInNeeded])

  const close = () => { setOpen(false); setPassword(''); onFileDone() }
  const restore = async () => {
    if (!file || password.length < BACKUP_PASSWORD_MIN) return
    setSending(true)
    // Requests answered after the restore revoked the sessions get 401: the report stays first
    hold()
    try {
      setUploaded(0)
      const result = await systemService.restore(file, password, { onProgress: (loaded, total) => setUploaded(Math.floor((loaded / total) * 100)) })
      // Restored after the page was left: the session is revoked, the reload leads to sign-in
      if (!mounted.current) { window.location.reload(); return }
      setPassword('')
      onFileDone()
      setSending(false)
      setUploaded(null)
      // Past the bounded wait the job is followed in the dialog, its report shown at the end
      if (await job.start(result)) return
      setOpen(false)
      setReport(result.data || {})
    } catch (error) {
      release()
      failed(error.message || t('messages.errors.backup.restoreFailed'), error.status)
    } finally {
      setSending(false)
      setUploaded(null)
    }
  }
  const stop = async () => {
    try { await job.cancel() } catch (error) { showError(error.message || t('settings.restoreCancelFailed')) }
  }

  const percent = jobPercent(job.job?.progress)
  return (
    <>
      {open && (
        <RestoreDialog job={job} uncancellable={UNCANCELLABLE_PHASES.includes(job.job?.phase)}
          progress={percent === null ? t('settings.restoreJobStarting') : t('settings.restoreJobPercent', { percent })}
          file={file} password={password} setPassword={setPassword} loading={sending}
          uploadLabel={uploaded !== null && uploaded < 100 ? t('settings.restoreUploading', { percent: uploaded }) : t('settings.restoring')}
          // Closed on "sign in again": every call now answers 401, which must lead to the sign-in
          onClose={() => { if (job.signInNeeded) release(); close() }} onCancel={close} onRestore={restore} onCancelJob={stop}
          // Back to this tab after the sign-in: its report is shown there
          onSignIn={() => { release(); window.location.href = loginUrl('/settings', '?tab=backup') }} />
      )}
      <RestoreReport data={report} onClose={() => setReport(null)} />
    </>
  )
}
