/**
 * DeleteCATreeDialog: deleting a CA that issued sub-CAs or certificates (#490).
 *
 * Alone it cannot go; the option deletes it with everything below it once its name is typed.
 * The refusals the server knows (bindings, CAs outside the caller's scope, revocations it may not make)
 * are listed with their reason.
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { casService } from '../../services'
import { AtelierDialog, Icon } from '../atelier'
import { treeCounts } from '../../lib/caTreeCounts'
import { CABF_SUBSCRIBER_REASONS, TREE_DELETION_REASON } from '../../lib/revocationReasons'

/** One refusal of the server, worded in the locale; a binding as the server says it, with the names it gives */
function refusalText(t, blocker) {
  const policies = blocker.names?.length ? blocker.names.map((n) => `"${n}"`).join(', ') : ''
  const worded = {
    out_of_scope: () => t('cas.deleteTree.outOfScope'),
    revoke_out_of_scope: () => t('cas.deleteTree.revokeOutOfScope', { count: blocker.count }),
    too_large: () => t('cas.deleteTree.tooLarge', { max: blocker.max_certificates }),
    // The policy is named only when the server named it (the caller reads policies)
    approval: () => policies ? t('cas.deleteTree.approvalNamed', { count: blocker.count, policies })
      : t('cas.deleteTree.approval', { count: blocker.count }),
    policy_error: () => t('cas.deleteTree.policyError'),
  }[blocker.reason]
  if (worded) return `${blocker.ca_name}: ${worded()}`
  const names = blocker.names?.length ? ` (${blocker.names.join(', ')})` : ''
  return `${blocker.ca_name}: ${blocker.message}${names}`
}

/** hsm: a CA the caller sees keeps its key in an HSM, which the deletion never destroys */
export function DeleteCATreeDialog({ ca, tree, hsm = false, onClose, onDeleted, onMutate }) {
  const { t } = useTranslation()
  const [cascade, setCascade] = useState(false)
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [refusals, setRefusals] = useState(tree?.blockers || [])
  const [failure, setFailure] = useState('')
  // Certificates the refused request revoked first: they stay revoked, said next to the refusals
  const [revokedFirst, setRevokedFirst] = useState(0)
  // The server revokes these before deleting them, for a reason BR 7.2.2 allows a subscriber certificate
  const toRevoke = tree?.cabf_to_revoke || 0
  const [reason, setReason] = useState(TREE_DELETION_REASON)
  const name = tree?.name || ''
  const matches = typed.trim() === name && name !== ''
  const canSubmit = cascade && matches && refusals.length === 0 && !busy

  const close = () => { if (!busy) onClose?.() }

  const submit = async (e) => {
    e?.preventDefault?.()
    if (!canSubmit) return
    setBusy(true)
    setFailure('')
    try {
      onMutate?.()
      const res = toRevoke > 0 ? await casService.deleteTree(ca.id, name, reason) : await casService.deleteTree(ca.id, name)
      onDeleted?.((res?.data ?? res)?.deleted || null)
    } catch (err) {
      const blockers = err?.data?.details?.blockers
      if (Array.isArray(blockers) && blockers.length) {
        setRefusals(blockers)
        setRevokedFirst(err?.data?.details?.revoked || 0)
      }
      else setFailure(err?.message || t('common.deleteFailed'))
      setBusy(false)
    }
  }

  return (
    <AtelierDialog title={t('cas.deleteTree.title', { name })} size="narrow" onClose={close} testId="ca-delete-tree-dialog">
      <form onSubmit={submit}>
        <p className="notice warn"><Icon name="warning" /><span>{t('cas.deleteTree.issued')}</span></p>
        <label className="checkbox-line" htmlFor="ca-delete-tree-option">
          <input type="checkbox" id="ca-delete-tree-option" checked={cascade} onChange={(e) => setCascade(e.target.checked)}
            data-testid="ca-delete-tree-option" aria-describedby="ca-delete-tree-counts" />
          <span>{t('cas.deleteTree.option')}
            <small id="ca-delete-tree-counts" className="muted" style={{ display: 'block' }} data-testid="ca-delete-tree-counts">
              {treeCounts(t, 'cas.deleteTree.counts', tree?.sub_cas ?? 0, tree?.certificates ?? 0)}
            </small>
          </span>
        </label>
        {cascade && (
          <>
            <p className="notice bad" data-testid="ca-delete-tree-stops"><Icon name="block" /><span>{t('cas.deleteTree.stops')}</span></p>
            {hsm && <p className="notice" data-testid="ca-delete-tree-hsm"><Icon name="chip" /><span>{t('confirmDelete.hsmKeysStay')}</span></p>}
            {tree?.kept_revocations > 0 && (
              <p className="notice" data-testid="ca-delete-tree-kept"><Icon name="block" />
                <span>{t('confirmDelete.keptRevocations', { count: tree.kept_revocations })}</span></p>
            )}
            {toRevoke > 0 && (
              <div className="notice warn" data-testid="ca-delete-tree-cabf"><Icon name="warning" />
                <span>{t('cas.deleteTree.cabfRevoke', { count: toRevoke })}
                  <label className="field full" htmlFor="ca-delete-tree-cabf-reason" style={{ display: 'block' }}>
                    <span>{t('cas.deleteTree.cabfReason')}</span>
                    <select id="ca-delete-tree-cabf-reason" value={reason} onChange={(e) => setReason(e.target.value)}
                      data-testid="ca-delete-tree-cabf-reason" disabled={busy}>
                      {CABF_SUBSCRIBER_REASONS.map((r) => <option key={r} value={r}>{t(`revocation.reasons.${r}`)}</option>)}
                    </select>
                  </label>
                </span>
              </div>
            )}
            {tree?.mtls_enrolments > 0 && (
              <p className="notice warn" data-testid="ca-delete-tree-enrolments"><Icon name="warning" />
                <span>{[t('cas.deleteTree.enrolments', { count: tree.mtls_enrolments }),
                  tree.mtls_accounts?.length ? t('cas.deleteTree.enrolmentAccounts', { names: tree.mtls_accounts.join(', ') }) : null,
                  tree.includes_own_enrolment ? t('cas.deleteTree.ownEnrolment') : null].filter(Boolean).join(' ')}</span>
              </p>
            )}
            {refusals.length > 0 && (
              <div className="notice bad" role="alert" data-testid="ca-delete-tree-refusals">
                <Icon name="warning" />
                <span><strong>{t('cas.deleteTree.refused')}</strong>
                  <ul className="link-list">
                    {refusals.map((b, i) => <li key={`${b.ca_id}-${i}`} className="small">{refusalText(t, b)}</li>)}
                  </ul>
                  {revokedFirst > 0 && (
                    <span className="small" style={{ display: 'block' }} data-testid="ca-delete-tree-revoked">
                      {t('cas.deleteTree.revokedFirst', { count: revokedFirst })}
                    </span>
                  )}
                </span>
              </div>
            )}
            <div className="field full">
              <label htmlFor="ca-delete-tree-name">{t('cas.deleteTree.typeName')} <strong className="mono">{name}</strong></label>
              <input id="ca-delete-tree-name" type="text" value={typed} autoComplete="off" spellCheck={false} data-autofocus=""
                onChange={(e) => setTyped(e.target.value)} data-testid="ca-delete-tree-name"
                aria-invalid={(typed.length > 0 && !matches) || undefined} disabled={refusals.length > 0} />
            </div>
          </>
        )}
        {failure && <p className="field-error" role="alert"><Icon name="warning" /><span>{failure}</span></p>}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={close} disabled={busy}>{t('common.cancel')}</button>
          <button type="submit" className="btn danger" data-write="" disabled={!canSubmit} data-testid="ca-delete-tree-submit">
            {t('cas.deleteTree.submit')}
          </button>
        </div>
      </form>
    </AtelierDialog>
  )
}
