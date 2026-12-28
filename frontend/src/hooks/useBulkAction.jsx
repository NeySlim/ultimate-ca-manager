/**
 * A bulk action on ticked items, the same wherever a list offers one (Operations, Certificates, CAs):
 * its confirmation (a revocation asks the RFC 5280 reason and, for a hybrid pair, the other member),
 * the request in batches, the server's warnings, and a report naming each refused item with the reason
 * the server gave.
 *
 * ask(action, items) opens the confirmation of revoke, renew or delete; execute(action, items, send)
 * runs `send(ids, { relatedOf, find })` with the same report (a page's own dialog, as Operations' signing).
 * `nameOf(item)` names an item; `lookup(id)` gives an item the page holds besides the selection;
 * `open(id)` opens one in the dock, from the report; `canRevoke`: a deletion offers to revoke the valid ones first.
 */
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNotification } from '../contexts'
import { useWebSocket } from './useWebSocket'
import { casService, certificatesService, csrsService, templatesService, usersService } from '../services'
import { bulkLocalOnlyRevocationWarning, bulkUnpublishedWarnings, warnOfRevocation } from '../lib/revocationOutcome'
import { leavesFirst, refusedItems } from '../lib/bulkOutcome'
import { RevokeDialog } from '../pages/certificates/dialogs/RevokeDialog'
import { BulkConfirmDialog, BulkReportDialog } from '../components/bulk/BulkDialogs'
import { OldCertificateChoice } from '../pages/certificates/previous/OldCertificateChoice'
import { MAX_OLD_DAYS, oldChoiceBody, oldChoiceOf, oldDaysValid } from '../lib/previousVersions'

// The data-changed type a bulk on these items announces: the list and the dock read them again
const CHANGED = { certificates: 'certificate', cas: 'ca' }
// What a deletion of the type takes with it (confirmDelete.effect.*)
const EFFECT = { certificates: 'certificate', csrs: 'certificate', cas: 'ca', templates: 'template', users: 'user' }
// One whose revocation no CRL would list goes as it is (#450)
const stillValid = (item) => !item.revoked && !['revoked', 'expired'].includes(item.status) && item.revocation_published !== false

export function useBulkAction({ type, nameOf, lookup, open, canRevoke = false, onDone }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning, showInfo } = useNotification()
  const { muteToasts } = useWebSocket()
  const [asked, setAsked] = useState(null)
  const [busy, setBusy] = useState(false)
  const [report, setReport] = useState(null)
  const [partnersLoading, setPartnersLoading] = useState(false)
  // What becomes of the certificates a renewal replaces: the instance's choice, read from a certificate's
  // detail; null until known. Left as it is, it goes to the server unsaid: a certificate whose revocation needs
  // an approval is then kept, not refused
  const [old, setOld] = useState(null)
  // Other members of pairs read on demand, by id
  const read = useRef(new Map())

  const finder = (items) => {
    const byId = new Map(items.map((item) => [item.id, item]))
    return (id) => byId.get(id) ?? lookup?.(id) ?? read.current.get(id)
  }
  // The other member the server revokes or renews with id: it names id back and is not
  // revoked or archived. null when there is none, undefined when it could not be read.
  const pairsOf = (items) => {
    const find = finder(items)
    const relatedOf = (id) => find(id)?.related_certificate_id
    const livePartner = (id) => {
      const other = relatedOf(id)
      if (other == null) return null
      const item = find(other)
      if (!item) return undefined
      return item.related_certificate_id === id && !item.revoked && !item.archived ? other : null
    }
    return { relatedOf, livePartner }
  }
  const pairAction = (action) => type === 'certificates' && (action === 'revoke' || action === 'renew')
  const askedPairs = asked && pairAction(asked.action) ? pairsOf(asked.items) : null
  const selectionHasPairs = !!askedPairs && asked.items.some((item) => askedPairs.livePartner(item.id) !== null)

  // Other members off the page are read before the dialog asks or reports about them
  useEffect(() => {
    if (!asked || !pairAction(asked.action)) return undefined
    const find = finder(asked.items)
    const missing = [...new Set(asked.items.map((item) => item.related_certificate_id))].filter((other) => other != null && !find(other))
    if (!missing.length) return undefined
    let live = true
    setPartnersLoading(true)
    Promise.allSettled(missing.map((other) => certificatesService.getById(other))).then((results) => {
      results.forEach((r) => {
        const item = r.status === 'fulfilled' ? (r.value?.data ?? r.value) : null
        if (item?.id != null) read.current.set(item.id, item)
      })
      if (live) setPartnersLoading(false)
    })
    return () => { live = false; setPartnersLoading(false) }
  }, [asked]) // eslint-disable-line react-hooks/exhaustive-deps

  const renewing = asked?.action === 'renew' ? asked.items[0]?.id : undefined
  useEffect(() => {
    setOld(null)
    if (renewing == null) return undefined
    let live = true
    Promise.resolve().then(() => certificatesService.getById(renewing)).then((res) => {
      const choice = res?.data?.old_certificate_default
      if (live && choice) setOld({ ...oldChoiceOf(choice), heldBy: choice.held_by })
    }).catch(() => {})
    return () => { live = false }
  }, [renewing])
  const oldInvalid = old?.policy === 'after_days' && !oldDaysValid(old.days)

  const tell = (action, items, result, { partnerBefore, reason, revokeRelated }) => {
    const data = result?.data
    const find = finder(items)
    const ids = new Set(items.map((item) => item.id))
    const successCount = data?.success?.length || 0
    const refused = refusedItems(data, (id) => { const item = find(id); return item ? nameOf(item) : undefined })
    if (successCount > 0 || !refused.length) showSuccess(t('operations.bulkSuccess', { action: t(`common.${action}`), count: successCount }))
    // Other members of pairs revoked or renewed outside the selection, which the answer omits
    const notRevoked = data?.related_not_revoked || []
    const pairedOutside = new Set((data?.success || [])
      .map((id) => partnerBefore.get(id))
      .filter((other) => other != null && !ids.has(other) && !notRevoked.includes(other)))
    // Deleting users revokes their certificates too: the same CA-not-told warning
    const revokes = action === 'revoke' || (action === 'delete' && type === 'users')
    const localOnly = revokes ? bulkLocalOnlyRevocationWarning(data, t, action === 'revoke' ? reason : undefined) : null
    const warnings = [localOnly, ...bulkUnpublishedWarnings(data, t)]
    // Users deleted whose mTLS certificates could not be revoked: those stay valid
    if (action === 'delete' && data?.unrevoked?.length > 0 && result?.message) warnings.push(result.message)
    if (notRevoked.length > 0) {
      warnings.push(t('revocation.bulkRelatedRevokeFailed', { count: notRevoked.length, ids: notRevoked.map((id) => `#${id}`).join(', ') }))
    }
    if (pairedOutside.size > 0 && action === 'revoke' && revokeRelated !== false) {
      warnings.push(t('revocation.bulkRelatedRevoked', { count: pairedOutside.size }))
    }
    if (pairedOutside.size > 0 && action === 'renew') {
      showInfo(t('certificates.hybrid.bulkRelatedRenewed', { count: pairedOutside.size }))
    }
    // What the server decided on other terms than asked: each notice once, with the renewed certificates it is about
    const noticed = new Map()
    for (const entry of data?.notices || []) {
      for (const notice of entry?.notices || []) noticed.set(notice, [...(noticed.get(notice) || []), `#${entry.id}`])
    }
    noticed.forEach((of, notice) => warnings.push(`${of.join(', ')}: ${notice}`))
    const pendingCount = data?.pending_approval?.length || 0
    if (pendingCount > 0) warnings.push(t('operations.bulkPendingApproval', { count: pendingCount }))
    warnOfRevocation(warnings, data, t, showWarning)
    if (refused.length) setReport({ action: t(`common.${action}`), done: successCount, refused, open })
    // The other members the server acted on with the selection, whose docks read them again too
    return action === 'revoke' && revokeRelated === false ? [] : [...pairedOutside]
  }

  const execute = async (action, items, send, choice = {}) => {
    if (!items.length || busy) return
    const pairs = pairAction(action) ? pairsOf(items) : null
    // Read before the request: a refresh during it would show the partners already revoked
    const partnerBefore = new Map(pairs ? items.map((item) => [item.id, pairs.livePartner(item.id)]) : [])
    setBusy(true)
    try {
      // The server's own events would say each item again over the report, then once more after a long batch
      muteToasts(undefined, { reloads: true })
      const result = await send(items.map((item) => item.id), { relatedOf: pairs?.relatedOf, find: finder(items) })
      muteToasts(undefined, { reloads: true })
      const partners = tell(action, items, result, { partnerBefore, ...choice })
      if (CHANGED[type]) {
        window.dispatchEvent(new CustomEvent('ucm:data-changed', {
          detail: { type: CHANGED[type], action, ids: [...(result?.data?.success || []), ...partners] },
        }))
      }
      setAsked(null)
      onDone?.(result)
    } catch (error) {
      showError(error?.message || t('operations.bulkFailed'))
    } finally {
      setBusy(false)
    }
  }

  const SEND = {
    'certificates:renew': (ids, { relatedOf }) => certificatesService.bulkRenew(ids, { relatedOf, ...((old?.chosen || old?.heldBy) && { body: oldChoiceBody(old) }) }),
    'certificates:delete': (ids) => certificatesService.bulkDelete(ids),
    // A sub-CA before its parent, which the route would refuse while the sub-CA exists
    'cas:delete': (ids, { find }) => casService.bulkDelete(leavesFirst(ids, { get: find })),
    'csrs:delete': (ids) => csrsService.bulkDelete(ids),
    'templates:delete': (ids) => templatesService.bulkDelete(ids),
    'users:delete': (ids) => usersService.bulkDelete(ids),
  }
  const revoke = (reason, choice) => execute('revoke', asked.items, (ids, { relatedOf }) => certificatesService.bulkRevoke(ids, reason, {
    relatedOf, ...(choice && { revokeRelated: choice.revokeRelated }),
  }), { reason, revokeRelated: choice?.revokeRelated })
  const close = () => { if (!busy) setAsked(null) }
  const count = asked?.items.length || 0
  const title = asked && t(asked.action === 'delete' ? `bulk.ask.delete.${type}` : `bulk.ask.${asked.action}.certificates`, { count })
  const named = asked?.items.map((item) => ({ id: item.id, name: nameOf(item), certificate: item }))
  // The server refuses a valid certificate until it is revoked
  const valid = type === 'certificates' && asked?.action === 'delete' ? asked.items.filter(stillValid) : []
  // Deleting a CA never destroys a key its HSM holds
  const inHsm = type === 'cas' && asked?.action === 'delete' && asked.items.some((item) => item.uses_hsm)

  const dialogs = (
    <>
      {asked?.action === 'revoke' && (
        <RevokeDialog open title={title} items={named}
          pairs={selectionHasPairs} loading={busy || partnersLoading} onClose={close} onConfirm={revoke} />
      )}
      {(asked?.action === 'renew' || asked?.action === 'delete') && (
        <BulkConfirmDialog title={title} message={t(asked.action === 'delete' ? `confirmDelete.effect.${EFFECT[type]}` : 'bulk.renewEffect')}
          note={valid.length > 0 ? t('bulk.stillValid', { count: valid.length })
            : [inHsm && t('confirmDelete.hsmKeysStay'), asked.kept > 0 && t('confirmDelete.keptRevocations', { count: asked.kept })]
              .filter(Boolean).join(' ')}
          alternative={valid.length > 0 && canRevoke && { label: t('bulk.revokeFirst'), onClick: () => setAsked({ action: 'revoke', items: valid }) }}
          items={named} refused={oldInvalid || (valid.length > 0 && valid.length === asked.items.length)} confirmLabel={t(`common.${asked.action}`)} danger={asked.action === 'delete'} loading={busy || partnersLoading}
          onConfirm={() => execute(asked.action, asked.items, SEND[`${type}:${asked.action}`])} onClose={close}>
          {old && <OldCertificateChoice value={old} heldBy={old.heldBy} onChange={(choice) => setOld({ ...choice, chosen: true })} disabled={busy} t={t} id="bulk-old"
            error={oldInvalid ? t('previousVersions.choice.daysInvalid', { max: MAX_OLD_DAYS }) : ''} />}
        </BulkConfirmDialog>
      )}
      {report && <BulkReportDialog report={report} onClose={() => setReport(null)} />}
    </>
  )

  const ask = (action, items) => {
    if (!items.length) return
    setAsked({ action, items })
    if (type !== 'cas' || action !== 'delete') return
    // Told once known: the deletion keeps the final revocations of these CAs
    casService.keptRevocations?.(items.map((item) => item.id))
      .then((kept) => setAsked((now) => (now?.items === items ? { ...now, kept } : now))).catch(() => {})
  }

  return { ask, execute, busy, dialogs }
}

export default useBulkAction
