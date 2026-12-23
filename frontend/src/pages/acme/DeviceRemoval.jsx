import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SkeletonPanel } from '../../components/atelier'
import { acmeService, certificatesService } from '../../services'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks'
import { useInFlight } from '../../hooks/useInFlight'
import { DEVICE_REMOVAL_REASON } from '../../lib/revocationReasons'
import { dateOf } from '../admin/adminDates'
import { CheckLine, Notice } from '../protocols/atelierParts'

/** Removes a device (#515). Its certificates stay valid unless the operator ticks their revocation. */
export default function DeviceRemoval({ device, onClose, onRemoved }) {
  const { t, i18n } = useTranslation()
  const { showSuccess, showError, showWarning } = useNotification()
  const { canWrite } = usePermission()
  const [certs, setCerts] = useState(null)
  const [revoke, setRevoke] = useState(false)
  const [busy, run] = useInFlight()

  useEffect(() => {
    let stale = false
    acmeService.getDevice(device.id).then((res) => { if (!stale) setCerts(res?.data?.valid_certificates || []) })
      .catch((error) => { if (!stale) { showError(error.message || t('acme.devices.loadFailed')); onClose() } })
    return () => { stale = true }
  }, [device.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const submit = (e) => {
    e.preventDefault()
    run(async () => {
      let left
      try {
        // Removed first: no certificate is issued to it between the revocation and the removal
        const res = await acmeService.deleteDevice(device.id)
        left = (res?.data?.valid_certificates || []).map((c) => c.id)
      } catch (error) {
        showError(error.message || t('acme.devices.removeFailed'))
        return
      }
      if (!revoke || !left.length) {
        showSuccess(t('acme.devices.removed', { name: device.name }))
      } else {
        let done = 0
        try {
          const res = await certificatesService.bulkRevoke(left, DEVICE_REMOVAL_REASON)
          done = (res?.data?.success || []).length
        } catch { /* counted as not revoked */ }
        if (done === left.length) showSuccess(t('acme.devices.removedRevoked', { name: device.name, count: done }))
        else showWarning(t('acme.devices.removedNotRevoked', { name: device.name, count: left.length - done }))
      }
      onRemoved()
    })
  }

  if (!certs) return <SkeletonPanel label={t('common.loading')} />
  return (
    <form noValidate onSubmit={submit}>
      <p className="summary">{t('acme.devices.removeText', { name: device.name })}</p>
      {certs.length > 0 && (
        <>
          <Notice tone="warn">{t('acme.devices.removeValid', { count: certs.length })}</Notice>
          <ul className="record-list" data-testid="acme-device-removal-certs">
            {certs.map((c) => (
              <li key={c.id}><div className="rl-main"><span className="mono">{c.serial_number}</span> <span className="muted">{t('acme.devices.validUntil', { date: dateOf(c.valid_to, i18n?.language || 'en') })}</span></div></li>
            ))}
          </ul>
          {canWrite('certificates') && <CheckLine id="acme-device-revoke" checked={revoke} onChange={setRevoke}>{t('acme.devices.revokeToo')}</CheckLine>}
        </>
      )}
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" onClick={onClose}>{t('common.cancel')}</button>
        <button type="submit" className="btn danger" disabled={busy || undefined} aria-busy={busy || undefined}>{t('acme.devices.remove')}</button>
      </div>
    </form>
  )
}
