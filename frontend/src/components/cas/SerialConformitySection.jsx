/**
 * A CA certificate whose serial is not positive (RFC 5280 §4.1.2.2) or that cryptography refuses:
 * the notice, the same-key reissue of a root UCM holds the key of, and the certificates it replaced.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../atelier/Icon'
import { AtelierDialog } from '../atelier/AtelierDialog'
import { TextLink } from '../atelier/Btn'
import { RecordList, RecordRow } from '../atelier/Detail'
import { ValidityDaysHint } from '../atelier/ValidityDaysHint'
import { validityHintId } from '../../lib/duration'
import { SideAction } from './SideField'
import { casService } from '../../services'
import { useNotification } from '../../contexts/NotificationContext'
import { downloadBlob, extractData, formatDate } from '../../lib/utils'
import { sanitizeDownloadName } from '../../lib/filename'

export function SerialConformitySection({ ca, canWrite = false, onChanged }) {
  const { t } = useTranslation()
  const { showError } = useNotification()
  const [open, setOpen] = useState(false)
  const issues = ca?.conformity_issues || []
  const serial = issues.find((i) => i.code === 'serial_non_positive')
  const unreadable = issues.some((i) => i.code === 'certificate_unreadable')
  const previous = ca?.previous_certificates || []
  if (!serial && !unreadable && !previous.length) return null

  const byParent = serial?.action === 'reissue_by_parent'
  // A root the library refuses carries no action: UCM cannot sign from what it cannot read
  const sameKey = serial?.action === 'reissue_same_key'
  const noKey = sameKey && !ca.has_private_key
  const canReissue = sameKey && !noKey && canWrite
  const advice = byParent ? 'cas.serial.noticeByParent' : noKey ? 'cas.serial.noticeNoKey' : sameKey ? 'cas.serial.noticeRoot' : null

  const download = async (row) => {
    try {
      const blob = await casService.downloadPreviousCertificate(ca.id, row.id)
      downloadBlob(blob, sanitizeDownloadName(ca.name || ca.common_name || 'ca', `-serial-${row.serial_number}.pem`))
    } catch (err) {
      showError(err?.message || t('cas.exportFailed'))
    }
  }

  return (
    <>
      {serial && (
        <p className="notice warn" data-testid="serial-conformity">
          <Icon name="warning" />
          <span>
            {t('cas.serial.notice', { serial: serial.serial, reference: serial.reference })}
            {advice && <>{' '}{t(advice)}</>}
            {canReissue && <SideAction onClick={() => setOpen(true)} data-action="ca-reissue-same-key">{t('cas.serial.reissue')}</SideAction>}
          </span>
        </p>
      )}
      {unreadable && <p className="notice bad" data-testid="certificate-unreadable"><Icon name="warning" /><span>{t('cas.serial.unreadable')}</span></p>}
      {previous.length > 0 && (
        <p className="notice" data-testid="previous-certificates">
          <Icon name="cert" />
          <span>
            {t('cas.serial.previousTitle')}
            {previous.map((row) => (
              <SideAction key={row.id} onClick={() => download(row)} data-testid={`previous-certificate-${row.id}`}>
                {t('cas.serial.previousRow', { serial: row.serial_number, date: formatDate(row.replaced_at, { time: false }) })}
              </SideAction>
            ))}
          </span>
        </p>
      )}
      {open && <ReissueDialog ca={ca} onClose={() => setOpen(false)} onChanged={onChanged} />}
    </>
  )
}

const BOUND_META = { ca: 'common.ca', cross_certificate: 'cas.serial.crossCertificate' }

/** What names the old serial, each a link to its page; `count` also holds those the server did not name. */
function BoundList({ items, count, onLeave }) {
  const { t } = useTranslation()
  if (!items.length) return null
  return (
    <div data-testid="serial-aki-list" style={{ gridColumn: '1 / -1' }}>
      <RecordList label={t('common.certificates')} step={5}>
        {items.map((it, i) => (
          <RecordRow key={i} meta={BOUND_META[it.kind] && t(BOUND_META[it.kind])}
            title={<TextLink to={it.kind === 'certificate' ? `/certificates/${it.id}` : `/cas?authority=${it.id}`} onClick={onLeave}>{it.name || `#${it.id}`}</TextLink>} />
        ))}
      </RecordList>
      {count > items.length && <p className="muted small">{t('bulk.andMore', { count: count - items.length })}</p>}
    </div>
  )
}

function ReissueDialog({ ca, onClose, onChanged }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const [preview, setPreview] = useState(null)
  const [mode, setMode] = useState('keep')
  const [days, setDays] = useState('')
  const [acknowledged, setAcknowledged] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let live = true
    casService.previewReissue(ca.id)
      .then((res) => { if (live) setPreview(extractData(res) || null) })
      .catch((err) => { if (live) setPreview({ eligible: false, reason: err?.message || t('cas.serial.failed') }) })
    return () => { live = false }
  }, [ca.id, t])

  const bound = preview?.aki_serial_bound || 0
  const daysValue = Number.parseInt(days, 10)
  const daysOk = mode === 'keep' || (Number.isInteger(daysValue) && daysValue > 0)
  const ready = preview?.eligible && daysOk && (!bound || acknowledged) && !busy

  const submit = async (e) => {
    e?.preventDefault?.()
    if (!ready) return
    setBusy(true)
    const body = {}
    if (mode === 'days') body.validity_days = daysValue
    if (bound) body.acknowledge_aki = true
    try {
      const res = await casService.reissueSameKey(ca.id, body)
      showSuccess(t('cas.serial.done'))
      const updated = extractData(res)
      if (updated?.id) onChanged?.(updated)
      window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'ca' } }))
      onClose()
    } catch (err) {
      showError(err?.message || t('cas.serial.failed'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AtelierDialog title={t('cas.serial.dialogTitle')} size="narrow" onClose={() => !busy && onClose()} testId="serial-reissue-dialog">
      <form onSubmit={submit}>
        <p className="notice"><Icon name="refresh" /><span>{t('cas.serial.dialogIntro')}</span></p>
        {!preview && <p className="muted">{t('common.loading')}</p>}
        {preview && !preview.eligible && <p className="notice bad"><Icon name="block" /><span>{preview.reason}</span></p>}
        {preview?.eligible && (
          <div className="form-fields">
            <p className="muted">{t('cas.serial.issuedCount', { count: preview.issued_certificates ?? 0 })}</p>
            {preview.signature_hash && (
              <p className="muted" data-testid="serial-signature-hash">
                {t('cas.serial.signatureHash', { hash: preview.signature_hash.toUpperCase().replace(/^SHA/, 'SHA-') })}
              </p>
            )}
            <fieldset className="field full">
              <legend>{t('cas.serial.validity')}</legend>
              <div className="choice-grid">
                <label className="format-option">
                  <input type="radio" name="serialValidity" checked={mode === 'keep'} onChange={() => setMode('keep')} />
                  <span>{t('cas.serial.keepValidity', { date: preview.valid_to ? formatDate(preview.valid_to, { time: false }) : '-' })}</span>
                </label>
                <label className="format-option">
                  <input type="radio" name="serialValidity" data-testid="serial-validity-days" checked={mode === 'days'} onChange={() => setMode('days')} />
                  <span>{t('cas.serial.chooseDays')}</span>
                </label>
              </div>
            </fieldset>
            {mode === 'keep' && preview.remaining_validity_refused && (
              <p className="notice warn" data-testid="serial-keep-refused"><Icon name="warning" /><span>{preview.remaining_validity_refused}</span></p>
            )}
            {mode === 'days' && (
              <div className="field">
                <label htmlFor="serial-reissue-days">{t('cas.serial.days')}</label>
                <input id="serial-reissue-days" type="number" min="1" value={days} onChange={(e) => setDays(e.target.value)}
                  aria-describedby={validityHintId(days, 'approx-serial-reissue-days')} />
                <ValidityDaysHint id="approx-serial-reissue-days" days={days} />
              </div>
            )}
            {bound > 0 && (
              <>
                <p className="notice warn"><Icon name="warning" /><span>{t('cas.serial.akiWarning', { count: bound })}</span></p>
                <BoundList items={preview.aki_serial_bound_items || []} count={bound} onLeave={onClose} />
                <label className="checkbox-line">
                  <input type="checkbox" checked={acknowledged} onChange={(e) => setAcknowledged(e.target.checked)} data-testid="serial-aki-check" />
                  <span>{t('cas.serial.akiConfirm')}</span>
                </label>
              </>
            )}
          </div>
        )}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>{t('common.cancel')}</button>
          <button type="submit" className="btn primary" data-write="" disabled={!ready}>{t('cas.serial.reissue')}</button>
        </div>
      </form>
    </AtelierDialog>
  )
}
