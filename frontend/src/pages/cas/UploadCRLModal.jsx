/**
 * UploadCRLModal — install an externally-generated CRL on a key-less/offline
 * CA (#302). The CRL is signed next to the offline key, validated here
 * (issuer, signature, monotonicity) and served at the CA's CDP endpoint.
 * Accepts pasted PEM or an uploaded file (PEM/DER). A CRL that lacks revocations UCM knows is
 * not installed: the dialog names them and what follows, and installs it only once confirmed.
 */
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { casService } from '../../services'
import { useNotification } from '../../contexts'
import { AtelierDialog, Btn, Icon } from '../../components/atelier'
import { downloadBlob, formatDate } from '../../lib/utils'

const MAX_FILE_SIZE = 10 * 1024 * 1024
// The missing revocations the dialog names; the file lists them all
const NAMED = 5

export function UploadCRLModal({ open, onClose, ca, onSuccess }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning } = useNotification()

  const [pemContent, setPemContent] = useState('')
  const [crlFile, setCrlFile] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  // { count, items, fingerprint } the CRL chosen lacks, as the server answered it
  const [missing, setMissing] = useState(null)

  const fileTooLarge = crlFile && crlFile.size > MAX_FILE_SIZE
  const canSubmit = !submitting && !fileTooLarge && (crlFile || pemContent.trim().length > 0)

  const reset = () => {
    setPemContent('')
    setCrlFile(null)
    setSubmitting(false)
    setMissing(null)
  }

  const handleClose = () => {
    if (submitting) return
    reset()
    onClose?.()
  }

  const handleSubmit = async (e) => {
    e?.preventDefault?.()
    if (!canSubmit) return
    setSubmitting(true)
    try {
      const response = await casService.uploadCrl(ca.id, {
        pemContent: crlFile ? undefined : pemContent.trim(),
        file: crlFile || undefined,
        ...(missing ? { confirmMissing: missing.fingerprint } : {}),
      })
      // The managed CAs the CRL revoked or put on hold (#494)
      const { revoked_cas: revoked = 0, held_cas: held = 0, missing_count: lacks = 0, unreadable_crls: unreadable = 0 } = response?.data || {}
      if (!lacks) showSuccess(revoked || held ? t('cas.crlInstalledCas', { revoked, held }) : t('cas.crlInstalled'))
      // One message: a second warning answering the same sending would take the place of the first
      const warnings = [lacks && t('cas.crlInstalledIncomplete', { count: lacks }), unreadable && t('cas.crlInstalledUnreadable')].filter(Boolean)
      if (warnings.length) showWarning(warnings.join(' '))
      window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'ca' } }))
      onSuccess?.()
      reset()
      onClose?.()
    } catch (err) {
      const lacks = err?.data?.details?.missing_revocations
      if (lacks) setMissing(lacks)
      else showError(err?.message || t('cas.crlInstallFailed'))
      setSubmitting(false)
    }
  }

  const downloadList = async () => {
    try {
      downloadBlob(await casService.missingRevocations(ca.id, { all: true }), `${ca?.descr || `ca-${ca?.id}`}-revocations.csv`)
    } catch (err) {
      showError(err?.message || t('common.exportFailed'))
    }
  }

  const title = useMemo(
    () => t('table.filterChip', { label: t('cas.uploadCrlTitle'), value: ca?.common_name || ca?.descr || `CA #${ca?.id}` }),
    [t, ca]
  )

  if (!open) return null
  if (missing) return (
    <AtelierDialog title={title} size="narrow" onClose={handleClose} testId="upload-crl-missing">
      <p className="notice bad" role="alert"><Icon name="warning" /><span>{t('cas.crlLacks', { count: missing.count })}</span></p>
      <ul className="link-list" style={{ marginTop: 14 }} aria-label={t('cas.crlLacksList')}>
        {missing.items.slice(0, NAMED).map((item) => (
          <li key={item.serial_number}>
            {(item.name || item.kind === 'unknown') && <><b>{item.name || t('cas.crlLacksUnknown')}</b><br /></>}
            <span className="muted">{t('cas.crlLacksItem', {
              serial: item.serial_number, date: item.revoked_at ? formatDate(item.revoked_at) : '-', reason: t(`revocation.reasons.${item.reason}`),
            })}</span>
          </li>
        ))}
        {missing.count > NAMED && <li className="muted">{t('bulk.andMore', { count: missing.count - NAMED })}</li>}
      </ul>
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" onClick={() => setMissing(null)} disabled={submitting}>{t('common.back')}</button>
        <Btn icon="download" onClick={downloadList}>{t('crlOcsp.missingList')}</Btn>
        <Btn tone="danger" write disabled={submitting || undefined} onClick={handleSubmit}>{t('cas.crlInstallAnyway')}</Btn>
      </div>
    </AtelierDialog>
  )
  return (
    <AtelierDialog title={title} size="narrow" onClose={handleClose} testId="upload-crl-dialog">
      <form onSubmit={handleSubmit}>
        <p className="notice"><Icon name="crl" /><span>{t('cas.uploadCrlHint')}</span></p>
        <div className="form-fields">
          <div className="field full">
            <label htmlFor="ucm-ca-crl-pem">{t('cas.uploadCrlPaste')}</label>
            <textarea id="ucm-ca-crl-pem" className="mono" rows={6} spellCheck={false} placeholder="-----BEGIN X509 CRL-----" value={pemContent}
              onChange={(e) => { setPemContent(e.target.value); if (e.target.value) setCrlFile(null) }} />
          </div>
          <div className="field full">
            <label htmlFor="ucm-ca-crl-file">{t('cas.uploadCrlPick')}</label>
            <input id="ucm-ca-crl-file" type="file" accept=".crl,.pem,.der,application/pkix-crl,application/x-pem-file"
              onChange={(e) => {
                const f = e.target.files?.[0] || null
                setCrlFile(f)
                if (f) setPemContent('')
              }} />
            {fileTooLarge && <p className="field-error"><Icon name="warning" /><span>{t('cas.uploadCrlTooLarge')}</span></p>}
          </div>
        </div>
        <div className="modal-actions">
          <button type="button" className="btn" onClick={handleClose} disabled={submitting}>{t('common.cancel')}</button>
          <button type="submit" className="btn primary" data-write="" disabled={!canSubmit}>{t('cas.uploadCrl')}</button>
        </div>
      </form>
    </AtelierDialog>
  )
}
