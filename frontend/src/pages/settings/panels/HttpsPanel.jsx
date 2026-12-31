/** The HTTPS certificate: the one served, and its replacement by one of the store, a new self-signed one or an import. */
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ServiceReconnectOverlay } from '../../../components'
import { SmartImportModal } from '../../../components/SmartImport'
import CertificatePickerModal from '../../../components/CertificatePickerModal'
import { useNotification } from '../../../contexts'
import { useServiceReconnect } from '../../../hooks'
import { systemService } from '../../../services'
import { reportSilentFailure } from '../../../lib/silentFailure'
import { chainGapText } from '../../../lib/chainGap'
import { commonNameOf } from '../../../lib/distinguishedName'
import { confirmNameCheck, fetchNameCheck } from '../httpsNameCheck'
import HttpsSection from '../HttpsSection'

// After a TLS listener reload: the new worker serves within a few seconds, then the state is read again
const RELOAD_SETTLE_MS = 4000
const WITH_KEY = { status: ['valid', 'expiring'], has_private_key: true }

export default function HttpsPanel() {
  const { t } = useTranslation()
  const { showSuccess, showError, showConfirm, showWarning } = useNotification()
  const { reconnecting, status, attempt, countdown, waitForRestart, cancel } = useServiceReconnect()
  const [info, setInfo] = useState(null)
  const [isDocker, setIsDocker] = useState(false)
  const [selected, setSelected] = useState(null)
  const [nameCheck, setNameCheck] = useState(null)
  const [picking, setPicking] = useState(false)
  const [importing, setImporting] = useState(false)

  const load = useCallback(async () => {
    try {
      const data = await systemService.getHttpsCertInfo()
      setInfo(data.data || {})
    } catch (error) { reportSilentFailure('loadHttpsInfo', error) }
  }, [])
  useEffect(() => {
    load()
    // A Docker install restarts by itself: the change then waits for no restart here
    systemService.getServiceStatus({ reuse: true }).then((r) => setIsDocker(r.data?.is_docker || false)).catch(() => {})
  }, [load])

  // The name check of the chosen certificate, read as soon as one is chosen
  useEffect(() => {
    setNameCheck(null)
    if (!selected?.id) return undefined
    let live = true
    fetchNameCheck(selected.id).then((check) => { if (live) setNameCheck(check) })
    return () => { live = false }
  }, [selected?.id])

  // A hot reload keeps the service up: only a real restart is awaited (#452)
  const after = (data, doneKey, onRestart = waitForRestart) => {
    if (data?.listener_reload === 'failed') {
      showWarning(t('settings.httpsReloadFailed', { error: data.error || '' }))
      load()
    } else if (data?.listener_reload === 'reloading') {
      showSuccess(t('settings.httpsReloading'))
      setTimeout(load, RELOAD_SETTLE_MS)
    } else {
      showSuccess(t(doneKey))
      onRestart()
    }
  }
  // The check read before the apply says what the chain lacks; without its answer, the apply does
  const tellChain = (check, data) => {
    if (!check && data?.chain_gap) showWarning(chainGapText(data.chain_gap, t))
    if (data?.chain_left_out?.length) showWarning(t('settings.httpsChainLeftOut', { names: data.chain_left_out.map(commonNameOf).join(', ') }))
  }
  const failed = (error, key) => {
    const cut = error.message?.includes('Failed to fetch') || error.code === 'ERR_NETWORK'
    if (!isDocker && cut) waitForRestart()
    else showError(error.message || t(key))
  }

  const apply = async () => {
    if (!selected) return
    const confirmed = await showConfirm(t('settings.applyHttpsCertConfirm'), { title: t('settings.applyCertificate'), confirmText: t('settings.applyAndRestart') })
    if (!confirmed || !await confirmNameCheck(selected.id, { t, showConfirm })) return
    try {
      const { data } = await systemService.applyHttpsCert({ cert_id: selected.id })
      after(data, 'messages.success.https.applied')
      tellChain(nameCheck, data)
    } catch (error) { failed(error, 'messages.errors.https.applyFailed') }
  }
  const regenerate = async () => {
    const confirmed = await showConfirm(t('settings.regenerateCertConfirm'), { title: t('settings.regenerateCert'), confirmText: t('settings.regenerateAndRestart') })
    if (!confirmed) return
    try {
      const response = await systemService.regenerateHttpsCert({ common_name: window.location.hostname, validity_days: 365 })
      after(response.data, 'messages.success.https.regenerated')
    } catch (error) { failed(error, 'messages.errors.https.regenerateFailed') }
  }
  const unbind = async () => {
    try {
      await systemService.unbindHttpsCert()
      showSuccess(t('settings.httpsUnbindDone'))
      load()
    } catch (error) { showError(error.message) }
  }
  // A certificate imported with its key may be served at once
  const imported = async (cert) => {
    setImporting(false)
    if (!cert?.id || !cert?.has_private_key) { showSuccess(t('common.importSuccess')); return }
    const check = await fetchNameCheck(cert.id)
    const question = [t('settings.applyImportedCertConfirm'), check?.chain_gap && chainGapText(check.chain_gap, t)].filter(Boolean).join(' ')
    const confirmed = await showConfirm(question, { title: t('settings.applyCertificate'), confirmText: t('settings.applyAndRestart') })
    if (!confirmed || !await confirmNameCheck(cert.id, { t, showConfirm })) return
    try {
      const response = await systemService.applyHttpsCert({ cert_id: cert.id })
      after(response.data, 'messages.success.https.applied', () => setTimeout(() => window.location.reload(), 3000))
      tellChain(check, response.data)
    } catch (error) { showError(error.message || t('messages.errors.https.applyFailed')) }
  }

  return (
    <>
      {reconnecting && <ServiceReconnectOverlay status={status} attempt={attempt} countdown={countdown} onCancel={cancel} />}
      <HttpsSection httpsInfo={info} selectedHttpsCert={selected} httpsNameCheck={nameCheck} setSelectedHttpsCert={setSelected} setShowCertPicker={setPicking}
        handleApplyUcmCert={apply} handleRegenerateHttpsCert={regenerate} setShowHttpsImportModal={setImporting} onUnbindHttpsCert={unbind} />
      <SmartImportModal isOpen={importing} onClose={() => setImporting(false)} onImportComplete={imported} defaultType="certificate" />
      <CertificatePickerModal isOpen={picking} onClose={() => setPicking(false)} filters={WITH_KEY}
        onSelect={(cert) => { setSelected(cert); setPicking(false) }} />
    </>
  )
}
