/**
 * Certificats SSH: the mockup's ssh module, a simplePage() list (Type, Principaux, Expiration,
 * Autorité, État) with its one-object dock, on the server's pages of SSH certificates. What the
 * product has more (state chips with the server's counts, type and CA filters, server sort and
 * pages, issue by signing a key or generating a pair, import, export, revocation and removal)
 * takes the mockup's chips, toolbar, sortable headers, footer, dock actions and form dialogs.
 */
import { useState, useEffect, useCallback, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useParams, useNavigate } from 'react-router'
import {
  Zone, Icon, Btn, IconBtn, Pill, PageHead, Toolbar, SearchField, FilterSelect, ListView, Dock, DockBody,
  Section, Facts, CodeValue, EmptyBlock, NoMatch, Input, Select, Textarea, ChoiceField, AtelierDialog, Notice, useSortParam,
} from '../components/atelier'
import { sshCertificatesService, sshCasService } from '../services'
import { useNotification } from '../contexts'
import { usePermission, useWebSocket, useClipboard, usePersistedState } from '../hooks'
import { useDockSelection, asId } from '../components/atelier/useDockParam'
import { copyRow, fact } from '../components/atelier/facts'
import { PhoneMoreActions } from './pki/PhoneMoreActions'
import { CertMenu } from './certificates/inspector/CertMenu'
import { formatDate, downloadBlob } from '../lib/utils'
import { SSH_VALIDITY_PRESETS, sshCustomRange, sshLastLocalEnd, sshPresetWithin, sshPresetsFor } from '../lib/sshValidity'
import { serverMs } from '../lib/serverTime'
import { sanitizeDownloadName } from '../lib/filename'
import { SSH_EDDSA_KEY_TYPES, SSH_FIPS_DEFAULT_KEY_TYPE, sshEddsaRefused, sshKeyOptions, useKeyPlatform } from '../lib/policyAlgorithms'
import { askDeletion } from '../lib/confirmDeletion'

// ============= CONSTANTS =============


const KEY_ALGORITHMS = [
  { value: 'ed25519', label: 'Ed25519' },
  { value: 'rsa', label: 'RSA (4096)' },
  { value: 'ecdsa-p256', label: 'ECDSA P-256' },
]

const DEFAULT_EXTENSIONS = [
  'permit-pty',
  'permit-agent-forwarding',
  'permit-X11-forwarding',
  'permit-port-forwarding',
  'permit-user-rc',
]

// The columns the server sorts, by its keys (the principals ask nothing of it); the nearest expiry first
const SORTS = { name: 'key_id', type: 'cert_type', expires: 'valid_to', ca: 'ca', status: 'status' }
const BY_EXPIRY = { key: 'valid_to', asc: true }

// ============= STATUS HELPER =============

function getStatus(cert, t) {
  if (cert.revoked || cert.status === 'revoked') return { key: 'revoked', label: t('sshCertificates.statusRevoked'), tone: 'bad', icon: 'block' }
  // Expired reads as the X.509 certificates do: red and a warning sign, amber is for what is due soon
  if (cert.status === 'expired') return { key: 'expired', label: t('sshCertificates.statusExpired'), tone: 'bad', icon: 'warning' }
  if (cert.valid_to) {
    const validTo = serverMs(cert.valid_to)
    if (!isNaN(validTo) && Date.now() > validTo) return { key: 'expired', label: t('sshCertificates.statusExpired'), tone: 'bad', icon: 'warning' }
  }
  return { key: 'valid', label: t('sshCertificates.statusValid'), tone: 'good', icon: 'check' }
}

const listOf = (value) => (Array.isArray(value) ? value : value ? String(value).split(',') : []).map((v) => String(v).trim()).filter(Boolean)

// ============= MAIN COMPONENT =============

const SSH_CERT_SECTIONS = ['overview', 'grants', 'certificate']

export default function SSHCertificatesPage() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { id: urlCertId } = useParams()
  const { showSuccess, showError, showConfirm } = useNotification()
  const { canRead, canWrite, canDelete } = usePermission()
  // A boolean, not canRead itself: usePermission hands out a new function on every render
  const canListSshCas = canRead('ssh_cas')
  const { copy: clipboardCopy } = useClipboard()
  const { muteToasts } = useWebSocket()

  const [certificates, setCertificates] = useState([])
  const [cas, setCas] = useState([])
  const [loading, setLoading] = useState(true)
  const [certStats, setCertStats] = useState({ valid: 0, expired: 0, revoked: 0, total: 0 })
  // The open certificate and its section live in the URL (`item`, `section`); its detail is read below,
  // so a certificate off the list's page still opens
  const certDock = useDockSelection(certificates, { ready: false, sections: SSH_CERT_SECTIONS })
  const selectedCert = certDock.selected
  const setSelectedCert = certDock.select
  const { section, setSection } = certDock

  const [dialog, setDialog] = useState(null)
  const [revokingCert, setRevokingCert] = useState(null)
  const [importCertData, setImportCertData] = useState('')

  const [page, setPage] = useState(1)
  const [perPage, setPerPage] = useState(25)
  const [total, setTotal] = useState(0)
  // The sort lives in the address; a new one, clicked or read back, starts on page one
  const { sort, onSort } = useSortParam(BY_EXPIRY, Object.values(SORTS))
  const sortBy = sort.key
  const sortOrder = sort.asc ? 'asc' : 'desc'
  const sortMark = `${sortBy}:${sortOrder}`
  const [sortSeen, setSortSeen] = useState(sortMark)
  if (sortSeen !== sortMark) { setSortSeen(sortMark); setPage(1) }

  const [filterStatus, setFilterStatus] = usePersistedState('ucm-ssh-certs-state', '')
  const [filterType, setFilterType] = usePersistedState('ucm-ssh-certs-type', '')
  const [filterCA, setFilterCA] = usePersistedState('ucm-ssh-certs-ca', '')
  const [searchValue, setSearchValue] = useState('')

  // ============= DATA LOADING =============

  const requestSeq = useRef(0)
  const loadData = useCallback(async () => {
    // A reload started earlier must not overwrite a later one
    const seq = ++requestSeq.current
    try {
      setLoading(true)
      const params = { page, per_page: perPage, sort_by: sortBy, sort_order: sortOrder }
      if (filterStatus) params.status = [filterStatus]
      if (filterType) params.type = [filterType]
      if (filterCA) params.ca_id = [filterCA]
      if (searchValue) params.search = searchValue

      const [certsRes, casRes, statsRes] = await Promise.all([
        sshCertificatesService.getAll(params),
        // The CA list is behind read:ssh_cas; without it, only the CA filter and picker are empty
        canListSshCas ? sshCasService.getAll() : Promise.resolve({ data: [] }),
        sshCertificatesService.getStats(),
      ])

      if (seq !== requestSeq.current) return
      setCertificates(certsRes.data || [])
      setCas(casRes.data || [])
      setCertStats(statsRes.data?.certificates || { valid: 0, expired: 0, revoked: 0, total: 0 })
      const totalCount = certsRes.meta?.total || (certsRes.data || []).length
      setTotal(totalCount)
      // The last row of the last page went away: stay on a page that exists
      const lastPage = Math.max(1, Math.ceil(totalCount / perPage))
      if (page > lastPage) setPage(lastPage)
    } catch (error) {
      if (seq !== requestSeq.current) return
      showError(error.message || t('messages.errors.loadFailed.sshCertificates'))
    } finally {
      if (seq === requestSeq.current) setLoading(false)
    }
  }, [page, perPage, sortBy, sortOrder, filterStatus, filterType, filterCA, searchValue, canListSshCas, showError, t])

  useEffect(() => { loadData() }, [loadData])

  // The deep link /ssh/certificates/:id becomes the dock's ?item=, which a reload keeps
  useEffect(() => {
    if (urlCertId && /^\d+$/.test(urlCertId)) navigate(`/ssh/certificates?item=${urlCertId}`, { replace: true })
    else if (urlCertId) navigate('/ssh/certificates', { replace: true })
  }, [urlCertId]) // eslint-disable-line react-hooks/exhaustive-deps

  const certItem = certDock.item
  useEffect(() => {
    if (!certItem || loading) return undefined
    let live = true
    const row = certificates.find((c) => String(c.id) === certItem)
    // A listed row stays shown when its detail cannot be read; an unknown id leaves the URL
    Promise.resolve(sshCertificatesService.getById(row?.id ?? asId(certItem))).then((res) => {
      if (!live) return
      if (res?.data) setSelectedCert({ ...row, ...res.data })
      else if (!row) setSelectedCert(null)
    }, () => { if (live && !row) setSelectedCert(null) })
    return () => { live = false }
  }, [certItem, loading]) // eslint-disable-line react-hooks/exhaustive-deps

  // ============= ACTIONS =============

  const handleSelectCert = setSelectedCert
  const openCert = (cert) => handleSelectCert(cert)

  const handleRevoke = (cert) => { setRevokingCert(cert); setDialog('revoke') }
  const closeRevoke = () => { setDialog(null); setRevokingCert(null) }

  const handleRevokeSubmit = async (reason) => {
    if (!revokingCert) return
    try {
      muteToasts()
      const res = await sshCertificatesService.revoke(revokingCert.id, reason)
      // The KRL revokes serial 0 by key ID under the CA, any other serial by number; a key ID
      // may take a numbered certificate, whose serial takes its other holders (revoked_by)
      showSuccess(!res?.data?.revoked_with?.length
        ? t('messages.success.revoke.sshCertificate')
        : (res.data.revoked_by || []).length > 1
          ? t('sshCertificates.revokedWithKeyIdAndSerials', { keyId: revokingCert.key_id })
          : revokingCert.serial
            ? t('sshCertificates.revokedWithShared', { serial: revokingCert.serial })
            : t('sshCertificates.revokedWithKeyId', { keyId: revokingCert.key_id }))
      if (selectedCert?.id === revokingCert.id) setSelectedCert(null)
      closeRevoke()
      loadData()
    } catch (error) {
      showError(error.message || t('common.operationFailed'))
    }
  }

  const handleDelete = async (cert) => {
    // The server refuses it while valid: the KRL is built from these rows
    if (!cert.revoked && getStatus(cert, t).key === 'valid') {
      const revokeFirst = canWrite('ssh') && await showConfirm(t('sshCertificates.deleteNeedsRevoke'), {
        title: t('certificates.stillValidTitle', { name: cert.key_id }), confirmText: t('sshCertificates.revokeCertificate'), variant: 'danger',
      })
      if (revokeFirst) handleRevoke(cert)
      if (canWrite('ssh')) return
    }
    const confirmed = await askDeletion(showConfirm, t, 'sshCertificate', cert.key_id)
    if (!confirmed) return
    try {
      muteToasts()
      await sshCertificatesService.delete(cert.id)
      showSuccess(t('messages.success.delete.sshCertificate'))
      if (selectedCert?.id === cert.id) setSelectedCert(null)
      loadData()
    } catch (error) {
      showError(error.message || t('messages.errors.deleteFailed.sshCertificate'))
    }
  }

  const handleExport = async (cert) => {
    try {
      const res = await sshCertificatesService.export(cert.id)
      const text = typeof res === 'string' ? res : (res.data?.certificate || res.data || JSON.stringify(res))
      downloadBlob(new Blob([text], { type: 'text/plain' }), sanitizeDownloadName(cert.key_id || t('sshCertificates.export.filename'), '-cert.pub'))
      showSuccess(t('sshCertificates.export.success'))
    } catch (error) {
      showError(error.message || t('common.operationFailed'))
    }
  }

  const handleCopyText = (text) => {
    clipboardCopy(text)
    showSuccess(t('common.copied'))
  }

  const handleIssueSubmit = async (data) => {
    try {
      muteToasts()
      const { mode, ...payload } = data
      const res = mode === 'generate' ? await sshCertificatesService.generate(payload) : await sshCertificatesService.sign(payload)
      showSuccess(t('messages.success.create.sshCertificate'))
      loadData()
      // Behind the dialog, which shows a generated key only once
      if (res?.data?.id) handleSelectCert(res.data)
      return res
    } catch (error) {
      showError(error.message || t('common.operationFailed'))
      throw error
    }
  }

  const closeImport = () => { setDialog(null); setImportCertData('') }
  const handleImportCert = async (e) => {
    e.preventDefault()
    const formData = new FormData(e.target)
    try {
      muteToasts()
      const response = await sshCertificatesService.importCertificate({ certificate: importCertData, descr: formData.get('descr') })
      showSuccess(t('messages.success.create.sshCertificate'))
      closeImport()
      loadData()
      if (response?.data?.id) handleSelectCert(response.data)
    } catch (error) {
      showError(error.message || t('common.operationFailed'))
    }
  }

  // ============= LIST =============

  const typeLabel = (c) => (c.cert_type === 'host' ? t('sshCertificates.typeHost') : t('sshCertificates.typeUser'))
  const statusPill = (c) => { const s = getStatus(c, t); return <Pill label={s.label} tone={s.tone} icon={s.icon} /> }
  // Every principal, whole in the DOM: short of room the cell ends in an ellipsis, the list in its title
  const principalsCell = (c) => listOf(c.principals).join(', ') || '—'
  const views = [
    { id: '', label: t('common.all'), count: certStats.total || 0 },
    { id: 'valid', label: t('sshCertificates.statusValid'), count: certStats.valid || 0 },
    { id: 'expired', label: t('sshCertificates.statusExpired'), count: certStats.expired || 0 },
    { id: 'revoked', label: t('sshCertificates.statusRevoked'), count: certStats.revoked || 0 },
  ]
  const narrowed = Boolean(searchValue || filterStatus || filterType || filterCA)
  const pages = Math.max(1, Math.ceil(total / perPage))
  const issue = canWrite('ssh') ? { label: t('sshCertificates.issueCertificate'), icon: 'plus', onClick: () => setDialog('issue'), primary: true } : undefined
  const changeFilter = (set) => (v) => { set(v); setPage(1) }

  const open = selectedCert
  const openStatus = open && getStatus(open, t)
  const criticalOptions = open?.critical_options && typeof open.critical_options === 'object' ? Object.entries(open.critical_options) : []
  const extensions = open ? (Array.isArray(open.extensions) ? open.extensions : open.extensions ? Object.keys(open.extensions) : []) : []
  // A value the certificate has, else the absence in grey; a fingerprint or a serial in a chip copied whole
  const code = (label, value) => (value || value === 0 ? { label, value: String(value), kind: 'hex' } : { label, absent: '—' })
  // A list goes under its term in a narrow panel
  const list = (label, items) => (items.length ? { label, value: items.join(', '), long: true } : { label, absent: '—', long: true })

  const dock = open && (
    <Dock label={t('atelier.detailOf', { name: t('sshCertificates.title') })} tabsLabel={t('atelier.openItem')} activeKey={open.id}
      tabs={[{ key: open.id, title: open.key_id || t('common.unnamed'), icon: 'terminal' }]} onClose={() => setSelectedCert(null)}>
      <DockBody icon="terminal" title={open.key_id || t('common.unnamed')} badge={statusPill(open)}
        section={section} onSection={setSection} sectionsLabel={t('atelier.sectionsOf', { name: open.key_id || '' })}
        sections={[['overview', t('atelier.overview')], ['grants', t('sshCertificates.grants')], ['certificate', t('sshCertificates.certificate')]]}
        actions={<>
          <Btn icon="download" id="ssh-cert-export" onClick={() => handleExport(open)}>{t('common.export')}</Btn>
          {canWrite('ssh') && openStatus.key === 'valid' && (
            <Btn tone="danger" icon="block" id="ssh-cert-revoke" onClick={() => handleRevoke(open)}>{t('sshCertificates.revokeCertificate')}</Btn>
          )}
          {canDelete('ssh') && <IconBtn quiet icon="more" title={false} label={t('sshCertificates.moreActions', { name: open.key_id || '' })} data-ssh-cert-menu={open.id} onClick={() => setDialog('menu')} />}
        </>}>
        {section === 'overview' && (
          <div className="module-detail">
            {/* Another certificate of the CA holds this serial: the KRL revokes by serial */}
            {open.serial_shared_with?.length > 0 && <Notice tone="warn">{t('sshCertificates.serialSharedDetail', { serial: open.serial })}</Notice>}
            <Section title={t('atelier.properties')}>
              <Facts items={[
                [t('sshCertificates.certType'), typeLabel(open)],
                fact(t('sshCertificates.keyId'), open.key_id),
                code(t('sshCertificates.serial'), open.serial),
                fact(t('common.keyType'), open.key_type),
                // A base64 fingerprint wraps in its chip; the colon-separated bytes keep the digest lines
                copyRow(t('sshCertificates.fingerprint'), open.fingerprint, undefined, { long: true }),
                fact(t('sshCertificates.validFrom'), open.valid_from && formatDate(open.valid_from)),
                fact(t('sshCertificates.validTo'), open.valid_to && formatDate(open.valid_to)),
                [t('atelier.state'), statusPill(open)],
              ]} />
            </Section>
            <Section title={t('sshCertificates.caInfo')}>
              <Facts items={[
                fact(t('sshCertificates.caName'), open.ca_name),
                open.ca_fingerprint && copyRow(t('sshCertificates.caFingerprint'), open.ca_fingerprint, undefined, { long: true }),
              ]} />
            </Section>
          </div>
        )}
        {section === 'grants' && (
          <div className="module-detail">
            <Section title={t('sshCertificates.grants')}>
              <Facts items={[
                list(t('sshCertificates.principals'), listOf(open.principals)),
                list(t('sshCertificates.extensions'), extensions),
                // A critical option holds a command or addresses: a chip copied whole, under its name when narrow
                ...criticalOptions.map(([key, value]) => ({ label: key, long: true, value: <CodeValue value={String(value)} label={key} /> })),
              ]} />
            </Section>
          </div>
        )}
        {section === 'certificate' && (
          <div className="module-detail">
            <Section title={t('sshCertificates.certificateText')}>
              {open.certificate ? <>
                <pre className="mono public-key">{open.certificate}</pre>
                <p className="copy-url"><Btn icon="copy" onClick={() => handleCopyText(open.certificate)}>{t('common.copy')}</Btn></p>
              </> : <p className="muted small">—</p>}
            </Section>
          </div>
        )}
      </DockBody>
    </Dock>
  )

  return (
    <Zone dock={dock} after={<>
      {/* Deletion goes through the panel's « ⋯ » menu, as on the CSR and template panels */}
      {dialog === 'menu' && open && (
        <CertMenu title={t('sshCertificates.actionsTitle')} name={open.key_id || t('common.unnamed')} onClose={() => setDialog(null)}
          items={[{ id: 'delete', icon: 'close', label: t('common.delete'), danger: true, write: true, onClick: () => handleDelete(open) }]} />
      )}
      {dialog === 'issue' && (
        <AtelierDialog title={t('sshCertificates.issueCertificate')} size="wide" onClose={() => setDialog(null)} returnTo="ssh-cert-new">
          <IssueCertificateForm cas={cas} canListCas={canListSshCas} onSubmit={handleIssueSubmit} onCancel={() => setDialog(null)} />
        </AtelierDialog>
      )}
      {dialog === 'import' && (
        <AtelierDialog title={t('sshCertificates.importCertificate')} subtitle={t('sshCertificates.importCertDescription')} size="wide" onClose={closeImport}>
          <form onSubmit={handleImportCert}>
            <div className="form-fields">
              <Textarea label={t('sshCertificates.certificateText')} mono value={importCertData} onChange={(e) => setImportCertData(e.target.value)}
                placeholder={t('sshCertificates.certificateDataPlaceholder')} rows={8} required />
              <Input label={t('common.description')} name="descr" full />
            </div>
            <div className="modal-actions">
              <button type="button" className="btn" data-action="close-modal" onClick={closeImport}>{t('common.cancel')}</button>
              <Btn type="submit" tone="primary" icon="upload">{t('common.import')}</Btn>
            </div>
          </form>
        </AtelierDialog>
      )}
      {dialog === 'revoke' && revokingCert && (
        <AtelierDialog title={t('sshCertificates.revokeCertificate')} subtitle={revokingCert.key_id} size="narrow" onClose={closeRevoke} returnTo="ssh-cert-revoke">
          <RevokeCertificateForm cert={revokingCert} onSubmit={handleRevokeSubmit} onCancel={closeRevoke} />
        </AtelierDialog>
      )}
    </>}>
      <PageHead title={t('sshCertificates.title')} total={t('sshCertificates.subtitle', { count: total })} intent={t('sshCertificates.intent')}
        actions={<>
          <Btn tone="quiet" icon="terminal" id="ssh-switch" to="/ssh/cas">{t('sshCas.title')}</Btn>
          {canWrite('ssh') && <Btn tone="quiet" icon="upload" id="ssh-cert-import" write onClick={() => setDialog('import')}>{t('common.import')}</Btn>}
          <PhoneMoreActions title={t('sshCertificates.title')} items={[
            { id: 'ssh-switch', icon: 'terminal', label: t('sshCas.title'), onClick: () => navigate('/ssh/cas') },
            canWrite('ssh') && { id: 'import', icon: 'upload', label: t('common.import'), write: true, onClick: () => setDialog('import') },
          ]} />
          {issue && <Btn tone="primary" icon="plus" id="ssh-cert-new" onClick={issue.onClick}>{issue.label}</Btn>}
        </>} />
      <ListView label={t('sshCertificates.title')} caption={t('sshCertificates.caption')} icon="terminal" rows={certificates} loading={loading && !certificates.length}
        filters={{ views, active: filterStatus, onChange: changeFilter(setFilterStatus), label: t('sshCertificates.filterByState') }}
        toolbar={(
          <Toolbar>
            <SearchField id="ssh-cert-search" name="q" label={t('sshCertificates.searchLabel')} placeholder={t('sshCertificates.searchLabel')} value={searchValue}
              onChange={changeFilter(setSearchValue)} />
            <FilterSelect id="ssh-cert-type" label={t('sshCertificates.certType')} value={filterType} onChange={changeFilter(setFilterType)}
              options={[{ value: '', label: t('common.allTypes') }, { value: 'user', label: t('sshCertificates.typeUser') }, { value: 'host', label: t('sshCertificates.typeHost') }]} />
            {cas.length > 0 && (
              <FilterSelect id="ssh-cert-ca" label={t('sshCertificates.caName')} value={filterCA} onChange={changeFilter(setFilterCA)}
                options={[{ value: '', label: t('common.allCAs') }, ...cas.map((ca) => ({ value: String(ca.id), label: ca.name || ca.descr }))]} />
            )}
          </Toolbar>
        )}
        title={(c) => c.key_id || t('common.unnamed')} status={statusPill} openedId={open?.id} onOpen={openCert}
        sort={sort} onSort={onSort} nameSort={SORTS.name}
        nameExtra={(c) => (c.serial_shared_with?.length > 0 ? <> <Pill label={t('sshCertificates.serialShared')} tone="warn" icon="warning" /></> : null)}
        columns={[
          { id: 'type', label: t('sshCertificates.certType'), cell: typeLabel, kind: 'fit', priority: 3, sort: SORTS.type },
          { id: 'principals', label: t('sshCertificates.principals'), cell: principalsCell, kind: 'text', grow: true, priority: 4 },
          { id: 'expires', label: t('certificates.expiry'), cell: (c) => (c.valid_to ? formatDate(c.valid_to) : '—'), kind: 'fit', priority: 2, labelled: true, sort: SORTS.expires },
          { id: 'ca', label: t('sshCertificates.caName'), cell: (c) => c.ca_name || '—', kind: 'text', priority: 3, muted: true, sort: SORTS.ca },
          { status: true, sort: SORTS.status },
        ]}
        rowActions={(c) => [
          { icon: 'download', label: t('common.export'), onClick: handleExport },
          ...(canWrite('ssh') && getStatus(c, t).key === 'valid' ? [{ icon: 'block', label: t('sshCertificates.revokeCertificate'), write: true, onClick: handleRevoke }] : []),
          ...(canDelete('ssh') ? [{ icon: 'close', label: t('common.delete'), write: true, onClick: handleDelete }] : []),
        ]}
        empty={narrowed ? (
          <NoMatch title={t('table.noResults')} text={t('table.adjustFilters')} resetLabel={t('table.clearFilters')}
            onReset={() => { setSearchValue(''); setFilterStatus(''); setFilterType(''); setFilterCA(''); setPage(1) }} />
        ) : (
          <EmptyBlock id="ssh-certs" icon="terminal" title={t('sshCertificates.noData')} text={t('sshCertificates.noDataDescription')} action={issue} />
        )}
        footer={total > 0 ? {
          range: t('sshCertificates.pageRange', { start: (page - 1) * perPage + 1, end: Math.min(page * perPage, total), count: total }),
          pagination: { page, pages, perPage, sizes: [10, 25, 50, 100], onPage: setPage, onPerPage: (n) => { setPerPage(n); setPage(1) } },
        } : undefined} />
    </Zone>
  )
}

// ============= ISSUE CERTIFICATE FORM =============

function IssueCertificateForm({ cas, canListCas = true, onSubmit, onCancel }) {
  const { t } = useTranslation()
  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState(null)

  const [mode, setMode] = useState('sign')
  const [caId, setCaId] = useState('')
  const [certType, setCertType] = useState('user')
  const [keyId, setKeyId] = useState('')
  const [publicKey, setPublicKey] = useState('')
  const [keyAlgorithm, setKeyAlgorithm] = useState('ed25519')
  // FIPS mode on a module without Ed25519: generated keys then default to ECDSA P-256
  const { fips, fipsKeys } = useKeyPlatform()
  const eddsaRefused = sshEddsaRefused(fips, fipsKeys)
  useEffect(() => {
    if (eddsaRefused) setKeyAlgorithm((prev) => (SSH_EDDSA_KEY_TYPES.includes(prev) ? SSH_FIPS_DEFAULT_KEY_TYPE : prev))
  }, [eddsaRefused])
  const [principalsText, setPrincipalsText] = useState('')
  const [validityPreset, setValidityPreset] = useState('24h')
  const [customFrom, setCustomFrom] = useState('')
  const [customTo, setCustomTo] = useState('')
  const [rangeError, setRangeError] = useState(null)
  const [extensions, setExtensions] = useState([...DEFAULT_EXTENSIONS])
  const [showCriticalOptions, setShowCriticalOptions] = useState(false)
  const [forceCommand, setForceCommand] = useState('')
  const [sourceAddress, setSourceAddress] = useState('')

  // The first CA by default
  useEffect(() => {
    if (cas.length > 0 && !caId) setCaId(String(cas[0].id))
  }, [cas]) // eslint-disable-line react-hooks/exhaustive-deps

  const selectedCa = cas.find((c) => String(c.id) === String(caId))
  const customKeyId = !!selectedCa?.allow_custom_key_id
  const principalNames = principalsText.split(',').map((p) => p.trim()).filter(Boolean)
  // What the CA writes when the requester sets nothing, as signing.py does
  const defaultKeyId = selectedCa && principalNames.length ? `${principalNames.join(',')}@${selectedCa.descr}` : ''

  // The certificate type follows the selected CA's ca_type
  useEffect(() => {
    if (!caId) return
    const ca = cas.find((c) => String(c.id) === String(caId))
    if (ca?.ca_type && ca.ca_type !== certType) setCertType(ca.ca_type)
  }, [caId, cas]) // eslint-disable-line react-hooks/exhaustive-deps

  // The presets follow the CA's max_ttl (#497)
  useEffect(() => {
    if (selectedCa) setValidityPreset((v) => sshPresetWithin(v, selectedCa))
  }, [selectedCa?.id, selectedCa?.max_ttl]) // eslint-disable-line react-hooks/exhaustive-deps

  const toggleExtension = (ext) => setExtensions((prev) => (prev.includes(ext) ? prev.filter((e) => e !== ext) : [...prev, ext]))

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (!caId) return
    if (mode === 'sign' && !publicKey.trim()) return
    // West of UTC a local 9999-12-31 can fall in year 10000: refused here, never sent as "+010000-…".
    // The instants sent below are the ones this check read
    const range = validityPreset === 'custom' ? sshCustomRange(customFrom, customTo) : null
    setRangeError(range?.refused ? t('sshCertificates.endPastLast') : null)
    if (range?.refused) return
    setLoading(true)
    try {
      const preset = SSH_VALIDITY_PRESETS.find((p) => p.value === validityPreset)
      const data = {
        mode,
        ca_id: parseInt(caId, 10),
        cert_type: certType,
        principals: principalNames,
        extensions: certType === 'user' ? extensions : [],
      }
      if (customKeyId && keyId.trim()) data.key_id = keyId.trim()
      if (preset?.seconds) data.validity_seconds = preset.seconds
      if (preset?.noExpiry) data.no_expiry = true
      if (mode === 'sign') data.public_key = publicKey.trim()
      else data.key_type = keyAlgorithm
      if (range) {
        // The inputs hold local time without an offset: the server reads UTC
        if (range.valid_from) data.valid_from = range.valid_from
        if (range.valid_to) data.valid_to = range.valid_to
      }
      const critical = {}
      if (certType === 'user' && forceCommand.trim()) critical['force-command'] = forceCommand.trim()
      if (certType === 'user' && sourceAddress.trim()) critical['source-address'] = sourceAddress.trim()
      if (Object.keys(critical).length > 0) data.critical_options = critical

      const res = await onSubmit(data)
      if (res?.data) setResult({ ...res.data, _mode: mode })
      else onCancel()
    } catch {
      // the page has shown the error
    } finally {
      setLoading(false)
    }
  }

  if (result) return <GeneratedResultView result={result} onClose={onCancel} />

  return (
    <form onSubmit={handleSubmit}>
      <div className="form-fields">
        <ChoiceField name="sshIssueMode" legend={t('sshCertificates.issueMode')} value={mode} onChange={setMode}
          options={[{ value: 'sign', label: t('sshCertificates.signPublicKey') }, { value: 'generate', label: t('sshCertificates.generateKeyPair') }]} />
        <Select label={t('sshCertificates.selectCa')} value={caId} onChange={setCaId} options={cas.map((ca) => ({ value: String(ca.id), label: ca.name }))}
          placeholder={t('sshCertificates.selectCa')} error={!canListCas ? t('sshCertificates.issueNeedsCaRead') : undefined} />
        <Select label={t('sshCertificates.certType')} value={certType} onChange={setCertType}
          options={[{ value: 'user', label: t('sshCertificates.typeUser') }, { value: 'host', label: t('sshCertificates.typeHost') }]} />

        {/* Key ID: chosen only where the CA allows it, else set by the CA */}
        {customKeyId ? (
          <Input label={t('sshCertificates.keyId')} value={keyId} onChange={(e) => setKeyId(e.target.value)}
            placeholder={defaultKeyId || t('sshCertificates.modal.keyIdPlaceholder')} full />
        ) : (
          <div className="field full">
            <span>{t('sshCertificates.keyId')}</span>
            <small data-testid="ssh-key-id-set-by-ca">
              {defaultKeyId ? t('sshCertificates.modal.keyIdSetByCa', { keyId: defaultKeyId }) : t('sshCertificates.modal.keyIdSetByCaPending')}
            </small>
          </div>
        )}

        {mode === 'sign' ? (
          <Textarea label={t('sshCertificates.publicKey')} mono value={publicKey} onChange={(e) => setPublicKey(e.target.value)}
            placeholder={t('sshCertificates.modal.publicKeyPlaceholder')} rows={3} required />
        ) : (
          <Select label={t('common.keyAlgorithm')} value={keyAlgorithm} onChange={setKeyAlgorithm} options={sshKeyOptions(KEY_ALGORITHMS, fips, fipsKeys)} />
        )}

        <Input label={t('sshCertificates.principals')} value={principalsText} onChange={(e) => setPrincipalsText(e.target.value)}
          placeholder={t('sshCertificates.modal.principalsPlaceholder')} />
        <Select label={t('sshCertificates.validityPreset')} value={validityPreset} onChange={setValidityPreset}
          options={sshPresetsFor(selectedCa).map((p) => ({ value: p.value, label: p.noExpiry ? t('common.noExpiryOption') : t(`sshCertificates.presets.${p.value}`) }))} />
        {validityPreset === 'never' && (
          <p className="notice warn full" role="note"><Icon name="warning" /><span>{t('sshCertificates.noExpiryWarning')}</span></p>
        )}
        {validityPreset === 'custom' && <>
          <Input type="datetime-local" label={t('sshCertificates.validFrom')} value={customFrom} max={sshLastLocalEnd()} onChange={(e) => { setRangeError(null); setCustomFrom(e.target.value) }} />
          <Input type="datetime-local" label={t('sshCertificates.validTo')} required value={customTo} max={sshLastLocalEnd()} error={rangeError || undefined} onChange={(e) => { setRangeError(null); setCustomTo(e.target.value) }} />
        </>}

        {/* Extensions: user certificates only */}
        {certType === 'user' && (
          <fieldset className="field full">
            <legend>{t('sshCertificates.extensions')}</legend>
            <div className="choice-grid">
              {DEFAULT_EXTENSIONS.map((ext) => (
                <label key={ext} className="checkbox-line">
                  <input type="checkbox" checked={extensions.includes(ext)} onChange={() => toggleExtension(ext)} />
                  <span className="mono">{ext}</span>
                </label>
              ))}
            </div>
          </fieldset>
        )}

        {/* Critical options, folded as the mockup's Avancé: OpenSSH defines none for host certificates */}
        {certType === 'user' && (
          <div className="field full advanced">
            <button type="button" className="advanced-toggle" id="ssh-critical-toggle" aria-expanded={showCriticalOptions} aria-controls="ssh-critical-panel"
              onClick={() => setShowCriticalOptions((v) => !v)}>
              <Icon name={showCriticalOptions ? 'down' : 'right'} /><span>{t('sshCertificates.criticalOptions')}</span>
            </button>
            <div className="advanced-panel" id="ssh-critical-panel" hidden={!showCriticalOptions}>
              <Input label={t('sshCertificates.forceCommand')} value={forceCommand} onChange={(e) => setForceCommand(e.target.value)} placeholder="e.g. /usr/bin/rsync" />
              <Input label={t('sshCertificates.sourceAddress')} value={sourceAddress} onChange={(e) => setSourceAddress(e.target.value)} placeholder="e.g. 10.0.0.0/8,192.168.1.0/24" />
            </div>
          </div>
        )}
      </div>
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" onClick={onCancel}>{t('common.cancel')}</button>
        <Btn type="submit" tone="primary" icon="terminal" disabled={loading || !caId || (mode === 'sign' && !publicKey.trim()) || undefined}>
          {t('sshCertificates.issueCertificate')}
        </Btn>
      </div>
    </form>
  )
}

// ============= GENERATED RESULT VIEW =============

function GeneratedResultView({ result, onClose }) {
  const { t } = useTranslation()
  const { showSuccess } = useNotification()
  const { copy: clipboardCopy } = useClipboard()
  const isGenerated = result._mode === 'generate'
  const keyId = result.key_id || 'ssh_cert'
  const copy = (text) => { clipboardCopy(text); showSuccess(t('common.copied')) }
  const download = (content, filename) => downloadBlob(new Blob([content], { type: 'text/plain' }), filename)

  const block = (label, text, filename, id) => (
    <section className="field full" aria-labelledby={id}>
      <span id={id}>{label}</span>
      <pre className="mono public-key">{text}</pre>
      <div className="copy-url">
        <Btn icon="download" onClick={() => download(text, filename)}>{t('common.download')}</Btn>{' '}
        <IconBtn icon="copy" label={t('common.copy')} onClick={() => copy(text)} />
      </div>
    </section>
  )

  return (
    <div>
      <div className="notice"><Icon name="check" /><span>{t('sshCertificates.certificateIssued')}</span></div>
      {isGenerated && result.private_key && <Notice tone="warn">{t('sshCertificates.privateKeyWarning')}</Notice>}
      <div className="form-fields">
        {isGenerated && result.private_key && block(t('sshCertificates.generatedPrivateKey'), result.private_key, sanitizeDownloadName(keyId, ''), 'ssh-result-key')}
        {result.certificate && block(t('sshCertificates.generatedCertificate'), result.certificate, sanitizeDownloadName(keyId, '-cert.pub'), 'ssh-result-cert')}
        {result.public_key && block(t('sshCertificates.publicKey'), result.public_key, sanitizeDownloadName(keyId, '.pub'), 'ssh-result-pub')}
      </div>
      <div className="modal-actions">
        <Btn tone="primary" write={false} data-action="close-modal" onClick={onClose}>{t('common.close')}</Btn>
      </div>
    </div>
  )
}

// ============= REVOKE CERTIFICATE FORM =============

function RevokeCertificateForm({ cert, onSubmit, onCancel }) {
  const { t } = useTranslation()
  const [reason, setReason] = useState('')
  const [loading, setLoading] = useState(false)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setLoading(true)
    try {
      await onSubmit(reason)
    } finally {
      setLoading(false)
    }
  }

  return (
    <form onSubmit={handleSubmit}>
      <div className="notice bad" role="alert">
        <Icon name="warning" />
        <span>
          <span>{t('sshCertificates.revokeConfirm')}</span>
          {cert?.serial_shared_with?.length > 0 && <>{' '}<span>{t('sshCertificates.revokeSharedSerial', { serial: cert.serial })}</span></>}
          {cert && cert.serial === 0 && <>{' '}<span>{t('sshCertificates.revokeSerialZero', { keyId: cert.key_id })}</span></>}
        </span>
      </div>
      <div className="form-fields">
        <Textarea label={t('sshCertificates.revokeReason')} value={reason} onChange={(e) => setReason(e.target.value)}
          placeholder={t('sshCertificates.revokeReasonPlaceholder')} rows={3} data-autofocus />
      </div>
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" onClick={onCancel}>{t('common.cancel')}</button>
        <Btn type="submit" tone="danger" icon="block" disabled={loading || undefined}>{t('sshCertificates.revokeCertificate')}</Btn>
      </div>
    </form>
  )
}
