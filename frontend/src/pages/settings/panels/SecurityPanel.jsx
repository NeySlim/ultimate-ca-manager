import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ServiceReconnectOverlay } from '../../../components'
import { useNotification } from '../../../contexts'
import { useServiceReconnect } from '../../../hooks'
import { changedKeys, useSavePart } from '../../../hooks/useSaveParts'
import { casService, mtlsService, settingsService, systemService } from '../../../services'
import { reportSilentFailure } from '../../../lib/silentFailure'
import { useKeyEncryption } from '../useKeyEncryption'
import { useSettingsDraft } from '../useSettingsDraft'
import SecuritySection from '../SecuritySection'
import SectionWait from '../SectionWait'

const MTLS_KEYS = ['enabled', 'required', 'trusted_ca_id']
const MTLS_OFF = { enabled: false, required: false, trusted_ca_id: '', trusted_ca: null }

export default function SecurityPanel({ hasPermission }) {
  const { t } = useTranslation()
  const { showInfo, showWarning } = useNotification()
  const { reconnecting, status, attempt, countdown, waitForRestart, cancel } = useServiceReconnect()
  const { settings, error, load, update, fieldErrors } = useSettingsDraft()
  const encryption = useKeyEncryption()
  const [anomalies, setAnomalies] = useState([])
  const [anomaliesLoading, setAnomaliesLoading] = useState(false)
  const [mtls, setMtls] = useState(MTLS_OFF)
  const [savedMtls, setSavedMtls] = useState(MTLS_OFF)
  const [mtlsLoading, setMtlsLoading] = useState(true)
  const [cas, setCas] = useState([])

  const loadAnomalies = useCallback(async () => {
    setAnomaliesLoading(true)
    try {
      const response = await settingsService.getSecurityAnomalies()
      setAnomalies(response.data?.anomalies || response.anomalies || [])
    } catch (e) { reportSilentFailure('loadAnomalies', e) } finally { setAnomaliesLoading(false) }
  }, [])
  useEffect(() => {
    loadAnomalies()
    casService.getAll({ reuse: true }).then((r) => setCas(r.data || [])).catch((e) => reportSilentFailure('loadCAs', e))
    mtlsService.getSettings().then((r) => {
      setMtls(r.data || {})
      setSavedMtls(r.data || {})
    }).catch((e) => reportSilentFailure('loadMtlsSettings', e)).finally(() => setMtlsLoading(false))
  }, [loadAnomalies])

  const saveMtls = async () => {
    try {
      // Only what was changed: a form that could not be read, or read long ago, erases nothing
      const body = Object.fromEntries(changedKeys(mtls, savedMtls, MTLS_KEYS).map((k) => [k, k === 'trusted_ca_id' ? mtls[k] || null : mtls[k]]))
      const data = (await mtlsService.updateSettings(body)).data || {}
      setMtls((prev) => ({ ...prev, ...data }))
      setSavedMtls({ ...mtls, ...data })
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
    changed: changedKeys(mtls, savedMtls, MTLS_KEYS).map((k) => `mtls.${k}`),
    save: saveMtls,
    reset: () => setMtls(savedMtls),
  })

  if (!settings) return <SectionWait error={error} onRetry={load} />
  return (
    <>
      {reconnecting && <ServiceReconnectOverlay status={status} attempt={attempt} countdown={countdown} onCancel={cancel} />}
      <SecuritySection settings={settings} fieldErrors={fieldErrors} updateSetting={update} hasPermission={hasPermission} encryption={encryption}
        anomalies={anomalies} anomaliesLoading={anomaliesLoading} loadAnomalies={loadAnomalies}
        mtlsSettings={mtls} savedMtls={savedMtls} setMtlsSettings={setMtls} mtlsLoading={mtlsLoading} cas={cas} />
      {encryption.dialogs}
    </>
  )
}

const inDocker = () => systemService.getServiceStatus({ reuse: true }).then((r) => Boolean(r.data?.is_docker)).catch(() => false)
