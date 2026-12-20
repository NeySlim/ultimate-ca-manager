/**
 * The certificate in the dock: the mockup's inspector() body. The heading (icon, name, state badge,
 * Exporter, Renouveler when the certificate renews, « ⋯ »), the section tabs (Aperçu, Chaîne,
 * Extensions, Historique, then the product's PEM) and the panel. The actions and their dialogs
 * come from useEntityActions, with the zone's export, revocation and issue dialogs.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { DockBody, SkeletonPanel, Btn, IconBtn } from '../../../components/atelier'
import { useInspector, useNotification } from '../../../contexts'
import { usePermission } from '../../../hooks'
import { useFavorites } from '../../../hooks/useFavorites'
import { useEntityActions } from '../../../hooks/useEntityActions'
import { useAddIssuerToTrustStore } from './useAddIssuerToTrustStore'
import { useOpenCa } from './useOpenCa'
import { certificatesService } from '../../../services'
import { entityTitle } from '../../../lib/entityDetail'
import { extractCN, extractData } from '../../../lib/utils'
import { CertBadge } from '../CertBadge'
import { PostQuantumMark } from '../PostQuantumMark'
import { ValidationTypeMark } from '../ValidationTypeMark'
import { NoRevocationMark } from '../NoRevocationMark'
import { ExportDialog } from '../dialogs/ExportDialog'
import { RevokeDialog } from '../dialogs/RevokeDialog'
import { IssueCertificateDialog } from '../IssueCertificateDialog'
import { OverviewPanel } from './OverviewPanel'
import { ChainPanel } from './ChainPanel'
import { ExtensionsPanel } from './ExtensionsPanel'
import { HistoryPanel } from './HistoryPanel'
import { PemPanel } from './PemPanel'
import { CertMenu } from './CertMenu'
import { SECTIONS } from './certificateSections'
import DeployWizard from '../../../components/deploy/DeployWizard'
import { deployWizardOffered } from '../../../components/deploy/deployForms'

const DIALOGS = { Export: ExportDialog, Revoke: RevokeDialog, Issue: IssueCertificateDialog }
// The menu icons of the product's own actions, after the mockup's three
const MENU_ICONS = {
  duplicate: 'copy', 'template-from-cert': 'template', lint: 'policy', uploadKey: 'upload', rename: 'file', unhold: 'refresh',
  liftLocalRevocation: 'refresh', keyRecovery: 'key', delete: 'close',
}
const MENU_ORDER = ['duplicate', 'template-from-cert', 'lint', 'uploadKey', 'rename']
const menuRank = (id) => (MENU_ORDER.includes(id) ? MENU_ORDER.indexOf(id) : MENU_ORDER.length)

/**
 * entry: the inspector's { key, entityId, data }, whose data names its tab; the section is the dock's.
 * In a detached window: idPrefix keeps its ids apart from the dock's, onDone closes it after a deletion.
 */
export function CertificateBody({ entry, onOpenCa, section, onSection: setSection, idPrefix, onDone }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { closeEntity, openEntity, setEntityData } = useInspector()
  const { hasPermission } = usePermission()
  const { showSuccess, showError } = useNotification()
  const { isFavorite, toggleFavorite } = useFavorites('certificates')
  const { key, entityId } = entry
  const [cert, setCert] = useState(entry.data)
  const [loading, setLoading] = useState(!entry.data)
  const [failed, setFailed] = useState(false)
  const [menu, setMenu] = useState(false)
  // The deployment assistant is held here, out of the folded section, so the menu and the section open the same one
  const [deployWizard, setDeployWizard] = useState(false)
  const [deployResume, setDeployResume] = useState({})
  const [deployReload, setDeployReload] = useState(0)

  useEffect(() => {
    if (cert) return undefined
    let cancelled = false
    setLoading(true)
    certificatesService.getById(entityId)
      .then((res) => { if (!cancelled) setCert(extractData(res) || res?.data || res) })
      // A 404 is a certificate gone or outside the account's CA scope (#464): the link names nothing left
      .catch((err) => { if (!cancelled) setFailed(err?.status === 404 ? 'gone' : true) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [entityId]) // eslint-disable-line react-hooks/exhaustive-deps

  // A bulk action of a list on this certificate: closed when deleted, read again otherwise
  useEffect(() => {
    const onChange = (e) => {
      const { type, action, ids } = e.detail || {}
      if (type !== 'certificate' || !(ids || []).some((id) => String(id) === String(entityId))) return
      if (action === 'delete') { if (onDone) onDone(); else closeEntity(key); return }
      certificatesService.getById(entityId)
        .then((res) => setCert(extractData(res) || res?.data || res))
        .catch(() => {})
    }
    window.addEventListener('ucm:data-changed', onChange)
    return () => window.removeEventListener('ucm:data-changed', onChange)
  }, [entityId, key]) // eslint-disable-line react-hooks/exhaustive-deps

  // Kept in the context so switching tabs does not read it again, and its tab keeps its title
  useEffect(() => { if (cert && cert !== entry.data) setEntityData(key, cert) }, [cert]) // eslint-disable-line react-hooks/exhaustive-deps
  const title = cert ? entityTitle('certificate', cert, t) : ''

  const { actions, modals } = useEntityActions({
    type: 'certificate', entity: cert, entityId, onChanged: setCert, onClose: () => (onDone ? onDone() : closeEntity(key)), onOpenEntity: openEntity, dialogs: DIALOGS,
  })
  const openCa = useOpenCa(cert, onOpenCa)
  const trust = useAddIssuerToTrustStore(cert, setCert)

  if (loading || !cert) {
    return (
      <div className="dock-body">
        <div className="detail-panel" id={`${idPrefix || ''}detail-panel`} aria-busy={loading || undefined}>
          {loading ? <SkeletonPanel label={t('common.loading')} />
            : <p className="muted small">{failed === 'gone' ? t('overview.link.gone', { id: entityId }) : failed ? t('inspector.loadFailed') : t('common.notFound')}</p>}
        </div>
      </div>
    )
  }

  const visible = actions.filter((a) => a.visible && a.inBar !== false)
  const exportAction = visible.find((a) => a.id === 'export')
  const renewAction = visible.find((a) => a.id === 'renew')
  const revoke = visible.find((a) => a.id === 'revoke')
  const others = visible.filter((a) => !['export', 'renew', 'revoke'].includes(a.id))
  const revoked = !!cert.revoked
  const commonName = cert.common_name || cert.cn || title
  const copyName = async () => {
    try {
      await navigator.clipboard.writeText(commonName)
      showSuccess(t('inspector.cert.nameCopied'))
    } catch {
      showError(t('inspector.cert.copyFailed'))
    }
  }
  const favorite = isFavorite(cert.id)
  const items = [
    { id: 'copy', icon: 'copy', label: t('inspector.cert.copyName'), onClick: copyName },
    // The journal searches its entries' text: the common name finds this certificate's
    hasPermission('read:audit') && { id: 'activity', icon: 'activity', label: t('inspector.cert.viewActivity'), onClick: () => navigate(`/audit?search=${encodeURIComponent(commonName)}`) },
    revoke && { id: 'revoke', icon: 'block', label: t('inspector.cert.revokeAction'), danger: true, write: true, onClick: revoke.onClick },
    // As the ACME proxy assistant: offered to a writer, its opening is no write (each step's Suivant is)
    hasPermission('write:deploy') && deployWizardOffered(cert) && { id: 'deploy', icon: 'upload', label: t('deploy.wizard.open'), onClick: () => setDeployWizard(true) },
    ...others.filter((a) => !a.danger).sort((a, b) => menuRank(a.id) - menuRank(b.id))
      .map((a) => ({ id: a.id, icon: MENU_ICONS[a.id] || 'cert', label: a.label, onClick: a.onClick, write: a.id !== 'lint' })),
    { id: 'favorite', icon: 'pin', label: favorite ? t('inspector.cert.unfavorite') : t('inspector.cert.favorite'),
      onClick: () => toggleFavorite({ id: cert.id, name: title, subtitle: cert.issuer ? extractCN(cert.issuer) : '' }) },
    trust.offered && { id: 'trust', icon: 'shield', label: t('details.addIssuerToTrustStore'), write: true, onClick: trust.add },
    ...others.filter((a) => a.danger).map((a) => ({ id: a.id, icon: MENU_ICONS[a.id] || 'close', label: a.label, danger: true, write: true, onClick: a.onClick })),
  ].filter(Boolean)

  return (
    <>
      <DockBody icon="cert" title={title} badge={<><CertBadge cert={cert} t={t} /><ValidationTypeMark item={cert} t={t} /><NoRevocationMark item={cert} t={t} /><PostQuantumMark item={cert} t={t} /></>}
        actions={(
          <>
            {exportAction && <Btn tone={revoked || !renewAction ? 'primary' : undefined} write={false} icon="download" data-export={cert.id} onClick={exportAction.onClick}>{t('export.title')}</Btn>}
            {renewAction && <Btn tone="primary" icon="refresh" data-renew={cert.id} onClick={renewAction.onClick}>{t('common.renew')}</Btn>}
            <IconBtn quiet icon="more" title={false} label={t('inspector.moreActions', { name: title })} data-cert-menu={cert.id} onClick={() => setMenu(true)} />
          </>
        )}
        sections={SECTIONS.map((s) => [s, t(`inspector.sections.${s}`)])} section={section} onSection={setSection} sectionsLabel={t('inspector.certificateSections')}
        idPrefix={idPrefix}>
        {section === 'overview' && <OverviewPanel cert={cert} title={title} openCa={openCa} onOpenRelated={(id) => openEntity('certificate', id)} onChanged={setCert} idPrefix={idPrefix}
          deploy={{ open: () => setDeployWizard(true), reload: deployReload }} />}
        {section === 'chain' && <ChainPanel cert={cert} title={title} openCa={openCa} onChanged={setCert} />}
        {section === 'extensions' && <ExtensionsPanel cert={cert} />}
        {section === 'history' && <HistoryPanel cert={cert} />}
        {section === 'pem' && <PemPanel cert={cert} />}
      </DockBody>
      {menu && <CertMenu name={commonName} items={items} revoked={revoked} onClose={() => setMenu(false)} />}
      {modals}
      {deployWizard && (
        <DeployWizard certificate={cert} resume={deployResume} onResume={(patch) => setDeployResume((r) => ({ ...r, ...patch }))}
          onClose={() => { setDeployWizard(false); setDeployReload((n) => n + 1) }}
          onFinish={() => { setDeployResume({}); setDeployWizard(false); setDeployReload((n) => n + 1) }} />
      )}
    </>
  )
}
