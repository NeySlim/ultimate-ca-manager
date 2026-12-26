import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ServiceReconnectOverlay } from '../../../components'
import { useNotification } from '../../../contexts'
import { useServiceReconnect } from '../../../hooks'
import { changedBody, changedKeys, keepNewer, useSavePart } from '../../../hooks/useSaveParts'
import { casService, mtlsService, settingsService, systemService } from '../../../services'
import { reportSilentFailure } from '../../../lib/silentFailure'
import { useKeyEncryption } from '../useKeyEncryption'
import { useSettingsDraft } from '../useSettingsDraft'
import SecuritySection from '../SecuritySection'
import SectionWait from '../SectionWait'

const MTLS_KEYS = ['enabled', 'required', 'trusted_ca_id']
const mtlsBody = (m) => ({ enabled: m.enabled, required: m.required, trusted_ca_id: m.trusted_ca_id || null })

export default function SecurityPanel({ hasPermission }) {
  const { t } = useTranslation()
  const { showInfo, showWarning } = useNotification()
  const { reconnecting, status, attempt, countdown, waitForRestart, cancel } = useServiceReconnect()
  const { settings, error, load, update, fieldErrors } = useSettingsDraft()
  const encryption = useKeyEncryption()
  const [anomalies, setAnomalies] = useState([])
  const [anomaliesLoading, setAnomaliesLoading] = useState(false)
  // null until read: mTLS that could not be is neither off nor editable
  const [mtls, setMtls] = useState(null)
  const [savedMtls, setSavedMtls] = useState(null)
  const [mtlsError, setMtlsError] = useState(null)
  const [cas, setCas] = useState([])

  const loadAnomalies = useCallback(async () => {
    setAnomaliesLoading(true)
    try {
      const response = await settingsService.getSecurityAnomalies()
      setAnomalies(response.data?.anomalies || response.anomalies || [])
    } catch (e) { reportSilentFailure('loadAnomalies', e) } finally { setAnomaliesLoading(false) }
  }, [])
  const loadMtls = useCallback(async () => {
    setMtlsError(null)
    try {
      const read = (await mtlsService.getSettings()).data || {}
      setMtls(read)
      setSavedMtls(read)
    } catch (e) { setMtlsError(e) }
  }, [])
  useEffect(() => {
    loadAnomalies()
    loadMtls()
    casService.getAll({ reuse: true }).then((r) => setCas(r.data || [])).catch((e) => reportSilentFailure('loadCAs', e))
  }, [loadAnomalies, loadMtls])

  const saveMtls = async () => {
    try {
      const body = changedBody(mtlsBody(mtls), mtlsBody(savedMtls))
      const data = (await mtlsService.updateSettings(body)).data || {}
      const stored = { ...mtls, ...data }
      setMtls((now) => keepNewer(now, mtls, stored))
      setSavedMtls(stored)
      // A hot reload keeps the service up, a Docker install restarts by itself: only a real restart is awaited (#452)
      if (data.listener_reload === 'reloading') showInfo(data.restart_message)
      else if (data.needs_restart && data.listener_reload !== 'failed' && !await inDocker()) waitForRestart()
      else if (data.restart_message) showWarning(data.restart_message)
      return { ok: true }
    } catch (e) {
      return { ok: false, message: e.message || t('settings.mtls.saveFailed') }
    }
  }
  useSavePart('mtls', {
    changed: mtls ? changedKeys(mtls, savedMtls, MTLS_KEYS).map((k) => `mtls.${k}`) : [],
    save: saveMtls,
    reset: () => setMtls(savedMtls),
  })

  if (!settings) return <SectionWait error={error} onRetry={load} />
  return (
    <>
      {reconnecting && <ServiceReconnectOverlay status={status} attempt={attempt} countdown={countdown} onCancel={cancel} />}
      <SecuritySection settings={settings} fieldErrors={fieldErrors} updateSetting={update} hasPermission={hasPermission} encryption={encryption}
        anomalies={anomalies} anomaliesLoading={anomaliesLoading} loadAnomalies={loadAnomalies}
        mtlsSettings={mtls} savedMtls={savedMtls} setMtlsSettings={setMtls} mtlsError={mtlsError} onReadMtls={loadMtls} cas={cas} />
      {encryption.dialogs}
    </>
  )
}

const inDocker = () => systemService.getServiceStatus({ reuse: true }).then((r) => Boolean(r.data?.is_docker)).catch(() => false)
