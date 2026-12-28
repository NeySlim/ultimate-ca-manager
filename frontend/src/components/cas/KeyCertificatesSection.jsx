/**
 * The certificates of a CA's key beside the one it holds: those it replaced, each valid until its end
 * unless revoked, and on a revoked CA the notice of what is still accepted.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../atelier/Icon'
import { IconBtn } from '../atelier/Btn'
import { RecordList, RecordRow } from '../atelier/Detail'
import { SideAction } from './SideField'
import { KeyCertificateLine } from './KeyCertificatesChoice'
import { RevokeDialog } from '../../pages/certificates/dialogs/RevokeDialog'
import { casService } from '../../services'
import { useNotification } from '../../contexts'
import { downloadBlob, extractData, formatDate } from '../../lib/utils'
import { sanitizeDownloadName } from '../../lib/filename'
import { serialHex } from '../../lib/certificateDetail'
import { useCaRevocation } from '../../hooks/useCaRevocation'

export function ReplacedCertificatesSection({ ca, canWrite, onChanged }) {
  const { t } = useTranslation()
  const { showError } = useNotification()
  const [target, setTarget] = useState(null)
  const { busy, submit } = useCaRevocation(onChanged)
  const rows = ca?.previous_certificates || []
  if (!rows.length) return null

  const download = async (row) => {
    try {
      const blob = await casService.downloadPreviousCertificate(ca.id, row.id)
      downloadBlob(blob, sanitizeDownloadName(ca.name || ca.common_name || 'ca', `-serial-${row.serial_number}.pem`))
    } catch (err) {
      showError(err?.message || t('cas.exportFailed'))
    }
  }
  const revoke = (reason) => {
    const { fingerprint_sha256: fingerprint } = target
    setTarget(null)
    submit(() => casService.revokeKeyCertificates(ca.id, { certificates: [fingerprint], reason }), t('cas.replaced.revoked'))
  }

  return (
    <section className="ca-side-section" data-testid="replaced-certificates">
      <h3 className="section-title">{t('cas.replaced.title')}</h3>
      <RecordList label={t('cas.replaced.title')}>
        {rows.map((row) => {
          const state = row.revoked ? 'revoked' : row.expired ? 'expired' : 'valid'
          return (
            <RecordRow key={row.id}
              title={<span className="mono" style={{ overflowWrap: 'anywhere' }}>{serialHex(row.serial_number)}</span>}
              meta={t(`cas.replaced.reason.${row.reason}`, { date: formatDate(row.replaced_at, { time: false }), defaultValue: t('cas.replaced.on', { date: formatDate(row.replaced_at, { time: false }) }) })}
              extra={(
                <span className="ca-badges">
                  <span className={`badge ${state === 'valid' ? '' : 'bad'}`}><Icon name={state === 'valid' ? 'clock' : 'warning'} />
                    {t(`cas.replaced.state.${state}`, { date: formatDate(row.valid_to, { time: false }) })}</span>
                </span>
              )}
              action={(
                <>
                  <IconBtn icon="download" quiet label={t('export.title')} onClick={() => download(row)} />
                  {canWrite && state === 'valid' && row.issuer_held && (
                    <button type="button" className="btn danger" data-write="" disabled={busy || undefined} onClick={() => setTarget(row)}>{t('common.revoke')}</button>
                  )}
                </>
              )} />
          )
        })}
      </RecordList>
      <RevokeDialog open={!!target} onClose={() => setTarget(null)} onConfirm={revoke} allowHold={false} caCertificate
        title={t('cas.replaced.revokeTitle')} warning={t('cas.replaced.revokeWarning')}
        certificate={target && { name: ca.name || ca.common_name, caref: target.issuer_caref ?? undefined }} />
    </section>
  )
}

/** On a revoked CA: the certificates of its key still accepted, and the way to revoke them. */
export function LeftValidNotice({ ca, canWrite, onChanged }) {
  const { t } = useTranslation()
  const [left, setLeft] = useState([])
  const [open, setOpen] = useState(false)
  const [round, setRound] = useState(0)
  const { busy, submit } = useCaRevocation(onChanged)
  useEffect(() => {
    const again = () => setRound((n) => n + 1)
    window.addEventListener('ucm:data-changed', again)
    return () => window.removeEventListener('ucm:data-changed', again)
  }, [])
  useEffect(() => {
    let live = true
    casService.getKeyCertificates(ca.id)
      .then((res) => { if (live) setLeft((extractData(res) || []).filter((e) => !e.revoked && !e.expired)) })
      .catch(() => { if (live) setLeft([]) })
    return () => { live = false }
  }, [ca.id, round])
  if (!left.length) return null
  const here = left.some((e) => e.action === 'revoke')
  const revoke = (reason, options) => {
    setOpen(false)
    submit(() => casService.revokeKeyCertificates(ca.id, { ...options, reason }), t('cas.keyCerts.revoked'))
  }
  return (
    <div className="notice warn" data-testid="key-certificates-left"><Icon name="warning" />
      <div className="notice-lines">
        <p>{t('cas.keyCerts.left')}</p>
        {left.map((entry) => <p key={entry.fingerprint_sha256}><KeyCertificateLine entry={entry} brief /></p>)}
        {canWrite && here && <p><SideAction disabled={busy || undefined} onClick={() => setOpen(true)} data-action="ca-revoke-left">{t('cas.keyCerts.revokeThem')}</SideAction></p>}
      </div>
      <RevokeDialog open={open} onClose={() => setOpen(false)} onConfirm={revoke} allowHold={false} caCertificate
        title={t('cas.keyCerts.revokeTitle')} warning={t('cas.keyCerts.revokeWarning')} suggested={ca.revoke_reason} keyCertificatesOf={ca} othersOnly />
    </div>
  )
}
