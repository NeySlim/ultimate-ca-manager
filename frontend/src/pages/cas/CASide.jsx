/**
 * CAs page: the side panel of the selected authority, the mockup's caSide() (head, notices, Identité,
 * Clé, Émission, Révocation) on the API's data, its actions in a bar under the name. The product's own
 * rows follow the mockup's rows of each section; its other details come after (folded sections).
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { Icon, Btn, IconBtn, AtelierDialog, Facts, FactsGroup } from '../../components/atelier'
import { usePermission } from '../../hooks'
import { useEntityActions } from '../../hooks/useEntityActions'
import { casService, certificatesService, crlService } from '../../services'
import { downloadExport } from '../../lib/exportDownload'
import { useNotification } from '../../contexts'
import { extractData, formatDate } from '../../lib/utils'
import { serverMs } from '../../lib/serverTime'
import { holdsNoKey, needsKeyImport } from '../../lib/caSelection'
import { keyAlgorithmLabel } from '../../lib/keyAlgorithms'
import { signatureHashName } from '../../lib/signatureName'
import { SignatureSchemeField } from '../../components/cas/SignatureSchemeField'
import { ComplianceProfileField } from '../../components/cas/ComplianceProfileField'
import { IssuanceVisibilityField } from '../../components/cas/IssuanceVisibilityField'
import { UniqueSubjectField } from '../../components/cas/UniqueSubjectField'
import { ShortLivedRevocationField } from '../../components/cas/ShortLivedRevocationField'
import { CALabelField } from '../../components/cas/CALabelField'
import { ParentConfirmationSection } from '../../components/cas/ParentConfirmationSection'
import { SerialConformitySection } from '../../components/cas/SerialConformitySection'
import { CrossCertificatesSection } from '../../components/cas/CrossCertificatesSection'
import { ChainUsageSection } from '../../components/cas/ChainUsageSection'
import { CabfModeSection } from '../../components/cas/CabfModeSection'
import { SideAction } from '../../components/cas/SideField'
import { UploadCRLModal } from './UploadCRLModal'
import { CASideDetails } from './CASideDetails'
import { tagsOf } from '../../lib/caTags'
import { CAStatePill, CAMarks } from './CAState'
import { nameOfCA, issueBlockReason } from './caTree'

const DAY = 86400000

// The icon of each action, in the bar and in « Autres actions » (the first three are the panel's, the rest useEntityActions ids)
const ACTION_ICONS = {
  issue: 'plus', certificates: 'cert', chain: 'download',
  export: 'download', downloadCsr: 'download', uploadCertificate: 'upload', renewCsr: 'refresh', pins: 'pin',
  duplicate: 'copy', revoke: 'block', offline: 'lock', restore: 'refresh', delete: 'close',
}
// Reading actions: the others write and wait in maintenance or offline (data-write)
const READS = new Set(['certificates', 'chain', 'export', 'downloadCsr'])
const DANGER = new Set(['revoke', 'delete'])

/** The detail of the authority (extensions, fingerprints), its CRL and its revoked certificates. */
function useSideData(ca, { readCrl, readCerts }) {
  const [detail, setDetail] = useState(null)
  const [crl, setCrl] = useState(undefined)
  const [revoked, setRevoked] = useState(undefined)
  const [tick, setTick] = useState(0)
  const id = ca?.id

  useEffect(() => {
    const handler = (e) => { if (e.detail?.type === 'ca' || e.detail?.type === 'crl') setTick((n) => n + 1) }
    window.addEventListener('ucm:data-changed', handler)
    return () => window.removeEventListener('ucm:data-changed', handler)
  }, [])

  useEffect(() => {
    if (!id) return undefined
    let live = true
    setDetail((d) => (d?.id === id ? d : null))
    casService.getById(id).then((res) => { if (live) setDetail(extractData(res) || null) }).catch(() => {})
    if (readCrl) {
      crlService.getForCA(id).then((res) => {
        const data = extractData(res)
        if (live) setCrl(data && data.crl_number != null ? data : null)
      }).catch(() => { if (live) setCrl(null) })
    }
    if (readCerts) {
      certificatesService.getAll({ ca_id: id, status: 'revoked', per_page: 1 })
        .then((res) => { if (live) setRevoked(res?.meta?.total ?? res?.pagination?.total ?? (res?.data || []).length) })
        .catch(() => { if (live) setRevoked(null) })
    }
    return () => { live = false }
  }, [id, readCrl, readCerts, tick])

  return { detail: detail?.id === id ? detail : null, setDetail, crl, revoked }
}

/** Keeps --side-top on the panel at the height of its sticky name and actions, for the focus to stop under them. */
function useStickyHeight(ref) {
  useEffect(() => {
    const top = ref.current
    if (!top || typeof ResizeObserver !== 'function') return undefined
    const measure = () => top.parentElement?.style.setProperty('--side-top', `${Math.ceil(top.getBoundingClientRect().height)}px`)
    const sizes = new ResizeObserver(measure)
    sizes.observe(top)
    return () => sizes.disconnect()
  }, [ref])
}

/**
 * onDetach: opens the authority in a detached window (a tool of the head); idPrefix: the window's own ids.
 * onCreated(id): shows a CA this panel created (a duplicate) before the list holds it; onPick otherwise.
 */
export function CASide({ ca: listed, cas, forest, crossLinks = [], ocsp, onPick, onIssue, onCleared, onCreated, asideRef, onDetach, idPrefix = '' }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { showSuccess, showError } = useNotification()
  const { canRead, canWrite, hasPermission, canOnCa } = usePermission()
  const readCrl = canRead('crl')
  // Its certificates are read, and issued, on this CA's own scope (#464)
  const onThis = (p) => (canOnCa ? canOnCa(p, listed?.id) : hasPermission(p))
  const readCerts = onThis('read:certificates')
  const issues = onThis('write:certificates')
  const { detail, setDetail, crl, revoked } = useSideData(listed, { readCrl, readCerts })
  const ca = useMemo(() => ({ ...listed, ...(detail || {}) }), [listed, detail])
  const [menuOpen, setMenuOpen] = useState(false)
  const [crlUpload, setCrlUpload] = useState(false)
  const topRef = useRef(null)
  useStickyHeight(topRef)

  // A duplicate's creation form lists the same CAs as parents; the CA it creates is then selected
  const { actions, modals, handler } = useEntityActions({
    type: 'ca', entity: ca, entityId: ca.id, afterMutation: 'refresh', cas,
    onChanged: (updated) => setDetail(updated), onClose: onCleared,
    onOpenEntity: (kind, id) => { if (kind === 'ca') (onCreated || onPick)?.(id) },
  })

  const byId = forest.byId
  const parent = ca.parent_id ? byId.get(ca.parent_id) || cas.find((c) => c.id === ca.parent_id) : null
  const kids = forest.allKids.get(ca.id) || []
  const level = forest.levelOf.get(ca.id) || 1
  const root = ca.type === 'root' || ca.is_root
  const name = nameOfCA(ca) || t('cas.unnamedCA')
  const crossFrom = crossLinks.filter((l) => l.to === ca.id).map((l) => byId.get(l.from)).filter(Boolean)
  const crossTo = crossLinks.filter((l) => l.from === ca.id).map((l) => byId.get(l.to)).filter(Boolean)
  const reason = issueBlockReason(ca, t)
  const revokedCa = ca.revoked || ca.status === 'Revoked'
  const nextAt = crl?.next_update ? serverMs(crl.next_update) : null
  const crlDue = !revokedCa && nextAt && nextAt - Date.now() < DAY
  const ocspActive = !!(ca.ocsp_enabled && ocsp?.enabled)
  const crlEligible = !ca.pending && (ca.offline || !ca.has_private_key)
  const storage = ca.uses_hsm ? 'hsm' : ca.offline ? 'offline' : ca.has_private_key ? 'software' : 'none'
  const signature = ca.signature_algorithm || ca.hash_algorithm
  const serial = ca.serial_number || ca.serial
  const pick = (id) => onPick?.(id)

  const downloadChain = async () => {
    try {
      await downloadExport(casService.export(ca.id, 'pem', { includeChain: true }), { format: 'pem', name: `${name}-chain` })
      showSuccess(t('cas.side.chainDownloaded'))
    } catch (error) {
      showError(error?.status ? error.message : t('messages.errors.exportFailed.generic'))
    }
  }

  const runAction = (action) => {
    setMenuOpen(false)
    // After the menu dialog gave the focus back: the action's own dialog then keeps it
    requestAnimationFrame(() => requestAnimationFrame(() => action.onClick()))
  }

  // The bar: what the state of the authority calls for, then its certificates; the rest is under « ⋯ », nothing is lost
  const pending = !!ca.pending || ca.status === 'Pending'
  const offered = actions.filter((a) => a.visible && a.inBar !== false)
  const lead = ca.offline ? offered.find((a) => a.id === 'restore')
    : pending ? offered.find((a) => a.id === 'uploadCertificate')
      : issues && !reason ? { id: 'issue', label: t('certificates.issue'), onClick: () => onIssue?.(ca) } : null
  const certificates = readCerts && { id: 'certificates', label: t('common.certificates'), onClick: () => navigate(`/certificates?ca_id=${ca.id}`) }
  const chain = !ca.pending && { id: 'chain', label: t('cas.side.downloadChain'), onClick: downloadChain }
  const bar = [lead, !(lead && pending && !ca.offline) && certificates].filter(Boolean)
  if (!bar.length && chain) bar.push(chain)
  const menu = [chain, certificates, ...offered].filter((a) => a && !bar.includes(a))
  // The reason no other notice of the panel gives (an expired authority)
  const untold = issues && reason && !pending && !revokedCa && !ca.revoked_in_chain && !ca.offline && !holdsNoKey(ca)
  const barButton = (action) => (
    <Btn key={action.id} icon={ACTION_ICONS[action.id]} tone={action === bar[0] ? 'primary' : undefined}
      write={!READS.has(action.id)} data-action={action.id} disabled={action.disabled} onClick={action.onClick}>{action.label}</Btn>
  )

  const importKey = handler('importKey')
  const attachHsmKey = handler('attachHsmKey')

  return (
    <aside className="panel ca-side" aria-labelledby={`${idPrefix}ca-side-title`} data-testid="ca-side" ref={asideRef}>
      <div className="ca-side-top" ref={topRef}>
        <header className="ca-side-head">
          <Icon name={root ? 'shield' : 'branch'} />
          <div>
            <h2 id={`${idPrefix}ca-side-title`} title={name}>{name}</h2>
            <p>{ca.organization || t(root ? 'common.rootCA' : 'common.intermediateCA')}</p>
            <div className="ca-badges"><CAStatePill ca={ca} t={t} /><CAMarks ca={ca} t={t} /></div>
          </div>
          {onDetach && (
            <button type="button" className="icon-btn quiet" data-action="ca-detach" style={{ marginLeft: 'auto' }}
              aria-label={t('inspector.detach')} title={t('inspector.detach')} onClick={onDetach}>
              <Icon name="layers" />
            </button>
          )}
        </header>
        {(bar.length > 0 || menu.length > 0) && (
          <div className="ca-side-bar" role="group" aria-label={t('cas.side.actionsTitle')}>
            {bar.slice(0, -1).map(barButton)}
            {/* The last button and « ⋯ » wrap together: « ⋯ » is never alone on its line */}
            <span className="ca-side-bar-end">
              {bar.slice(-1).map(barButton)}
              {menu.length > 0 && (
                <IconBtn quiet icon="more" label={t('cas.side.moreActions')} id={`${idPrefix}ca-more-actions`} aria-haspopup="dialog"
                  onClick={() => setMenuOpen(true)} />
              )}
            </span>
          </div>
        )}
      </div>

      {pending && <p className="notice warn"><Icon name="clock" />{t('cas.awaitingBannerText')}</p>}
      {revokedCa && (
        <p className="notice bad"><Icon name="block" />{t('cas.revokedBanner', {
          date: ca.revoked_at ? formatDate(ca.revoked_at) : '-',
          reason: t(`revocation.reasons.${ca.revoke_reason || 'unspecified'}`),
        })}</p>
      )}
      {ca.revoked_in_chain && !revokedCa && <p className="notice bad"><Icon name="block" />{t(ca.on_hold_in_chain ? 'cas.side.blocked.chainOnHold' : 'cas.chainRevokedBanner')}</p>}
      {ca.offline && <p className="notice warn"><Icon name="lock" />{t('cas.side.offlineNote')}</p>}
      {untold && <p className="notice"><Icon name="help" />{reason}</p>}
      <SerialConformitySection ca={ca} canWrite={canWrite('cas')} onChanged={setDetail} />
      <ParentConfirmationSection ca={ca} canWrite={canWrite('cas')} onChanged={setDetail} />
      {holdsNoKey(ca) && (
        <p className={needsKeyImport(ca) ? 'notice warn' : 'notice'}>
          <Icon name="key" />
          <span>
            {t(needsKeyImport(ca) ? 'cas.certificateOnlyBanner' : 'cas.noPrivateKeyBanner')}
            {/* The actions on a line of their own, apart from each other, so two links never read as one */}
            {(importKey || attachHsmKey) && (
              <span className="notice-actions">
                {importKey && <SideAction onClick={importKey}>{t('cas.importPrivateKey')}</SideAction>}
                {attachHsmKey && <SideAction onClick={attachHsmKey} data-action="ca-attach-hsm-key">{t('cas.useHsmKey')}</SideAction>}
              </span>
            )}
          </span>
        </p>
      )}

      {/* The sections of the mockup share one term column, so their values line up; in a wide panel each half
          (identity and key, then issuance and revocation) takes a column of its own */}
      <FactsGroup>
        <div className="kvg-col">
          <section className="ca-side-section">
            <h3 className="section-title">{t('cas.side.identity')}</h3>
            <Facts items={[
              [t('cas.side.typeLevel'), `${t(root ? 'cas.side.root' : 'cas.side.intermediate')} · ${t('cas.tree.level', { level })}`],
              [t('cas.side.issuer'), (
                <>
                  {parent ? <button type="button" className="text-link" data-ca-pick={parent.id} onClick={() => pick(parent.id)}>{nameOfCA(parent)}</button>
                    : root ? t('cas.side.selfSigned') : (ca.issuer || '—')}
                  {crossFrom.map((c) => <span key={c.id} className="sub">{t('cas.side.crossIssuedBy', { name: nameOfCA(c) })}</span>)}
                </>
              )],
              [t('cas.side.expiry'), ca.valid_to ? formatDate(ca.valid_to, { time: false }) : '—'],
              ['pathLen', ca.path_length ?? t('cas.side.pathLenNone')],
              { label: t('cas.side.subject'), value: ca.subject || '—', long: true, product: true },
              serial ? { label: t('cas.side.serial'), value: serial, kind: 'hex', long: serial.length > 23, product: true } : { label: t('cas.side.serial'), value: '—', product: true },
              { label: t('cas.side.validFrom'), value: ca.valid_from ? formatDate(ca.valid_from, { time: false }) : '—', product: true },
            ]}>
              <CALabelField ca={ca} canWrite={canWrite('cas')} onChanged={setDetail} idPrefix={idPrefix} tags={tagsOf(cas)} />
            </Facts>
          </section>

          <section className="ca-side-section">
            <h3 className="section-title">{t('cas.side.key')}</h3>
            <Facts items={[
              [t('cas.side.algorithm'), keyAlgorithmLabel(ca.key_type, t, ca.security_level) || '—'],
              {
                label: t('cas.side.storage'), value: t(`cas.side.storageKinds.${storage}`),
                sub: ca.uses_hsm && (ca.hsm_provider_name || ca.hsm_key_label) ? [ca.hsm_provider_name, ca.hsm_key_label].filter(Boolean).join(' / ') : undefined,
              },
              // Named by its hash, as a certificate's signature is
              { label: t('cas.side.signature'), value: signature ? signatureHashName(signature) : '—', product: true },
            ]}>
              <SignatureSchemeField ca={ca} canWrite={canWrite('cas')} onChanged={setDetail} />
            </Facts>
          </section>

        </div>

        <div className="kvg-col">
          <section className="ca-side-section">
            <h3 className="section-title">{t('cas.side.issuance')}</h3>
            <Facts items={[
              [t('cas.side.issued'), ca.certs || 0],
              readCerts && [t('cas.side.revokedOf'), revoked === undefined ? '…' : revoked === null ? '—' : revoked],
              kids.length
                ? [t('cas.side.subAuthorities'), (
                  <ul className="link-list">
                    {kids.map((k) => <li key={k.id}><button type="button" className="text-link" data-ca-pick={k.id} onClick={() => pick(k.id)}>{nameOfCA(k)}</button></li>)}
                  </ul>
                )]
                : { label: t('cas.side.subAuthorities'), absent: t('cas.side.none') },
              crossTo.length > 0 && [t('cas.side.crossIssued'), (
                <ul className="link-list">
                  {crossTo.map((k) => <li key={k.id}><button type="button" className="text-link" data-ca-pick={k.id} onClick={() => pick(k.id)}>{nameOfCA(k)}</button></li>)}
                </ul>
              )],
            ]}>
              <IssuanceVisibilityField ca={ca} canWrite={canWrite('cas')} onChanged={setDetail} />
              <UniqueSubjectField ca={ca} canWrite={canWrite('cas')} onChanged={setDetail} />
              <ShortLivedRevocationField ca={ca} canWrite={canWrite('cas')} onChanged={setDetail} />
              <ComplianceProfileField ca={ca} canWrite={canWrite('cas')} canAttach={canWrite('cas') && hasPermission('admin:system')} onChanged={setDetail} />
            </Facts>
          </section>

          {readCrl && (
            <section className="ca-side-section">
              <h3 className="section-title">{t('cas.side.revocation')}</h3>
              <Facts items={[
                crl === undefined ? [t('cas.side.crlPublished'), '…']
                  : crl ? [t('cas.side.crlPublished'), formatDate(crl.this_update)] : { label: t('cas.side.crlPublished'), absent: t('cas.crlNone'), long: true },
                [t('cas.side.crlNext'), crl?.next_update ? formatDate(crl.next_update) : '—'],
                [t('cas.side.crlNumber'), crl?.crl_number ?? '—'],
                { label: t('cas.side.ocsp'), state: ocspActive ? ['good', t('cas.side.ocspActive')] : ['muted', t('cas.side.ocspInactive')] },
                crl && { label: t('cas.crlEntries'), value: <>{crl.revoked_count ?? 0}{crl.is_external && <span className="muted"> · {t('cas.crlExternal')}</span>}</>, product: true },
                ca.cdp_enabled && ca.cdp_url && { label: t('cas.side.cdp'), value: ca.cdp_url, kind: 'url', long: true, wide: true, product: true },
                ca.ocsp_enabled && ca.ocsp_url && { label: t('cas.side.ocspUrl'), value: ca.ocsp_url, kind: 'url', long: true, wide: true, product: true },
              ]} />
              {crlDue && <p className="notice warn crl-due"><Icon name="warning" /><span>{t('cas.side.crlDue')}</span></p>}
              {crl?.is_stale && !crlDue && <p className="notice warn"><Icon name="warning" /><span>{t('cas.crlStaleWarning')}</span></p>}
              {crlEligible && canWrite('crl') && (
                <div className="ca-side-tools">
                  <button type="button" className="btn" data-write="" onClick={() => setCrlUpload(true)}><Icon name="upload" />{t('cas.uploadCrl')}</button>
                </div>
              )}
            </section>
          )}
        </div>
      </FactsGroup>

      {/* The product's own section, on the panel's whole width: the four of the mockup keep their two columns */}
      <CabfModeSection ca={ca} parent={parent} canWrite={canWrite('cas')} onChanged={setDetail} />

      <CrossCertificatesSection ca={ca} canWrite={canWrite('cas')} />
      <ChainUsageSection ca={ca} />
      <CASideDetails ca={ca} t={t} />

      {menuOpen && (
        <CAActionsDialog name={name} actions={menu} onRun={runAction} onClose={() => setMenuOpen(false)} t={t} />
      )}
      {crlUpload && <UploadCRLModal open onClose={() => setCrlUpload(false)} ca={ca}
        onSuccess={() => window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'crl' } }))} />}
      {modals}
    </aside>
  )
}

/** « Actions de l'autorité », the mockup's certMenu(): the authority's name, then one button per action. */
function CAActionsDialog({ name, actions, onRun, onClose, t }) {
  return (
    <AtelierDialog title={t('cas.side.actionsTitle')} size="narrow" onClose={onClose} testId="ca-actions-dialog">
      <p className="muted" style={{ marginBottom: 20 }}>{name}</p>
      <div className="columns-list">
        {actions.map((a) => (
          <button key={a.id} type="button" className={DANGER.has(a.id) ? 'btn danger' : 'btn'} data-action={a.id}
            data-write={READS.has(a.id) ? undefined : ''} disabled={a.disabled} onClick={() => onRun(a)}>
            <Icon name={ACTION_ICONS[a.id] || 'more'} />{a.label}{DANGER.has(a.id) || a.id === 'offline' ? '…' : ''}
          </button>
        ))}
      </div>
    </AtelierDialog>
  )
}

export default CASide
