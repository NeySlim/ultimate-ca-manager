/**
 * The mockup's revokeDialog(): the warning, the name, « Motif » (the RFC 5280 reasons), what the
 * reason means, Annuler and the danger button. The product asks about the other member of a hybrid
 * pair (RFC 9763). Props: open, onClose, onConfirm(reason[, { revokeRelated }]), certificate, loading, count, title, warning, allowHold,
 * pairs (a bulk selection holding a member of a pair the server would act on), items (a bulk's [{ id, name }], named), caCertificate, issuer (the issuing CA; looked up from certificate.caref when absent): under a CA in the
 * CA/Browser Forum mode only the reasons BR 7.2.2 allows are offered.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AtelierDialog, Icon } from '../../../components/atelier'
import { casService, certificatesService } from '../../../services'
import { reasonsFor } from '../../../lib/revocationReasons'
import { BulkItemList } from '../../../components/bulk/BulkDialogs'

export function RevokeDialog(props) {
  if (!props.open) return null
  return <RevokeBody {...props} />
}

function RevokeBody({ onClose, onConfirm, certificate, loading = false, count = 1, title, warning, allowHold = true,
  pairs = false, items = null, caCertificate = false, issuer: givenIssuer }) {
  const { t } = useTranslation()
  const issuer = useIssuer(givenIssuer, certificate?.caref)
  const reasons = reasonsFor(issuer, { caCertificate, allowHold })
  // A CA certificate revoked under a CA in the mode carries a reason the operator chose
  const ask = !reasons.includes('unspecified')
  const [chosen, setReason] = useState('unspecified')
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
  const checking = related === 'loading'
  const name = certificate?.name || certificate?.common_name || certificate?.cn || certificate?.descr || ''
  const help = count > 1 ? t('revocation.bulkReasonHelp') : t(allowHold ? 'revocation.reasonHelp' : 'revocation.reasonHelpNoHold')
  const submit = () => {
    if (loading || checking || !reason) return
    if (hasRelated) onConfirm(reason, { revokeRelated })
    else onConfirm(reason)
  }
  return (
    <AtelierDialog title={title || t('revocation.dialogTitle')} size="narrow" onClose={onClose} testId="revoke-dialog">
      <>
        <div className="notice warn"><Icon name="warning" /><span>{warning || t('revocation.notice')}{certificate?.source === 'msca' && <> {t('certificates.revokeMscaWarning')}</>}</span></div>
        {name && <p style={{ marginBottom: 20, overflowWrap: 'anywhere' }}>{name}</p>}
        {items?.length > 0 && <BulkItemList items={items} style={{ marginBottom: 20 }} />}
        {/* noRevAvail (RFC 9608): never in a CRL; OCSP answers it only under a CA UCM signs for (#477) */}
        {certificate?.no_rev_avail === true && (
          <div className="notice" data-testid="revoke-local-only"><Icon name="clock" /><span>{t(certificate.ocsp_answers_revocation === false ? 'certificates.revokeLocalOnlyUnanswered' : 'certificates.revokeLocalOnly')}</span></div>
        )}
        <label className="field">{t('revocation.reason')}
          <select id="revoke-reason" value={reason} onChange={(e) => setReason(e.target.value)} data-testid="revoke-reason">
            {ask && <option value="" disabled>{t('revocation.chooseReason')}</option>}
            {reasons.map((r) => <option key={r} value={r}>{t(`revocation.reasons.${r}`)}</option>)}
          </select>
        </label>
        <p className="small muted" style={{ marginTop: 14 }}>{reason && t(`revocation.hints.${reason}`)} {help}</p>
        {issuer?.cabf_mode && <p className="small muted" data-testid="revoke-cabf-note">{t('revocation.cabfNote')}</p>}
        {hasRelated && (
          <label className="checkbox-line" htmlFor="revoke-related">
            <input type="checkbox" id="revoke-related" checked={revokeRelated} onChange={(e) => setRevokeRelated(e.target.checked)}
              aria-label={relatedLabel} aria-describedby="revoke-related-hint" />
            <span>{relatedLabel}<small id="revoke-related-hint" className="muted" style={{ display: 'block' }}>{t(pairs ? 'revocation.revokeRelatedBulkHint' : 'revocation.revokeRelatedHint')}</small></span>
          </label>
        )}
        <div className="modal-actions">
          <button type="button" className="btn" data-action="close-modal" onClick={onClose} disabled={loading || undefined}>{t('common.cancel')}</button>
          <button type="button" className="btn danger" data-write="" data-confirm-revoke={certId} disabled={loading || checking || !reason || undefined} onClick={submit}>{t('revocation.confirm')}</button>
        </div>
      </>
    </AtelierDialog>
  )
}

/** The issuing CA: *given*, else the CA whose refid is *caref*, from the list a screen just read. */
function useIssuer(given, caref) {
  const [found, setFound] = useState(null)
  useEffect(() => {
    if (given || !caref) return undefined
    let live = true
    casService.getAll({ reuse: true })
      .then((res) => {
        const list = res?.data ?? res
        if (live && Array.isArray(list)) setFound(list.find((ca) => ca.refid === caref) || null)
      })
      .catch(() => { /* unknown: every reason is offered, the server decides */ })
    return () => { live = false }
  }, [given, caref])
  return given || found
}

export default RevokeDialog
