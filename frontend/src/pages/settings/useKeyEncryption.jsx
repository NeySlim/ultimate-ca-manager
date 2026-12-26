/**
 * The encryption of the stored private keys and the sign-in key: their state, every operation on them,
 * and the dialogs those operations open (`dialogs`, drawn by the section).
 */
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { settingsService } from '../../services'
import { useNotification } from '../../contexts'
import { downloadBlob } from '../../lib/utils'
import { reportSilentFailure } from '../../lib/silentFailure'
import { ConfirmModal } from '../../components/atelier/Form'
import { EnableEncryptionDialog, MasterKeyBackupDialog } from './EncryptionDialogs'

const MASTER_KEY_FILE = 'ucm-master.key'

export function useKeyEncryption() {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning, showConfirm } = useNotification()
  const [status, setStatus] = useState(null)
  const [secrets, setSecrets] = useState(null)
  const [busy, setBusy] = useState(false)
  const [sessionBusy, setSessionBusy] = useState(false)
  const [asking, setAsking] = useState(null) // 'enable' | 'disable'
  // The new master key, in this answer only: offered for download before the page can be left
  const [masterKey, setMasterKey] = useState(null)
  const [downloaded, setDownloaded] = useState(false)

  const loadSecrets = useCallback(async () => {
    try { setSecrets((await settingsService.getSecretsStatus()).data) } catch (error) { reportSilentFailure('loadSecretsStatus', error) }
  }, [])
  // Read together: enabling or disabling encryption changes how the session key rotates
  const load = useCallback(() => Promise.all([
    settingsService.getEncryptionStatus().then((r) => setStatus(r.data)).catch((error) => reportSilentFailure('loadEncryptionStatus', error)),
    loadSecrets(),
  ]), [loadSecrets])
  useEffect(() => { load() }, [load])

  const run = async (work, failKey, { readAfterFailure = false } = {}) => {
    setBusy(true)
    try {
      await work()
      await load()
    } catch (error) {
      showError(error.message || t(failKey))
      if (readAfterFailure) await load()
    } finally {
      setBusy(false)
    }
  }
  const enable = () => run(async () => {
    const { data } = await settingsService.enableEncryption() || {}
    showSuccess(t('settings.encryptionEnabled', { count: data?.key_files_removed ?? 0 }))
    setAsking(null)
    if (data?.master_key) {
      setDownloaded(false)
      setMasterKey(data.master_key)
    }
  }, 'settings.encryptionEnableFailed')
  const disable = () => run(async () => {
    await settingsService.disableEncryption()
    showSuccess(t('settings.encryptionDisabled'))
    setAsking(null)
  }, 'settings.encryptionDisableFailed')
  const encryptRemaining = async () => {
    const title = t('settings.encryptRemainingKeys', { count: status?.unencrypted_count ?? 0 })
    if (!await showConfirm(t('settings.encryptRemainingKeysConfirm', { count: status?.unencrypted_count ?? 0 }), { title, confirmText: title })) return
    await run(async () => {
      const res = await settingsService.encryptAllKeys()
      const data = res.data || res
      if (data.errors?.length) showWarning(data.errors.join('\n'))
      else showSuccess(t('settings.encryptRemainingKeysDone', { count: data.encrypted ?? 0 }))
    }, 'common.error')
  }
  const rotateDataKey = async () => {
    const title = t('settings.rotateDataKey')
    if (!await showConfirm(t('settings.rotateDataKeyConfirm'), { title, confirmText: title })) return
    await run(async () => {
      const res = await settingsService.rotateDataKey()
      const data = res.data || res
      if (data.state === 'done') showSuccess(t('settings.rotateDataKeyDone', { version: data.version }))
      else showWarning(t('settings.rotateDataKeyPending'))
    }, 'common.error', { readAfterFailure: true })
  }
  const rotateSessionKey = async () => {
    const stored = secrets?.session_secret?.rotation === 'database'
    const title = t('settings.rotateSessionKey')
    if (!await showConfirm(t(stored ? 'settings.rotateSessionKeyConfirmStored' : 'settings.rotateSessionKeyConfirmFile'), { title, confirmText: title })) return
    setSessionBusy(true)
    try {
      const res = await settingsService.rotateSessionKey()
      showSuccess(t((res.data || res).mode === 'database' ? 'settings.rotateSessionKeyDoneStored' : 'settings.rotateSessionKeyDoneFile'))
    } catch (error) {
      showError(error.message || t('common.error'))
    } finally {
      await loadSecrets()
      setSessionBusy(false)
    }
  }
  const save = (blob) => {
    try {
      downloadBlob(blob, MASTER_KEY_FILE)
      return true
    } catch (error) {
      showError(error?.message || t('settings.masterKeyDownloadFailed'))
      return false
    }
  }
  const downloadMasterKey = async () => {
    try {
      if (save(await settingsService.downloadMasterKey())) showSuccess(t('settings.masterKeyDownloaded'))
    } catch (error) { showError(error?.message || t('settings.masterKeyDownloadFailed')) }
  }

  const dialogs = (
    <>
      <EnableEncryptionDialog open={asking === 'enable'} loading={busy} onConfirm={enable} onClose={() => setAsking(null)} />
      <ConfirmModal open={asking === 'disable'} onClose={() => setAsking(null)} onConfirm={disable} title={t('settings.disableEncryption')}
        message={t('settings.disableEncryptionConfirm')} confirmLabel={t('settings.disableEncryption')} variant="danger" loading={busy} />
      {/* Shown once after enabling: downloaded and its storage confirmed before it closes */}
      <MasterKeyBackupDialog open={Boolean(masterKey)} downloaded={downloaded} onDone={() => setMasterKey(null)}
        onDownload={() => { if (save(new Blob([`${masterKey}\n`], { type: 'application/octet-stream' }))) setDownloaded(true) }} />
    </>
  )
  return { status, secrets, busy, sessionBusy, dialogs, ask: setAsking, encryptRemaining, rotateDataKey, rotateSessionKey, downloadMasterKey }
}
