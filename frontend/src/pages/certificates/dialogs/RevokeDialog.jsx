/**
 * Revoking a certificate, a CA or a selection: what it is, what the revocation really changes for the
 * clients that trust it (lib/revocationEffect), whether it can be undone, then the RFC 5280 reason. A
 * member of a hybrid pair (RFC 9763) asks about the other one.
 * onConfirm(reason[, { revokeRelated, revokePrevious }]); items: a selection's [{ id, name, certificate }]; pairs: it holds a
 * member of a pair the server would act on; issuer: the issuing CA, looked up from certificate.caref when
 * absent; suggested: the reason it opens on: under a CA in the CA/Browser Forum mode only the reasons BR 7.2.2 allows are offered.
 * keyCertificatesOf: the CA whose other certificates of the same key are offered with it, onConfirm(reason,
 * { certificates }); othersOnly: those alone are revoked. signedFiles: { signed, maybe, since }, what a code signing certificate signed.
 */
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AtelierDialog, Icon } from '../../../components/atelier'
import { casService, certificatesService } from '../../../services'
import { COMPROMISES, reasonsFor } from '../../../lib/revocationReasons'
import { effectsOf } from '../../../lib/revocationEffect'
import { KeyCertificatesChoice } from '../../../components/cas/KeyCertificatesChoice'
import { useKeyCertificates } from '../../../hooks/useKeyCertificates'
import { BulkItemList } from '../../../components/bulk/BulkDialogs'
import { filesText } from '../../../lib/codeSigning'
import { formatDate } from '../../../lib/utils'

export function RevokeDialog(props) {
  if (!props.open) return null
  return <RevokeBody {...props} />
}

function RevokeBody({ onClose, onConfirm, certificate, loading = false, title, warning, allowHold = true,
  pairs = false, items = null, caCertificate = false, issuer: givenIssuer, suggested = 'unspecified',
  keyCertificatesOf, othersOnly = false, signedFiles = null }) {
  const { t } = useTranslation()
  const revoked = useMemo(() => (items ? items.map((item) => item.certificate).filter(Boolean) : certificate ? [certificate] : []), [items, certificate])
  const cas = useIssuers(givenIssuer, revoked)
  const issuer = certificate ? givenIssuer || cas?.get(certificate.caref) || null : null
  const reasons = reasonsFor(issuer, { caCertificate, allowHold })
  // A CA certificate revoked under a CA in the mode carries a reason the operator chose
  const ask = !reasons.includes('unspecified')
  const [chosen, setReason] = useState(suggested)
  const reason = reasons.includes(chosen) ? chosen : ask ? '' : 'unspecified'
  const [revokeRelated, setRevokeRelated] = useState(true)
  // 'loading' | 'revocable' | 'none' | 'unknown' (the lookup failed: the server decides)
  const [related, setRelated] = useState('none')
  const relatedId = certificate?.related_certificate_id ?? null
  const certId = certificate?.id
  const hasRelated = pairs || related === 'revocable' || related === 'unknown'
  const relatedLabel = t(pairs ? 'revocation.revokeRelatedBulk' : 'revocation.revokeRelated')
  useEffect(() => {
    if (relatedId == null) return undefined
    let live = true
    setRelated('loading')
    certificatesService.getById(relatedId)
      .then((res) => {
        const other = res?.data ?? res
        if (live) setRelated(other && other.related_certificate_id === certId && !other.revoked && !other.archived ? 'revocable' : 'none')
      })
      .catch(() => { if (live) setRelated('unknown') })
    return () => { live = false }
  }, [relatedId, certId])
  const others = useKeyCertificates(keyCertificatesOf, reason, othersOnly)
  const checking = related === 'loading' || others.entries === null
  const nothing = othersOnly && !others.selected.length
  // The earlier certificates a renewal kept valid: one certificate says how many, a list row only that it was renewed
  const previous = certificate?.previous_versions?.valid || 0
  const bulkPrevious = items?.some((item) => item.certificate?.renewed_at)
  const [revokePrevious, setRevokePrevious] = useState(true)
  // A request for approval covers them all: the server refuses to leave one out
  const heldBy = certificate?.old_certificate_default?.held_by
  const name = certificate?.name || certificate?.common_name || certificate?.cn || certificate?.descr || ''
  // Said once the CAs are read: an effect named before would change under the reader's eyes
  const effects = cas ? effectsOf(revoked, givenIssuer && certificate ? new Map([[certificate.caref, givenIssuer]]) : cas, reason) : []
  const hold = reason === 'certificateHold'
  const submit = () => {
    if (loading || checking || !reason || nothing) return
    const choices = { ...(hasRelated && { revokeRelated: !!heldBy || revokeRelated }), ...(previous > 0 && { revokePrevious: !!heldBy || revokePrevious }) }
    if (keyCertificatesOf) onConfirm(reason, others.asked ? { certificates: others.asked } : {})
    else if (Object.keys(choices).length) onConfirm(reason, choices)
    else onConfirm(reason)
  }
  return (
    <AtelierDialog title={title || t('revocation.dialogTitle')} size="narrow" onClose={onClose} testId="revoke-dialog">
      <>
        {name && <p className="revoke-name">{name}</p>}
        {items?.length > 0 && <BulkItemList items={items} style={{ marginBottom: 20 }} />}
        <div className="notice warn" data-testid="revoke-effect"><Icon name="warning" />
          <div className="notice-lines">
            {warning && <p>{warning}</p>}
            {effects.map(({ effect, count }) => (
              <p key={effect} data-effect={effect}>
                {effects.length > 1 && <strong>{t('revocation.effectCount', { count, total: revoked.length })} </strong>}{t(`revocation.effect.${effect}`)}
              </p>
            ))}
            {signedFiles && signedFiles.signed + signedFiles.maybe > 0 && <p data-testid="revoke-signed-files"><strong>{t('codeSigning.signedSince', { files: filesText(t, signedFiles), date: formatDate(signedFiles.since) })}</strong></p>}
            <p>{t(hold ? 'revocation.temporary' : 'revocation.permanent')}</p>
          </div>
        </div>
        <label className="field">{t('revocation.reason')}
          <select id="revoke-reason" value={reason} onChange={(e) => setReason(e.target.value)} data-testid="revoke-reason">
            {ask && <option value="" disabled>{t('revocation.chooseReason')}</option>}
            {reasons.map((r) => <option key={r} value={r}>{t(`revocation.reasons.${r}`)}</option>)}
          </select>
        </label>
        {reason && !hold && <p className="small muted" style={{ marginTop: 14 }}>{t(`revocation.hints.${reason}`)}
          {COMPROMISES.includes(reason) && <strong data-testid="revoke-key-refused"> {t('revocation.neverCertifiedAgain')}</strong>}</p>}
        {issuer?.cabf_mode && <p className="small muted" data-testid="revoke-cabf-note">{t('revocation.cabfNote')}</p>}
        <KeyCertificatesChoice choice={others} />
        {hasRelated && (
          <label className="checkbox-line" htmlFor="revoke-related">
            <input type="checkbox" id="revoke-related" checked={!!heldBy || revokeRelated} disabled={!!heldBy} onChange={(e) => setRevokeRelated(e.target.checked)}
              aria-label={relatedLabel} aria-describedby="revoke-related-hint" />
            <span>{relatedLabel}<small id="revoke-related-hint" className="muted" style={{ display: 'block' }}>{heldBy ? t('revocation.heldTogether', { policy: heldBy }) : t(pairs ? 'revocation.revokeRelatedBulkHint' : 'revocation.revokeRelatedHint')}</small></span>
          </label>
        )}
        {previous > 0 && (
          <label className="checkbox-line revoke-previous" htmlFor="revoke-previous">
            <input type="checkbox" id="revoke-previous" checked={!!heldBy || revokePrevious} disabled={!!heldBy} onChange={(e) => setRevokePrevious(e.target.checked)}
              aria-describedby="revoke-previous-hint" />
            <span>{t('previousVersions.revokeToo', { count: previous })}<small id="revoke-previous-hint" className="muted" style={{ display: 'block' }}>{heldBy ? t('revocation.heldTogether', { policy: heldBy }) : t('previousVersions.revokeTooHint')}</small></span>
          </label>
        )}
        {bulkPrevious && <p className="small muted" data-testid="revoke-previous-bulk">{t('previousVersions.revokeTooBulk')}</p>}
        <div className="modal-actions">
          <button type="button" className="btn" data-action="close-modal" onClick={onClose} disabled={loading || undefined}>{t('common.cancel')}</button>
          <button type="button" className="btn danger" data-write="" data-confirm-revoke={certId} disabled={loading || checking || !reason || nothing || undefined} onClick={submit}>{t('revocation.confirm')}</button>
        </div>
      </>
    </AtelierDialog>
  )
}

/** The CAs of *certs* by refid, from the list a screen just read: null while it is read, empty when it cannot be. */
function useIssuers(given, certs) {
  const needed = !given && certs.some((cert) => cert.caref)
  const [found, setFound] = useState(null)
  useEffect(() => {
    if (!needed) return undefined
    let live = true
    casService.getAll({ reuse: true })
      .then((res) => {
        const list = res?.data ?? res
        if (live) setFound(new Map(Array.isArray(list) ? list.map((ca) => [ca.refid, ca]) : []))
      })
      .catch(() => { if (live) setFound(new Map()) }) // unknown: every reason is offered, the server decides
    return () => { live = false }
  }, [needed])
  return needed ? found : NO_CA
}

const NO_CA = new Map()

export default RevokeDialog
