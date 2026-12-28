/**
 * CrossCertificatesSection — the cross-certificates a CA carries beside its own
 * certificate (#400): list, attach, serve, export, detach, and cross-sign from UCM.
 */
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApprovalSent } from '../approvals/ApprovalSent'
import { heldBy } from '../approvals/held'
import { Icon } from '../atelier/Icon'
import { AtelierDialog } from '../atelier/AtelierDialog'
import { IconBtn } from '../atelier/Btn'
import { RecordList, RecordRow } from '../atelier/Detail'
import { ValidityDaysHint } from '../atelier/ValidityDaysHint'
import { validityHintId } from '../../lib/duration'
import { casService } from '../../services'
import { useNotification } from '../../contexts'
import { extractData, formatDate, downloadBlob } from '../../lib/utils'
import { certificateFileToPem, commonNameOf, crossStateOf } from '../../lib/crossCertificates'
import { signingCas, withLevels } from '../../lib/caSelection'
import { sanitizeDownloadName } from '../../lib/filename'
import { reportFailure } from '../../lib/cabfReport'
import { useCaRevocation } from '../../hooks/useCaRevocation'
import { RevokeDialog } from '../../pages/certificates/dialogs/RevokeDialog'
import { showWarnings } from '../../lib/notices'

const STATE_TONE = { revoked: 'bad', expired: 'bad', notYetValid: 'warn', caRevoked: 'warn', keyCompromised: 'bad' }

function AttachModal({ open, onClose, ca, onDone }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning } = useNotification()
  const [pem, setPem] = useState('')
  const [file, setFile] = useState(null)
  const [served, setServed] = useState(false)
  const [busy, setBusy] = useState(false)

  const submit = async (e) => {
    e?.preventDefault?.()
    setBusy(true)
    try {
      const certificate = file ? await certificateFileToPem(file) : pem.trim()
      const res = await casService.attachCrossCertificate(ca.id, certificate, { served })
      showWarnings(extractData(res)?.warnings || [], showWarning)
      showSuccess(t('crossCerts.attached'))
      setPem(''); setFile(null); setServed(false)
      onDone()
      onClose()
    } catch (err) {
      showError(err?.message || t('crossCerts.attachFailed'))
    } finally {
      setBusy(false)
    }
  }

  if (!open) return null
  return (
    <AtelierDialog title={t('crossCerts.attachTitle')} size="narrow" onClose={() => !busy && onClose()} testId="cross-attach-dialog">
      <form onSubmit={submit}>
        <p className="notice"><Icon name="link" /><span>{t('crossCerts.attachHint')}</span></p>
        <div className="form-fields">
          <div className="field full">
            <label htmlFor="cross-attach-pem">{t('cas.uploadCertPaste')}</label>
            <textarea id="cross-attach-pem" className="mono" rows={6} spellCheck={false} placeholder="-----BEGIN CERTIFICATE-----" value={pem}
              onChange={(e) => { setPem(e.target.value); if (e.target.value) setFile(null) }} />
          </div>
          <div className="field full">
            <label htmlFor="cross-attach-file">{t('cas.uploadCertPick')}</label>
            <input id="cross-attach-file" type="file" accept=".pem,.crt,.cer,.der"
              onChange={(e) => { const f = e.target.files?.[0] || null; setFile(f); if (f) setPem('') }} />
          </div>
          <label className="checkbox-line field full">
            <input type="checkbox" checked={served} onChange={(e) => setServed(e.target.checked)} />
            {t('crossCerts.serveNow')}
          </label>
        </div>
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>{t('common.cancel')}</button>
          <button type="submit" className="btn primary" data-write="" disabled={busy || (!pem.trim() && !file)}>{t('crossCerts.attach')}</button>
        </div>
      </form>
    </AtelierDialog>
  )
}

function CrossSignModal({ open, onClose, ca, onDone }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning, showConfirm } = useNotification()
  const [issuers, setIssuers] = useState([])
  const [unlistedIssuers, setUnlistedIssuers] = useState(0)
  const [issuerId, setIssuerId] = useState('')
  const [validityDays, setValidityDays] = useState('')
  const [pathLength, setPathLength] = useState('')
  const [busy, setBusy] = useState(false)
  const [held, setHeld] = useState(null)

  useEffect(() => {
    if (!open) return undefined
    let cancelled = false
    casService.getAll().then((res) => {
      if (cancelled) return
      const all = extractData(res) || []
      const others = all.filter(c => c.id !== ca.id)
      const usable = signingCas(others).filter(c => c.status === 'Active')
      setIssuers(withLevels(t, all, usable, (c) => c.name || c.common_name))
      setUnlistedIssuers(others.length - signingCas(others).length)
    }).catch(() => { if (!cancelled) { setIssuers([]); setUnlistedIssuers(0) } })
    return () => { cancelled = true }
  }, [open, ca.id, t])

  const submit = async (e) => {
    e?.preventDefault?.()
    setBusy(true)
    try {
      const res = await casService.crossSign(Number(issuerId), {
        subjectCaId: ca.id,
        validityDays: validityDays ? Number(validityDays) : undefined,
        pathLength: pathLength === '' ? undefined : Number(pathLength),
      })
      if (heldBy(res)) { setHeld(heldBy(res)); return }
      showWarnings(extractData(res)?.warnings || [], showWarning)
      showSuccess(t('crossCerts.signed'))
      onDone()
      onClose()
    } catch (err) {
      reportFailure(err, t('crossCerts.signFailed'), { showError, showConfirm }, t)
    } finally {
      setBusy(false)
    }
  }

  if (!open) return null
  if (held) {
    const done = () => { setHeld(null); onClose() }
    return (
      <AtelierDialog title={t('crossCerts.signTitle')} size="narrow" onClose={done} testId="cross-sign-dialog">
        <ApprovalSent held={held} name={ca.name || ca.common_name} copy="cross" onClose={done} />
      </AtelierDialog>
    )
  }
  return (
    <AtelierDialog title={t('crossCerts.signTitle')} size="narrow" onClose={() => !busy && onClose()} testId="cross-sign-dialog">
      <form onSubmit={submit}>
        <p className="notice"><Icon name="stamp" /><span>{t('crossCerts.signHint', { name: ca.name || ca.common_name })}</span></p>
        <div className="form-fields">
          <div className="field full">
            <label htmlFor="cross-sign-issuer">{t('crossCerts.signIssuer')}</label>
            <select id="cross-sign-issuer" value={issuerId} required onChange={(e) => setIssuerId(e.target.value)}
              aria-describedby={unlistedIssuers > 0 ? 'hint-cross-sign-issuer' : undefined}>
              <option value="" disabled>{t('crossCerts.selectIssuer')}</option>
              {issuers.map(c => <option key={c.id} value={c.id}>{c.levelLabel}</option>)}
            </select>
            {unlistedIssuers > 0 && <small id="hint-cross-sign-issuer">{t('cas.notListedForSigning', { count: unlistedIssuers })}</small>}
          </div>
          <div className="field">
            <label htmlFor="cross-sign-days">{t('crossCerts.signValidity')}</label>
            <input id="cross-sign-days" type="number" min="1" value={validityDays} onChange={(e) => setValidityDays(e.target.value)}
              aria-describedby={validityHintId(validityDays, 'approx-cross-sign-days')} />
            <ValidityDaysHint id="approx-cross-sign-days" days={validityDays} />
          </div>
          <div className="field">
            <label htmlFor="cross-sign-pathlen">{t('cas.pathLength')}</label>
            <input id="cross-sign-pathlen" type="number" min="0" value={pathLength} onChange={(e) => setPathLength(e.target.value)} />
          </div>
        </div>
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>{t('common.cancel')}</button>
          <button type="submit" className="btn primary" data-write="" disabled={busy || !issuerId}>{t('crossCerts.sign')}</button>
        </div>
      </form>
    </AtelierDialog>
  )
}

/** Detaching a cross-certificate still accepted: it changes nothing for the clients, revoking it does. */
function DetachDialog({ row, onClose, onDetach, onRevoke }) {
  const { t } = useTranslation()
  const issuer = commonNameOf(row.issuer)
  return (
    <AtelierDialog title={t('crossCerts.detachTitle')} size="narrow" onClose={onClose} testId="cross-detach-dialog">
      <div className="notice warn"><Icon name="warning" />
        <div className="notice-lines">
          <p>{t('crossCerts.detachStillValid', { issuer, date: formatDate(row.valid_to, { time: false }) })}</p>
          <p>{t(row.issuer_held ? 'crossCerts.detachRevokeFirst' : 'crossCerts.detachRevokeOutside', { issuer })}</p>
        </div>
      </div>
      <div className="modal-actions">
        <button type="button" className="btn" onClick={onClose}>{t('common.cancel')}</button>
        <button type="button" className="btn" data-write="" onClick={onDetach}>{t('crossCerts.detachOnly')}</button>
        {row.issuer_held && <button type="button" className="btn danger" data-write="" onClick={onRevoke}>{t('common.revoke')}</button>}
      </div>
    </AtelierDialog>
  )
}

export function CrossCertificatesSection({ ca, canWrite }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showConfirm } = useNotification()
  const [rows, setRows] = useState(null)
  const [attachOpen, setAttachOpen] = useState(false)
  const [signOpen, setSignOpen] = useState(false)
  const [detaching, setDetaching] = useState(null)
  const [revoking, setRevoking] = useState(null)

  const load = useCallback(async () => {
    try {
      setRows(extractData(await casService.getCrossCertificates(ca.id)) || [])
    } catch {
      setRows([])
    }
  }, [ca.id])

  useEffect(() => {
    setRows(null)
    if (ca?.id && !ca.pending) load()
  }, [ca?.id, ca?.pending, load])

  const changed = () => {
    load()
    window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'ca' } }))
  }
  const { busy, submit } = useCaRevocation(changed)

  if (ca.pending || rows === null) return null
  if (rows.length === 0 && !canWrite) return null

  const toggleServed = async (row) => {
    try {
      await casService.setCrossCertificateServed(ca.id, row.id, !row.served)
      showSuccess(t(row.served ? 'crossCerts.unserved' : 'crossCerts.servedNow'))
      changed()
    } catch (err) {
      showError(err?.message || t('crossCerts.updateFailed'))
    }
  }

  const exportRow = async (row) => {
    try {
      const blob = await casService.exportCrossCertificate(ca.id, row.id, 'pem')
      downloadBlob(blob, sanitizeDownloadName(ca.name || ca.common_name || 'ca', `-cross-${row.id}.pem`))
    } catch (err) {
      showError(err?.message || t('cas.exportFailed'))
    }
  }

  const detach = async (row) => {
    if (!row.revoked && !row.expired) {
      setDetaching(row)
      return
    }
    const confirmed = await showConfirm(t('crossCerts.detachConfirm', { issuer: commonNameOf(row.issuer) }), {
      title: t('crossCerts.detach'), variant: 'danger', confirmText: t('crossCerts.detach'),
    })
    if (confirmed) await detachNow(row)
  }

  const detachNow = async (row) => {
    setDetaching(null)
    try {
      await casService.detachCrossCertificate(ca.id, row.id)
      showSuccess(t('crossCerts.detached'))
      changed()
    } catch (err) {
      showError(err?.message || t('crossCerts.updateFailed'))
    }
  }

  const revoke = (reason) => {
    const row = revoking
    setRevoking(null)
    submit(() => casService.revokeCrossCertificate(ca.id, row.id, { reason }), t('crossCerts.revoked'))
  }

  // A section of the side panel: the record list of the mockup, one row per cross-certificate
  return (
    <>
      <section className="ca-side-section" data-testid="cross-certificates">
        <h3 className="section-title">{t('crossCerts.title')}</h3>
        <RecordList empty={t('crossCerts.none')}>
          {rows.map((row) => {
            const state = crossStateOf(row)
            return (
              <RecordRow key={row.id}
                title={<span title={row.issuer}>{t('crossCerts.issuedBy', { issuer: commonNameOf(row.issuer) })}</span>}
                meta={`${formatDate(row.valid_from, { time: false })} - ${formatDate(row.valid_to, { time: false })}`}
                extra={(row.served || state) && (
                  <span className="ca-badges">
                    {row.served && <span className="badge good"><Icon name="check" />{t('crossCerts.served')}</span>}
                    {state && <span className={`badge ${STATE_TONE[state]}`}><Icon name={state === 'notYetValid' ? 'clock' : 'warning'} />{t(`crossCerts.state.${state}`)}</span>}
                  </span>
                )}
                action={(
                  <>
                    <IconBtn icon="download" quiet label={t('export.title')} onClick={() => exportRow(row)} />
                    {canWrite && (
                      <>
                        <button type="button" className="btn" data-write="" onClick={() => toggleServed(row)} disabled={!row.served && !!state}>
                          {row.served ? t('crossCerts.stopServing') : t('crossCerts.serve')}
                        </button>
                        {row.issuer_held && !row.revoked && !row.expired && (
                          <button type="button" className="btn danger" data-write="" disabled={busy || undefined} onClick={() => setRevoking(row)}>{t('common.revoke')}</button>
                        )}
                        <IconBtn icon="unlink" quiet write label={t('crossCerts.detach')} onClick={() => detach(row)} />
                      </>
                    )}
                  </>
                )}
              />
            )
          })}
        </RecordList>
        {canWrite && (
          <div className="ca-side-tools">
            <button type="button" className="btn" data-write="" onClick={() => setAttachOpen(true)}><Icon name="plus" />{t('crossCerts.attach')}</button>
            <button type="button" className="btn" data-write="" onClick={() => setSignOpen(true)}><Icon name="stamp" />{t('crossCerts.sign')}</button>
          </div>
        )}
      </section>
      {detaching && (
        <DetachDialog row={detaching} onClose={() => setDetaching(null)} onDetach={() => detachNow(detaching)}
          onRevoke={() => { setRevoking(detaching); setDetaching(null) }} />
      )}
      <RevokeDialog open={!!revoking} onClose={() => setRevoking(null)} onConfirm={revoke} allowHold={false} caCertificate
        title={t('crossCerts.revokeTitle')} certificate={revoking && { name: ca.name || ca.common_name, caref: revoking.issuer_caref ?? undefined }}
        warning={revoking ? t('crossCerts.revokeWarning', { issuer: commonNameOf(revoking.issuer) }) : undefined} />
      {canWrite && <AttachModal open={attachOpen} onClose={() => setAttachOpen(false)} ca={ca} onDone={changed} />}
      {canWrite && <CrossSignModal open={signOpen} onClose={() => setSignOpen(false)} ca={ca} onDone={changed} />}
    </>
  )
}
