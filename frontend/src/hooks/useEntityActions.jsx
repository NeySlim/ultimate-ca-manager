/**
 * useEntityActions: every action of a certificate, CA or trust store entry
 * (export, revoke, renew, delete, offline...) and the modals they open.
 * The detail window and the page slide-overs render the same list.
 *
 * Returns { actions, modals, refresh, handler }. `actions` is the ordered
 * list { id, label, icon, onClick, visible, disabled, danger, write }, items of an
 * ActionMenu (`icon` names a drawing of components/atelier); `modals` is a fragment to render once; `handler(id)` gives a visible action's callback.
 */
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNotification } from '../contexts'
import { useWebSocket } from './useWebSocket'
import { usePermission } from './index'
import { useCertificateProfiles, useSignedFiles } from './useCodeSigning'
import { useCertificateCaId } from './useCertificateCa'
import { CertificateLintModal } from '../components/CertificateLintModal'
import { KeyRecoveryRequestModal } from '../components/KeyRecoveryRequestModal'
import { ExportDialog as AtelierExport } from '../pages/certificates/dialogs/ExportDialog'
import { RevokeDialog as AtelierRevoke } from '../pages/certificates/dialogs/RevokeDialog'
import { TakeOfflineModal } from '../components/cas/TakeOfflineModal'
import { RestoreModal } from '../components/cas/RestoreModal'
import { DeleteCATreeDialog } from '../components/cas/DeleteCATreeDialog'
import { treeCounts } from '../lib/caTreeCounts'
import { ImportCaKeyModal } from '../components/cas/ImportCaKeyModal'
import { AttachHsmKeyModal } from '../components/cas/AttachHsmKeyModal'
import { UploadCACertModal } from '../pages/cas/UploadCACertModal'
import { CreateCAModal } from '../pages/cas/CreateCAModal'
import { UploadKeyModal } from '../pages/certificates/UploadKeyModal'
import { IssueCertificateDialog } from '../pages/certificates/IssueCertificateDialog'
import { TemplateFromCertificateModal } from '../pages/certificates/TemplateFromCertificateModal'
import { certificatesService, casService, userCertificatesService } from '../services'
import { ENTITY_RESOURCE, entityService, entityTitle } from '../lib/entityDetail'
import { isOnHold, downloadBlob } from '../lib/utils'
import { holdsNoKey } from '../lib/caSelection'
import { treeUsesHsm } from '../lib/caScope'
import { canExportPrivateKey } from '../lib/exportPermissions'
import { keyKept } from '../pages/certificates/certificateSources'
import { localOnlyRevocationWarning, previousRevokedText, warnOfRevocation } from '../lib/revocationOutcome'
import { downloadExport } from '../lib/exportDownload'
import { confirmMscaRenewal } from '../lib/renewalPrompt'
import { renameCertificate } from '../lib/certificateRename'
import { showNotices, showWarnings } from '../lib/notices'
import { reportCaRevocation } from '../lib/caRevocation'
import { reportFailure } from '../lib/cabfReport'
import { askDeletion } from '../lib/confirmDeletion'
import { duplicateCA, duplicateCertificate, isCaCertificate } from '../lib/duplicateCertificate'

// The rights of a certificate that may hold on some CAs only (#464): judged on its own CA
const CERT_SCOPED = ['write:certificates', 'delete:certificates', 'read:private_keys', 'write:key_recovery']

// A caller passing `undefined` for a right must not shadow the ambient one
const definedOnly = (obj) => Object.fromEntries(Object.entries(obj || {}).filter(([, v]) => v !== undefined))

/**
 * @param {object} p
 * @param {string} p.type  certificate | ca | truststore | user_certificate
 * @param {object} p.entity  the loaded entity
 * @param {*} [p.entityId]  id the routes take when it differs from entity.id
 * @param {(updated: object) => void} [p.onChanged]  entity replaced in place
 * @param {(type: string, id: number) => void} [p.onOpenEntity]  opens another object, as a renewed certificate
 * @param {() => void} [p.onClose]  the surface showing the entity should go away
 * @param {'close'|'refresh'} [p.afterMutation]  what a surface does once an action went through:
 *   'close' (default) or 'refresh' (stay open, reload the entity via onChanged). Deleting always closes.
 * @param {() => void} [p.onMutate]  called just before a mutating request
 * @param {object} [p.permissions]  { canWrite, canDelete, hasPermission } override
 * @param {Function} [p.t]  translator override
 * @param {{ Export?, Revoke?, Issue? }} [p.dialogs]  other export, revocation and issue dialogs, same props as the mockup's defaults
 * @param {boolean} [p.exposed]  opens on the revocation of an exposed key
 * @param {object[]} [p.cas]  the CAs the creation form of a CA's duplicate offers as parents
 */
export function useEntityActions({ type, entity, entityId, onChanged, onClose, onOpenEntity, onMutate, afterMutation = 'close', permissions, t: tOverride, dialogs, cas, exposed = false }) {
  const ExportDialog = dialogs?.Export || AtelierExport
  const RevokeDialog = dialogs?.Revoke || AtelierRevoke
  const IssueDialog = dialogs?.Issue || IssueCertificateDialog
  const { t: hookT } = useTranslation()
  const t = tOverride || hookT
  const { showSuccess, showError, showConfirm, showPrompt, showWarning } = useNotification()
  const { muteToasts } = useWebSocket()
  const ambient = usePermission()
  const certificate = type === 'certificate'
  const onItsCa = certificate && !permissions && typeof ambient.canOnCa === 'function'
  const scopedSomewhere = onItsCa && CERT_SCOPED.some((p) => !ambient.hasPermission(p) && ambient.canAny(p))
  const caId = useCertificateCaId(certificate ? entity : null, scopedSomewhere)
  const ofCa = onItsCa ? {
    hasPermission: (p) => ambient.canOnCa(p, caId),
    canWrite: (r) => ambient.canOnCa(`write:${r}`, caId),
    canDelete: (r) => ambient.canOnCa(`delete:${r}`, caId),
  } : {}
  const { canWrite, canDelete, hasPermission, canAny } = { ...ambient, ...ofCa, ...definedOnly(permissions) }

  const [exportOpen, setExportOpen] = useState(false)
  const [lintOpen, setLintOpen] = useState(false)
  const [keyRecoveryOpen, setKeyRecoveryOpen] = useState(false)
  const [revokeOpen, setRevokeOpen] = useState(exposed)
  // The renewal left for a revocation: its reason is the exposed key
  const [keyExposed, setKeyExposed] = useState(exposed)
  const [revoking, setRevoking] = useState(false)
  const [offlineOpen, setOfflineOpen] = useState(false)
  const [restoreOpen, setRestoreOpen] = useState(false)
  const [importKeyOpen, setImportKeyOpen] = useState(false)
  const [attachHsmKeyOpen, setAttachHsmKeyOpen] = useState(false)
  const [uploadCertOpen, setUploadCertOpen] = useState(false)
  const [uploadKeyOpen, setUploadKeyOpen] = useState(false)
  const [renewOpen, setRenewOpen] = useState(false)
  const renewed = useRef(false)
  // #474: the issue form prefilled from this certificate, and the template editor seeded from it
  const [duplicateData, setDuplicateData] = useState(null)
  const [templateSource, setTemplateSource] = useState(null)
  // The creation form prefilled from this CA
  const [caDuplicate, setCaDuplicate] = useState(null)
  // The operator asked to delete a still-valid certificate and accepted to
  // revoke it first; the deletion resumes once the revocation is through.
  const [deleteAfterRevoke, setDeleteAfterRevoke] = useState(false)
  // A CA that issued sub-CAs or certificates: what would go with it (#490)
  const [caTree, setCaTree] = useState(null)

  const id = entityId ?? entity?.id
  const resource = ENTITY_RESOURCE[type] || 'certificates'
  const data = entity
  const isCert = type === 'certificate'
  const isUserCert = type === 'user_certificate'
  // The key of a code signing profile never leaves UCM
  const signing = useCertificateProfiles(isCert ? data : null, ambient.hasPermission('read:code_signing'))
  const signedFiles = useSignedFiles(isCert && revokeOpen ? data : null, ambient.hasPermission('read:code_signing'))
  const isCA = type === 'ca'
  const onHold = isOnHold(data)
  const title = data ? entityTitle(type, data, t) : ''

  const refresh = (changedType = type) =>
    window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: changedType } }))
  const close = () => onClose?.()
  // After an action: close the surface, or keep it and reload the entity in place
  const settle = async () => {
    if (afterMutation !== 'refresh') return close()
    return reload()
  }
  const reload = async () => {
    try {
      const res = await entityService(type)?.getById?.(id)
      const fresh = res?.data ?? res
      if (fresh?.id) onChanged?.({ ...data, ...fresh })
    } catch { /* the list reload on ucm:data-changed still runs */ }
  }

  const handleExport = async (format = 'pem', options = {}) => {
    try {
      const name = data?.cn || data?.common_name || data?.name || type
      await downloadExport(entityService(type).export(id, format, options), { format, name })
      showSuccess(t('common.exported'))
    } catch (err) {
      // The server's refusal says why (a bundle member without a key); a network failure does not
      showError(err?.status ? err.message : t('common.exportFailed'))
    }
  }

  const revokedText = (res, text) => [text, previousRevokedText(res?.data, t)].filter(Boolean).join('. ')

  const handleRevokeConfirm = async (reason, options) => {
    // The deletion asked with this revocation goes with it alone: refused or held, it is forgotten
    const thenDelete = deleteAfterRevoke
    setDeleteAfterRevoke(false)
    setKeyExposed(false)
    setRevokeOpen(false)
    setRevoking(true)
    try {
      onMutate?.()
      // The event of this revocation says less than its answer
      muteToasts(undefined, { reloads: true })
      let queued = null
      let deleted = false
      if (isCA) {
        // Intermediate CA revoked from its parent (#343)
        const res = await casService.revoke(id, { reason, ...options })
        if (res?.data?.approval_required) queued = t('cas.revocationApprovalRequired', { policy: res.data.policy_name })
        else reportCaRevocation(res, t('cas.revokeSuccess', 'CA revoked'), { t, showSuccess, showWarning })
        const revoked = res?.data || res
        if (!queued && revoked?.id) onChanged?.({ ...data, ...revoked })
      } else if (isUserCert) {
        // id is the enrolment id, which only this route resolves; the
        // certificates route would look it up in a different table.
        const res = await userCertificatesService.revoke(id, reason)
        if (res?.data?.approval_required) queued = t('certificates.revocationApprovalRequired', { policy: res.data.policy_name })
        else {
          const localOnly = localOnlyRevocationWarning(res, t)
          if (!localOnly) showSuccess(revokedText(res, t('messages.success.other.revoked')))
          warnOfRevocation([localOnly, localOnly && previousRevokedText(res?.data, t)], res?.data, t, showWarning, res?.message)
        }
      } else {
        const res = await certificatesService.revoke(id, reason, options)
        const relatedRevoked = res?.data?.related_revoked
        if (res?.data?.approval_required) queued = t('certificates.revocationApprovalRequired', { policy: res.data.policy_name })
        else {
          const localOnly = localOnlyRevocationWarning(res, t)
          if (!localOnly) showSuccess(revokedText(res, relatedRevoked != null
            ? t('revocation.revokedWithRelated', { id: relatedRevoked })
            : t('messages.success.other.revoked')))
          const other = res?.data?.related_not_revoked
          warnOfRevocation([localOnly, localOnly && previousRevokedText(res?.data, t),
            other != null ? t('revocation.relatedRevokeFailed', { id: other })
              : options?.revokeRelated && relatedRevoked == null && t('revocation.relatedNotRevoked')],
          res?.data, t, showWarning, res?.message)
        }
      }
      if (queued) {
        // Held by a revocation policy: nothing was revoked, so nothing is deleted
        showWarning(queued)
      } else if (thenDelete) {
        try {
          await entityService(type).delete(id)
          showSuccess(t('common.deleted'))
          deleted = true
        } catch (err) {
          showError(err.message || t('common.deleteFailed'))
        }
      }
      refresh()
      if (deleted) close()
      else await settle()
    } catch (err) {
      // A refusal of the CA/Browser Forum mode lists its violations in the interface's language
      reportFailure(err, isCA ? t('cas.revokeFailed', 'Failed to revoke CA') : t('messages.errors.revokeFailed.certificate'),
        { showError, showConfirm }, t)
    } finally {
      setRevoking(false)
    }
  }

  const handleUnhold = async () => {
    // Named only when the server says the unhold lifts it (live, mutual partner on hold)
    const relatedId = data?.related_on_hold_id ?? null
    const confirmed = await showConfirm(
      relatedId != null
        ? t('certificates.unholdWarningRelated', { id: relatedId })
        : t('certificates.unholdWarning', 'This will remove the certificate hold and restore it to valid status. The certificate will be removed from the CRL.'),
      {
        title: t('certificates.unholdCertificate', 'Remove Certificate Hold'),
        confirmText: t('certificates.unholdCertificate', 'Remove Hold'),
        variant: 'warning'
      }
    )
    if (!confirmed) return
    try {
      onMutate?.()
      const res = await certificatesService.unhold(id)
      const relatedUnheld = res?.data?.related_unheld
      showSuccess(relatedUnheld != null
        ? t('certificates.unheldWithRelated', { id: relatedUnheld })
        : t('certificates.unheld', 'Certificate hold removed'))
      refresh()
      await settle()
    } catch (err) {
      showError(err.message || t('certificates.unholdFailed', 'Failed to remove hold'))
    }
  }

  // Issue #450: a revocation no CRL or OCSP answer of UCM carried is lifted by an administrator
  const handleLiftLocalRevocation = async () => {
    const unknown = data?.local_revocation_lift === 'unknown'
    const warning = t(unknown ? 'certificates.liftLocalRevocationUnknownRisk' : 'certificates.liftLocalRevocationWarning')
    // A key revoked as compromised stays refused by UCM after the lift
    const compromised = data?.revoke_reason === 'keyCompromise'
    const confirmed = await showConfirm(
      compromised ? `${warning} ${t('certificates.liftLocalRevocationKeyStaysRefused')}` : warning,
      {
        title: t('certificates.liftLocalRevocationTitle'),
        confirmText: t('certificates.liftLocalRevocation'),
        variant: unknown ? 'danger' : 'warning'
      }
    )
    if (!confirmed) return
    try {
      onMutate?.()
      await certificatesService.liftLocalRevocation(id, { acknowledgeUnknown: unknown })
      showSuccess(t('certificates.localRevocationLifted'))
      refresh()
      await settle()
    } catch (err) {
      showError(err.message || t('certificates.liftLocalRevocationFailed'))
    }
  }

  const handleRenew = async () => {
    // A certificate UCM signed renews through the issue form; a Microsoft CA sets its own duration
    if (data?.source !== 'msca') {
      setRenewOpen(true)
      return
    }
    if (!await confirmMscaRenewal(data, { showConfirm, t })) return
    try {
      onMutate?.()
      const res = await certificatesService.renew(id, {})
      if (res?.data?.approval_required) {
        showWarning(t('certificates.approvalRequired', { policy: res.data.policy_name }))
      } else if (res?.meta?.msca_status === 'pending') {
        showSuccess(t('certificates.renewPendingMsca'))
      } else {
        const relatedRenewed = res?.data?.related_renewed
        showSuccess(relatedRenewed?.length
          ? t('certificates.hybrid.renewedWithRelated', { id: relatedRenewed.join(', #') })
          : t('certificates.renewed'))
        showNotices(res, showWarning)
      }
      refresh()
      await settle()
    } catch (err) {
      showError(err?.message || t('common.operationFailed'))
    }
  }

  // The detail with its extensions: a list row has none
  const fullCertificate = async () => {
    if (data?.extensions) return data
    const res = await certificatesService.getById(id)
    return res?.data ?? res
  }
  const fromCertificate = (open) => async () => {
    try {
      const cert = await fullCertificate()
      // A list row does not say it is a CA certificate: the detail does, and the refusal is said
      if (cert && isCaCertificate(cert)) showWarning(t('certificates.duplicate.notForCa'))
      else if (cert) open(cert)
    } catch (err) {
      showError(err?.message || t('common.operationFailed'))
    }
  }
  const handleDuplicate = fromCertificate((cert) => setDuplicateData(duplicateCertificate(cert).initialData))
  const handleTemplateFromCert = fromCertificate(setTemplateSource)

  // A CA's duplicate copies settings only: offered whatever its state (revoked, expired, keyless)
  const handleDuplicateCa = async () => {
    try {
      let ca = data
      if (!ca?.extensions) {
        const res = await casService.getById(id)
        ca = { ...data, ...(res?.data ?? res) }
      }
      setCaDuplicate(duplicateCA(ca).initialData)
    } catch (err) {
      showError(err?.message || t('common.operationFailed'))
    }
  }

  const handleRename = async () => {
    const updated = await renameCertificate(data, { showPrompt, showSuccess, showError, t })
    if (!updated) return
    onChanged?.({ ...data, ...updated })
    refresh()
  }

  const handleDelete = async () => {
    // The guard sits here as well as on the button: a surface that offers the
    // action anyway still cannot reach a route that would refuse it.
    if (!canDelete(resource)) return
    // A certificate still trusted by relying parties has to be revoked first,
    // or it leaves UCM while staying valid everywhere else. Say so here rather
    // than let the route refuse afterwards, and offer to do both.
    const status = data?.revoked ? 'revoked' : data?.status
    // A CA held without its key, or none, or a noRevAvail certificate: no CRL would list it (#450, #477)
    const unpublished = isCert && data?.revocation_published === false
    if ((isCert || isUserCert) && data && status !== 'revoked' && status !== 'expired' && !unpublished) {
      const revokeFirst = await showConfirm(t('certificates.deleteNeedsRevoke'), {
        title: t('certificates.stillValidTitle', { name: title }),
        confirmText: t('certificates.revokeThenDelete'),
        variant: 'danger'
      })
      if (!revokeFirst) return
      setDeleteAfterRevoke(true)
      setRevokeOpen(true)
      return
    }
    let kept = 0
    // A CA that issued goes only with what it issued, offered to whoever may delete both (#490)
    if (isCA) {
      const tree = await caTreeBelow()
      if (tree && (tree.sub_cas > 0 || tree.certificates > 0)) {
        setCaTree(tree)
        return
      }
      kept = tree?.kept_revocations ?? await keptRevocations()
    }
    const stillValid = unpublished && status !== 'revoked' && status !== 'expired'
    const confirmed = stillValid
      ? await showConfirm(t('certificates.deleteUnrevocable'), {
        title: t('confirmDelete.title', { name: title }), confirmText: t('common.delete'), variant: 'danger',
      })
      : await askDeletion(showConfirm, t, isUserCert ? 'clientCertificate' : isCA && data.uses_hsm ? 'caHsm' : type, title,
        kept > 0 ? t('confirmDelete.keptRevocations', { count: kept }) : '')
    if (!confirmed) return
    try {
      onMutate?.()
      await entityService(type).delete(id)
      showSuccess(t('common.deleted'))
      refresh()
      close()
    } catch (err) {
      showError(err.message || t('common.deleteFailed'))
    }
  }

  // The count is a word of the dialog: without it the deletion is still asked
  const keptRevocations = async () => {
    try {
      return await casService.keptRevocations?.([id]) || 0
    } catch {
      return 0
    }
  }

  // The tree below the CA, or null when the caller may not delete it with what it issued
  const caTreeBelow = async () => {
    // delete:certificates may hold on some CAs only: the server weighs it against every CA of the tree
    if (!hasPermission('delete:cas') || !(hasPermission('delete:certificates') || canAny?.('delete:certificates'))) return null
    try {
      const res = await casService.deleteTreePreview?.(id)
      return res ? (res.data ?? res) : null
    } catch {
      return null
    }
  }

  const handleTreeDeleted = (counts) => {
    setCaTree(null)
    showSuccess(counts
      ? treeCounts(t, 'cas.deleteTree.deleted', counts.sub_cas, counts.certificates)
      : t('common.deleted'))
    refresh()
    close()
  }

  const handleKeyImported = (updated) => {
    if (updated?.id) onChanged?.(updated)
    refresh('ca')
  }

  const handleManagePins = () => {
    window.dispatchEvent(new CustomEvent('ucm:open-pins-modal', { detail: { caId: id } }))
  }

  // External-CSR CA lifecycle (#298)
  const handleDownloadCsr = async () => {
    try {
      const blob = await casService.downloadCsr(id)
      const name = data?.common_name || data?.descr || 'ca'
      downloadBlob(blob, `${name}.csr`)
    } catch (err) {
      showError(err?.message || t('cas.csrDownloadFailed', 'Failed to download CSR'))
    }
  }

  const handleRenewCsr = async () => {
    try {
      await casService.renewCsr(id)
      showSuccess(t('cas.csrDownloadStarted', 'CSR generated: download started'))
      refresh('ca')
      await handleDownloadCsr()
      await settle()
    } catch (err) {
      showError(err?.message || t('cas.csrDownloadFailed', 'Failed to download CSR'))
    }
  }

  const hasPrivateKey = !!data?.has_private_key
  const external = isCA && data?.imported_from === 'external_csr'
  const lintable = isCert || isUserCert
  const row = (spec) => ({ disabled: false, danger: false, inBar: true, write: true, ...spec })

  const actions = data ? [
    // Hidden for a pending external-CSR CA: there is nothing to export yet
    row({ id: 'export', label: t('export.title', 'Export'), icon: 'download', write: false,
      onClick: () => setExportOpen(true), visible: !(isCA && data.pending) }),
    row({ id: 'downloadCsr', label: t('cas.downloadCsr', 'Download CSR'), icon: 'download', write: false,
      onClick: handleDownloadCsr, visible: isCA && !!data.has_csr }),
    row({ id: 'uploadCertificate', label: t('cas.uploadCertificate', 'Upload certificate'), icon: 'upload',
      onClick: () => setUploadCertOpen(true),
      visible: isCA && canWrite('cas') && external && (data.pending || data.has_csr) && !data.offline }),
    row({ id: 'renewCsr', label: t('cas.renewViaCsr', 'Renew via CSR'), icon: 'renew',
      onClick: handleRenewCsr,
      visible: isCA && canWrite('cas') && external && !data.pending && !data.offline && !data.revoked }),
    row({ id: 'lint', label: t('lint.action', 'Lint'), icon: 'checklist', write: false,
      onClick: () => setLintOpen(true), visible: lintable }),
    row({ id: 'keyRecovery', label: t('keyRecovery.requestShort', 'Recover key'), icon: 'archive',
      onClick: () => setKeyRecoveryOpen(true),
      visible: lintable && hasPrivateKey && !keyKept(data) && !signing.length && hasPermission('write:key_recovery') }),
    row({ id: 'pins', label: t('templates.managePins', 'Manage Pins'), icon: 'pin',
      onClick: handleManagePins,
      visible: isCA && canWrite('cas') && canWrite('templates') && !data.pending }),
    // A certificate held without its key takes one (the route checks it matches)
    row({ id: 'uploadKey', label: t('certificates.uploadKey'), icon: 'upload',
      onClick: () => setUploadKeyOpen(true), visible: isCert && canWrite('certificates') && !hasPrivateKey }),
    row({ id: 'rename', label: t('certificates.rename', 'Rename'), icon: 'edit',
      onClick: handleRename, visible: isCert && canWrite('certificates') }),
    // A certificate: a new issuance from any CA the operator may issue from, so not judged on its own CA.
    // A CA: a new CA, offered with the right of the Create CA button
    row({ id: 'duplicate', label: t('certificates.duplicate.action'), icon: 'duplicate',
      onClick: isCA ? handleDuplicateCa : handleDuplicate,
      visible: (isCert && !!canAny?.('write:certificates') && !isCaCertificate(data)) || (isCA && canWrite('cas')) }),
    row({ id: 'template-from-cert', label: t('templates.fromCertificate.action'), icon: 'template',
      onClick: handleTemplateFromCert, visible: isCert && canWrite('templates') && !isCaCertificate(data) }),
    row({ id: 'renew', label: t('common.renew', 'Renew'), icon: 'renew',
      onClick: handleRenew,
      // Under a revoked or broken own chain the server refuses it; a revoked CA only on a served
      // cross path does not stop it. Duplicate issues from another CA
      visible: isCert && canWrite('certificates') && !data.revoked && data.version_of_id == null
        && !(['revoked', 'broken'].includes(data.chain_status?.status) && data.chain_status?.own_chain)
        && (data.has_private_key || data.source === 'msca') }),
    row({ id: 'revoke', label: isCA ? t('cas.revoke', 'Revoke CA') : t('common.revoke', 'Revoke'), icon: 'block', danger: true,
      onClick: () => setRevokeOpen(true),
      // A certificate on hold can still be revoked for good (RFC 5280 §5.2.4);
      // a CA is revoked by its parent, so it needs one held in UCM (#343); on hold in its issuer's CRL too (#494)
      visible: ((isCert || isUserCert) && canWrite(resource) && (!data.revoked || onHold))
        || (isCA && canWrite('cas') && (!data.revoked || !!data.on_hold) && (!data.revoked_in_chain || !!data.on_hold_in_chain) && !data.pending
          && !data.is_root && data.type !== 'root' && !!data.parent_id) }),
    row({ id: 'unhold', label: t('certificates.removeHold', 'Remove Hold'), icon: 'play',
      onClick: handleUnhold, visible: isCert && canWrite('certificates') && onHold }),
    // Shown when the server says the revocation was never published and may be lifted (#450)
    row({ id: 'liftLocalRevocation', label: t('certificates.liftLocalRevocation'), icon: 'undo',
      onClick: handleLiftLocalRevocation, visible: isCert && hasPermission('admin:system') && !!data.local_revocation_lift }),
    // Offline needs the key in UCM's own store, and a revoked CA stays visibly revoked (#348)
    row({ id: 'offline', label: t('cas.takeOffline', 'Take Offline'), icon: 'lock',
      onClick: () => setOfflineOpen(true),
      visible: isCA && canWrite('cas') && !data.offline && !data.pending && !data.revoked
        && data.has_private_key && !data.uses_hsm }),
    row({ id: 'restore', label: t('cas.restore', 'Restore'), icon: 'unlock',
      onClick: () => setRestoreOpen(true), visible: isCA && canWrite('cas') && !!data.offline }),
    // Rendered by the CA panel's "no key" banner, not by the action bar
    row({ id: 'importKey', label: t('cas.importPrivateKey', 'Import private key'), icon: 'key', inBar: false,
      onClick: () => setImportKeyOpen(true), visible: isCA && canWrite('cas') && holdsNoKey(data) }),
    // The key an HSM still holds (#458): the server asks read:hsm too, as for a new CA on an HSM key
    row({ id: 'attachHsmKey', label: t('cas.useHsmKey', 'Use a key from the HSM'), icon: 'chip', inBar: false,
      onClick: () => setAttachHsmKeyOpen(true), visible: isCA && canWrite('cas') && hasPermission('read:hsm') && holdsNoKey(data) }),
    row({ id: 'delete', label: t('common.delete'), icon: 'trash', danger: true,
      onClick: handleDelete, visible: canDelete(resource) }),
  ] : []

  const handler = (actionId) => {
    const a = actions.find(x => x.id === actionId)
    return a && a.visible && !a.disabled ? a.onClick : null
  }

  const modals = data ? (
    <>
      <ExportDialog
        open={exportOpen}
        onClose={() => setExportOpen(false)}
        entityType={isCA ? 'ca' : 'certificate'}
        entityName={title}
        hasPrivateKey={isCA ? hasPrivateKey && !data.uses_hsm : hasPrivateKey}
        isHsmBacked={isCA ? !!data.uses_hsm : undefined}
        keyAlgorithm={data.key_algorithm || data.key_type}
        // Each type has its own server-side key gate (lib/exportPermissions);
        // write access to the resource was never one of them for a certificate.
        canExportKey={canExportPrivateKey(type, { hasPermission, canWrite, usesHsm: !!data.uses_hsm })}
        onExport={handleExport}
        chainVariantsFor={isCA || isCert ? { type: isCA ? 'ca' : 'certificate', id } : undefined}
        relatedCertificateId={isCert ? (data.related_certificate_id ?? null) : null}
        keyKept={isCert && keyKept(data)}
        reservedTo={signing[0]?.name}
      />
      {lintable && (
        <CertificateLintModal certId={id} certName={title} open={lintOpen} onClose={() => setLintOpen(false)} />
      )}
      {(isCert || isUserCert || isCA) && (
        <RevokeDialog
          allowHold={!isCA && !onHold && !deleteAfterRevoke}
          caCertificate={isCA}
          keyCertificatesOf={isCA ? data : undefined}
          signedFiles={signedFiles}
          open={revokeOpen}
          suggested={keyExposed ? 'keyCompromise' : undefined}
          onClose={() => { setRevokeOpen(false); setDeleteAfterRevoke(false); setKeyExposed(false) }}
          onConfirm={handleRevokeConfirm}
          certificate={data}
          loading={revoking}
          title={isCA ? t('cas.revoke', 'Revoke CA') : undefined}
          warning={isCA ? t('cas.revokeWarning') : undefined}
        />
      )}
      {isCert && renewOpen && (
        <IssueDialog open={renewOpen} mode="renew" certificate={data} onMutate={onMutate}
          onRevoke={() => { setRenewOpen(false); setKeyExposed(true); setRevokeOpen(true) }}
          // Renewed in place: the surface stays on the certificate and reloads it once the result screen closes
          onOpenChange={(next) => { setRenewOpen(next); if (!next && renewed.current) { renewed.current = false; reload() } }}
          onIssued={() => { renewed.current = true; refresh() }}
          onOpen={(issued) => { if (issued?.id) onOpenEntity?.('certificate', issued.id) }} />
      )}
      {isCert && duplicateData && (
        // An issuance, not this certificate's renewal: the form gets the prefill only, never `certificate`
        <IssueDialog open mode="issue" initialData={duplicateData} onMutate={onMutate}
          onOpenChange={(next) => { if (!next) setDuplicateData(null) }}
          onIssued={() => refresh()}
          onOpen={(issued) => { if (issued?.id) onOpenEntity?.('certificate', issued.id) }} />
      )}
      {isCert && templateSource && (
        <TemplateFromCertificateModal certificate={templateSource} onClose={() => setTemplateSource(null)}
          onCreated={() => refresh('template')} />
      )}
      {isCert && (
        <UploadKeyModal open={uploadKeyOpen} onOpenChange={setUploadKeyOpen} selectedCert={data} t={t}
          onUploadComplete={(updated) => { if (updated?.id) onChanged?.({ ...data, ...updated }); refresh() }} />
      )}
      {lintable && (
        <KeyRecoveryRequestModal certId={id} certName={title} open={keyRecoveryOpen} onClose={() => setKeyRecoveryOpen(false)} />
      )}
      {isCA && (
        <>
          <ImportCaKeyModal open={importKeyOpen} onClose={() => setImportKeyOpen(false)} ca={data} onSuccess={handleKeyImported} t={t} />
          <AttachHsmKeyModal open={attachHsmKeyOpen} onClose={() => setAttachHsmKeyOpen(false)} ca={data} onSuccess={handleKeyImported} t={t} />
          <TakeOfflineModal open={offlineOpen} onClose={() => setOfflineOpen(false)} ca={data} onSuccess={settle} />
          <RestoreModal open={restoreOpen} onClose={() => setRestoreOpen(false)} ca={data} onSuccess={settle} />
          <UploadCACertModal open={uploadCertOpen} onClose={() => setUploadCertOpen(false)} ca={data} onSuccess={settle} />
          {caTree && (
            <DeleteCATreeDialog ca={data} tree={caTree} hsm={treeUsesHsm(data, cas)} onClose={() => setCaTree(null)} onDeleted={handleTreeDeleted} onMutate={onMutate} />
          )}
          {caDuplicate && (
            <CreateCAModal open cas={cas || []} initialData={caDuplicate} onClose={() => setCaDuplicate(null)}
              onSuccess={(created) => { refresh('ca'); if (created?.id) onOpenEntity?.('ca', created.id) }} />
          )}
        </>
      )}
    </>
  ) : null

  return { actions, modals, refresh, handler }
}
