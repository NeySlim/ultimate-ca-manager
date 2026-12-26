/**
 * CAsPage: the mockup's Authorities view (pageHead, then caView(): the trust hierarchy beside the
 * side panel of the selected authority, caSide()). The product keeps its state filters, its search,
 * a flat list beside the tree, the chain repair, the import and the creation of an authority.
 * The selected authority lives in the URL (`?authority=`), as in the mockup.
 */
import { useState, useEffect, useMemo, useCallback, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams, useParams, useNavigate } from 'react-router'
import {
  Zone, PageHead, Btn, IconBtn, Icon, FilterChips, Toolbar, SearchField, EmptyBlock, LoadError, LoadCause, SkeletonCards, AtelierDialog, BatchBar,
} from '../components/atelier'
import { SmartImportModal } from '../components/SmartImport'
import { casService, crlService } from '../services'
import { useNotification } from '../contexts'
import { usePermission, useRecentHistory, useWebSocket } from '../hooks'
import { useMobile } from '../contexts/MobileContext'
import { downloadExport } from '../lib/exportDownload'
import { downloadBlob, warnSkippedExport } from '../lib/utils'
import { useBulkAction } from '../hooks/useBulkAction'
import { remembered } from '../lib/sharedRequest'
import { HierarchyTree } from './cas/HierarchyTree'
import { CAList } from './cas/CAList'
import { CASide } from './cas/CASide'
import { CATagFilter } from '../components/cas/CATag'
import { tagsOf } from '../lib/caTags'
import { useCrossLinks } from './cas/useCrossLinks'
import { useDetached } from '../components/detached/useDetached'
import { ManageTemplatePinsModal } from '../components/cas/ManageTemplatePinsModal'
import { ChainRepairBar } from './cas/ChainRepairBar'
import { CreateCAModal } from './cas/CreateCAModal'
import PkiSetupWizard from './cas/PkiSetupWizard'
import { RestorePrimaryModal } from '../components/cas/RestorePrimaryModal'
import { IssueCertificateDialog } from './certificates/IssueCertificateDialog'
import { soleImported } from '../lib/importResult'
import { useOpenEntity } from '../hooks/useOpenEntity'
import { buildForest, filterCAs, viewCounts, chainNeedsAttention, nameOfCA, layoutRoots } from './cas/caTree'
import { useSetup, setupPending, openSetupAction } from '../components/shell/useSetup'

const VIEW_MODES = ['tree', 'list']
// 'org' and 'columns' are views the tree replaced: a stored choice of them opens the tree
const storedViewMode = () => {
  try {
    const mode = localStorage.getItem('ucm-ca-view-mode')
    return VIEW_MODES.includes(mode) ? mode : 'tree'
  } catch { return 'tree' }
}
const REQUEST = 'GET /api/v2/cas'
// A queued chain repair is polled every 5 s, ten minutes at most
const REPAIR_POLL_MS = 5000
const REPAIR_POLLS = 120

/**
 * No authority yet: Set up a PKI for who may open it; else, while the first-run steps remain, the way
 * to the assistant, else Create a CA (the mockup's emptyAction).
 */
function CAsEmpty({ onCreate, onSetup, setupReady = true }) {
  const { t } = useTranslation()
  const { hasPermission } = usePermission()
  // Mounted only on an empty page: the first-run state is read then, not on every visit
  const setup = useSetup({ admin: hasPermission('*') && !onSetup })
  const action = onSetup ? { label: t('cas.pkiWizard.open'), icon: 'layers', primary: true, onClick: onSetup, disabled: !setupReady || undefined }
    : setupPending(setup) ? openSetupAction(t)
      : onCreate ? { label: t('common.createCA'), icon: 'plus', primary: true, onClick: onCreate } : undefined
  return <EmptyBlock id="cas" icon="shield" title={t('cas.empty.title')} text={t('cas.empty.text')} action={action} />
}

export default function CAsPage() {
  const { t, i18n } = useTranslation()
  const { id: urlCAId } = useParams()
  const navigate = useNavigate()
  const { isMobile } = useMobile()
  const openEntity = useOpenEntity()
  const detached = useDetached()
  const { showSuccess, showError, showWarning, showConfirm } = useNotification()
  const { canWrite, canDelete, canRead, hasPermission } = usePermission()
  const { muteToasts } = useWebSocket()
  const [searchParams, setSearchParams] = useSearchParams()
  const { addToHistory } = useRecentHistory('cas')

  const [cas, setCAs] = useState([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(null)
  const [loaded, setLoaded] = useState(false)
  const [showPinsModal, setShowPinsModal] = useState(false)
  const [pinsModalCA, setPinsModalCA] = useState(null)
  const [createOpen, setCreateOpen] = useState(false)
  // The full form opened from the PKI setup, on its type and parent: a new key mounts it with them
  const [createSeed, setCreateSeed] = useState({ n: 0 })
  const [pkiOpen, setPkiOpen] = useState(false)
  // Once shown, the PKI setup stays mounted while the page reads its list again (its own creations do)
  const [pkiShown, setPkiShown] = useState(false)
  const [pkiResume, setPkiResume] = useState({})
  const [showImportModal, setShowImportModal] = useState(false)
  const [helpOpen, setHelpOpen] = useState(false)
  // On a phone the mockup hides the head's secondary buttons: they stay one tap away under « ⋯ »
  const [pageMenu, setPageMenu] = useState(false)
  const [issueCA, setIssueCA] = useState(null)
  const [ocsp, setOcsp] = useState(null)
  const sideRef = useRef(null)

  // The search filters both views; the state tab and the tag live in the URL (`view`, `tag`)
  const [searchQuery, setSearchQuery] = useState('')

  // Chain repair state
  const [chainRepair, setChainRepair] = useState(null)
  const [chainRepairRunning, setChainRepairRunning] = useState(false)
  const [repairOpen, setRepairOpen] = useState(false)
  // CA records damaged before cross-certificates existed (#400), with their explicit repairs
  const [crossFindings, setCrossFindings] = useState([])
  const [restoreFinding, setRestoreFinding] = useState(null)
  // { from, to } authority ids: `from` issued a cross-certificate to `to`

  const [viewMode, setViewMode] = useState(storedViewMode)
  useEffect(() => {
    try { localStorage.setItem('ucm-ca-view-mode', viewMode) } catch { /* Storage is optional. */ }
  }, [viewMode])

  // canWrite() is a fresh function each render: depend on the boolean it computes
  const canWriteCAs = canWrite('cas')
  // Import opens Smart Import, whose routes are global: read and write:certificates on every CA
  const canImport = canWriteCAs && hasPermission('read:certificates') && hasPermission('write:certificates')
  // The PKI setup reads the protocol address first: without read:settings its entries open the full form
  const canSetupPki = canWriteCAs && hasPermission('read:settings')
  const loadCAs = useCallback(async () => {
    // What the tab last read, shown while the list is read again
    const memory = remembered(() => casService.peekAll())
    if (memory) {
      setCAs(memory.data || [])
      setLoadError(null)
      setLoaded(true)
    } else setLoading(true)
    try {
      const casData = await casService.getAll()
      setCAs(casData.data || [])
      setLoadError(null)
    } catch (error) {
      if (memory) setCAs([])
      setLoadError({ status: error?.status, request: REQUEST, message: error?.message })
    } finally {
      setLoading(false)
      setLoaded(true)
    }
    // Chain repair status (non-blocking, writers only)
    if (canWriteCAs) {
      casService.getChainRepairStatus().then((res) => setChainRepair(res.data || null)).catch(() => {})
      casService.getCrossFindings().then((res) => setCrossFindings(res.data?.findings || [])).catch(() => setCrossFindings([]))
    }
  }, [canWriteCAs])

  useEffect(() => {
    loadCAs()
    if (canRead('certificates')) crlService.getOcspStatus().then((res) => setOcsp(res?.data || null)).catch(() => setOcsp(null))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // `?action=create` (the palette) and `?action=setup-pki` (setup steps) open their dialog, the page
  // already open or not, then leave the URL; the PKI setup falls back to the form without read:settings
  const askedAction = searchParams.get('action')
  useEffect(() => {
    if (askedAction !== 'create' && askedAction !== 'setup-pki') return
    if (askedAction === 'setup-pki' && canSetupPki) setPkiOpen(true)
    else if (canWriteCAs) openCreate()
    const next = new URLSearchParams(searchParams)
    next.delete('action')
    setSearchParams(next, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [askedAction])

  // Reload when an action changed an authority; the listener follows the loader (#345)
  useEffect(() => {
    const handler = (e) => { if (e.detail?.type === 'ca') loadCAs() }
    window.addEventListener('ucm:data-changed', handler)
    return () => window.removeEventListener('ucm:data-changed', handler)
  }, [loadCAs])

  // « Gérer les épingles » of the actions opens the pins dialog of this page
  useEffect(() => {
    const handler = (e) => {
      const ca = cas.find((c) => c.id === e.detail?.caId)
      if (ca) { setPinsModalCA(ca); setShowPinsModal(true) }
    }
    window.addEventListener('ucm:open-pins-modal', handler)
    return () => window.removeEventListener('ucm:open-pins-modal', handler)
  }, [cas])

  // The authority shown beside the tree: `?authority=` (the mockup's), `?selected=` and /cas/:id lead there
  const select = useCallback((id) => {
    const next = new URLSearchParams(window.location.search)
    next.set('authority', String(id))
    next.delete('selected')
    setSearchParams(next, { replace: true })
  }, [setSearchParams])
  useEffect(() => {
    const legacy = urlCAId || searchParams.get('selected')
    if (!legacy) return
    const id = parseInt(legacy, 10)
    if (Number.isNaN(id)) return
    const next = new URLSearchParams(searchParams)
    next.delete('selected')
    next.set('authority', String(id))
    navigate({ pathname: '/cas', search: `?${next.toString()}` }, { replace: true })
  }, [urlCAId, searchParams, navigate])

  const runChainRepair = useCallback(async () => {
    setChainRepairRunning(true)
    try {
      const res = await casService.runChainRepair()
      setChainRepair(res.data || null)
      if (!res.data?.running) loadCAs()
    } catch { /* the strip keeps its last status */ }
    finally { setChainRepairRunning(false) }
  }, [loadCAs])

  // A run the scheduler process still holds: its counts are read once the task status moves
  useEffect(() => {
    if (!chainRepair?.running) return undefined
    const queued = chainRepair.task || {}
    let polls = 0
    let done = false
    // Every attempt counts toward the ceiling, a failed one too: the strip never waits forever
    const id = setInterval(async () => {
      polls += 1
      let res = null
      try { res = await casService.getChainRepairStatus() } catch { /* counted; asked again until the ceiling */ }
      if (done) return
      const task = res?.data?.task || {}
      // Over when the task moved or when the server no longer reads the run as going
      const moved = !!res && (task.run_count !== queued.run_count || task.last_run !== queued.last_run
        || res.data?.running === false)
      if (!moved && polls < REPAIR_POLLS) return
      done = true
      clearInterval(id)
      if (!res) { setChainRepair({ ...chainRepair, running: false, unreadable: true }); return }
      // At the ceiling the strip stops saying running, whatever the server still says
      setChainRepair(res.data ? { ...res.data, running: res.data.running && moved } : null)
      if (moved) loadCAs()
    }, REPAIR_POLL_MS)
    return () => { done = true; clearInterval(id) }
  }, [chainRepair, loadCAs])

  const handleConvertToCross = async (finding) => {
    const confirmed = await showConfirm(t('crossCerts.convertConfirm', { name: finding.ca_name, root: finding.root_name }), {
      title: t('crossCerts.convertToCross'), confirmText: t('crossCerts.convertToCross'), variant: 'danger',
    })
    if (!confirmed) return
    try {
      const res = await casService.convertToCross(finding.ca_id)
      for (const w of res?.data?.warnings || []) showWarning(w)
      showSuccess(t('crossCerts.converted'))
      loadCAs()
    } catch (error) {
      showError(error.message || t('crossCerts.convertFailed'))
    }
  }

  const handleDownload = async (ca) => {
    try {
      await downloadExport(casService.export(ca.id, 'pem'), { format: 'pem', name: nameOfCA(ca) || 'ca' })
      showSuccess(t('messages.success.export.ca'))
    } catch (error) {
      showError(error?.status ? error.message : t('messages.errors.exportFailed.generic'))
    }
  }

  // Who cross-certified whom, for the links of the tree and the side panel
  const crossLinks = useCrossLinks(cas)

  // State filters: the counters cover every authority, whatever the search
  const counts = useMemo(() => viewCounts(cas), [cas])
  const views = useMemo(() => counts.map(({ id, count }) => ({ id, count, label: t(`cas.views.${id || 'all'}`) })), [counts, t])
  const urlView = searchParams.get('view') || ''
  const activeView = counts.some((v) => v.id === urlView) ? urlView : ''
  const setView = (id) => {
    const next = new URLSearchParams(searchParams)
    if (id) next.set('view', id)
    else next.delete('view')
    setSearchParams(next, { replace: true })
  }
  // null: every tag; '' (`tag=`): the authorities without one
  const activeTag = searchParams.get('tag')
  const tags = useMemo(() => tagsOf(cas), [cas])
  const setTag = (tag) => {
    const next = new URLSearchParams(searchParams)
    if (tag === null) next.delete('tag')
    else next.set('tag', tag)
    setSearchParams(next, { replace: true })
  }
  const resetFilters = () => {
    setSearchQuery('')
    const next = new URLSearchParams(searchParams)
    next.delete('view')
    next.delete('tag')
    setSearchParams(next, { replace: true })
  }

  const allForest = useMemo(() => buildForest(cas), [cas])
  const forest = useMemo(() => buildForest(cas, { view: activeView, query: searchQuery, tag: activeTag }), [cas, activeView, searchQuery, activeTag])
  const listed = useMemo(() => filterCAs(cas, { view: activeView, query: searchQuery, tag: activeTag }), [cas, activeView, searchQuery, activeTag])

  // The ticked authorities of the list: only those it shows, so a search or a tab never acts on a hidden one
  const [picked, setPicked] = useState(() => new Set())
  useEffect(() => {
    setPicked((prev) => {
      const shown = new Set(listed.map((ca) => ca.id))
      const kept = new Set([...prev].filter((id) => shown.has(id)))
      return kept.size === prev.size ? prev : kept
    })
  }, [listed])
  const pickedCAs = listed.filter((ca) => picked.has(ca.id))
  const casById = useMemo(() => new Map(cas.map((ca) => [ca.id, ca])), [cas])
  const bulk = useBulkAction({
    type: 'cas', nameOf: (ca) => nameOfCA(ca) || `#${ca.id}`, lookup: (id) => casById.get(id),
    open: (id) => openEntity('ca', id),
    // The list reads again on the bulk's ucm:data-changed
    onDone: () => setPicked(new Set()),
  })
  const exportPicked = async () => {
    try {
      const blob = await casService.bulkExport(pickedCAs.map((ca) => ca.id), 'pem')
      if (blob) downloadBlob(blob, 'ca-certificates.pem')
      showSuccess(t('operations.bulkSuccess', { action: t('common.export'), count: blob?.exportedCount ?? pickedCAs.length }))
      warnSkippedExport(blob, t, showWarning)
    } catch (error) {
      showError(error?.status ? error.message : t('messages.errors.exportFailed.generic'))
    }
  }
  // cas/bulk/delete is not ca_scoped: delete:cas held on every CA
  const batch = pickedCAs.length > 0 && (
    <BatchBar count={t('table.selectedCount', { count: pickedCAs.length })} onClear={() => setPicked(new Set())}>
      <Btn icon="download" data-action="bulk-export" onClick={exportPicked}>{t('operations.exportPem')}</Btn>
      {hasPermission('delete:cas') && (
        <Btn tone="danger" icon="close" data-action="bulk-delete" onClick={() => bulk.ask('delete', pickedCAs)}>{t('common.delete')}</Btn>
      )}
    </BatchBar>
  )

  const wanted = Number(searchParams.get('authority'))
  // The mockup shows its first authority when none is chosen: the first card of the tree
  const first = useMemo(() => {
    const { branches, compact, idle } = layoutRoots(forest, { query: searchQuery, linked: new Set(crossLinks.flatMap((l) => [l.from, l.to])) })
    return branches[0] || compact[0] || idle[0] || cas[0]
  }, [forest, searchQuery, crossLinks, cas])
  const selected = allForest.byId.get(wanted) || (loaded ? first : null) || null
  const selectedId = selected?.id

  const onSelect = (ca, { keyboard = false } = {}) => {
    if (!ca) return
    select(ca.id)
    addToHistory({ id: ca.id, name: nameOfCA(ca) || `CA ${ca.id}`, subtitle: t(ca.type === 'root' ? 'common.rootCA' : 'common.intermediateCA') })
    // On a phone the panel sits under the tree: a tap brings it into view
    if (isMobile && !keyboard) requestAnimationFrame(() => sideRef.current?.scrollIntoView?.({ block: 'start' }))
  }
  // A link of the side panel: the mockup's selectCA(), which then focuses the node in the tree
  const pick = (id) => {
    const ca = allForest.byId.get(id)
    if (!ca) return
    onSelect(ca, { keyboard: true })
    requestAnimationFrame(() => document.getElementById(`ca-node-${id}`)?.focus())
  }

  // The PKI setup works on the list: it opens once the first read is done and succeeded
  const listReady = loaded && !loading && !loadError
  const openCreate = (seed = null) => {
    setCreateSeed((prev) => ({ n: prev.n + 1, ...(seed || {}) }))
    setCreateOpen(true)
  }
  useEffect(() => { if (pkiOpen && listReady) setPkiShown(true) }, [pkiOpen, listReady])
  const closePki = () => { setPkiOpen(false); setPkiShown(false); loadCAs() }
  const pkiDialog = pkiOpen && (listReady || pkiShown) && (
    <PkiSetupWizard cas={cas} resume={pkiResume} onResume={(patch) => setPkiResume((r) => ({ ...r, ...patch }))}
      canImport={canImport} onClose={closePki}
      onFinish={(issuingId) => { setPkiResume({}); closePki(); if (issuingId != null) select(issuingId) }}
      onOpenFull={({ type, parentId } = {}) => { closePki(); openCreate({ type, parentId }) }}
      onOpenImport={() => { closePki(); setShowImportModal(true) }} />
  )

  const repairRunning = chainRepairRunning || !!chainRepair?.running
  const repairNeeded = chainNeedsAttention(chainRepair, crossFindings, repairRunning)
  const showRepair = !!chainRepair && (repairNeeded || repairOpen)

  let body
  if (loadError && !cas.length) {
    body = <LoadError id="cas" title={t('cas.loadFailed')} cause={<LoadCause error={loadError} />} onRetry={loadCAs}
      journal={canRead('audit') ? '/audit' : undefined} />
  } else if (loading && !loaded) {
    body = (
      <div className="scroll-view" id="view-scroll" aria-busy="true">
        <div className="ca-layout">
          <section className="panel ca-tree-panel" aria-labelledby="ca-tree-title">
            <header className="panel-heading"><div><h2 id="ca-tree-title">{t('cas.tree.title')}</h2><p>{t('cas.tree.hint')}</p></div></header>
            <div className="ca-tree-scroll"><SkeletonCards count={3} /></div>
          </section>
        </div>
      </div>
    )
  } else if (!cas.length) {
    body = (
      <div className="scroll-view" id="view-scroll">
        <div className="panel">
          <CAsEmpty onCreate={canWriteCAs ? () => openCreate() : undefined} onSetup={canSetupPki ? () => setPkiOpen(true) : undefined}
            setupReady={listReady} />
        </div>
      </div>
    )
  } else {
    body = (
      <div className="scroll-view" id="view-scroll">
        <div className="ca-layout">
          {viewMode === 'list' ? (
            <CAList cas={listed} allCAs={cas} resetKey={`${searchQuery}|${activeView}|${activeTag ?? '*'}`} selectedId={selectedId} onSelect={onSelect} onDownload={handleDownload} t={t}
              picked={picked} onPick={setPicked} batch={batch}
              empty={(
                <div className="empty">
                  <Icon name="search" /><h3>{t('cas.tree.noMatch')}</h3><p>{t('cas.tree.noMatchHint')}</p>
                  <button type="button" className="btn" data-action="reset-filters" onClick={resetFilters}>{t('cas.tree.reset')}</button>
                </div>
              )} />
          ) : (
            <HierarchyTree
              // A search, a tab or a tag opens the branches it kept; leaving it starts from the default folds
              key={searchQuery.trim() || activeView || activeTag !== null ? 'filtered' : 'browse'}
              forest={forest}
              query={searchQuery}
              filtered={!!activeView || activeTag !== null}
              crossLinks={crossLinks}
              selectedId={selectedId}
              onSelect={onSelect}
              onReset={resetFilters}
              total={cas.length}
              t={t}
            />
          )}
          {selected && (
            <CASide key={selected.id} asideRef={sideRef} ca={selected} cas={cas} forest={allForest} crossLinks={crossLinks} ocsp={ocsp}
                onDetach={detached?.available ? () => detached.open('ca', [selected.id]) : undefined}
                onPick={pick} onIssue={(ca) => setIssueCA(ca)} onCreated={select}
                onCleared={() => {
                  const next = new URLSearchParams(window.location.search)
                  next.delete('authority')
                  setSearchParams(next, { replace: true })
                  loadCAs()
                }} />
          )}
        </div>
      </div>
    )
  }

  return (
    <Zone testId="cas-page" after={(
      <>
        {pageMenu && (
          <AtelierDialog title={t('cas.pageActions')} size="narrow" onClose={() => setPageMenu(false)} testId="cas-page-menu">
            <div className="columns-list">
              <button type="button" className="btn" onClick={() => { setPageMenu(false); setHelpOpen(true) }}><Icon name="help" />{t('cas.help.title')}</button>
              {canImport && (
                <button type="button" className="btn" data-write="" onClick={() => { setPageMenu(false); setShowImportModal(true) }}><Icon name="upload" />{t('common.import')}</button>
              )}
              {canSetupPki && (
                <button type="button" className="btn" data-write="" data-action="setup-pki" disabled={!listReady || undefined}
                  onClick={() => { setPageMenu(false); setPkiOpen(true) }}><Icon name="layers" />{t('cas.pkiWizard.open')}</button>
              )}
              {chainRepair && (
                <button type="button" className="btn" onClick={() => { setPageMenu(false); setRepairOpen(true) }}><Icon name="link" />{t('dashboard.chainRepair')}</button>
              )}
            </div>
          </AtelierDialog>
        )}
        {bulk.dialogs}
        {helpOpen && (
          <AtelierDialog title={t('cas.help.title')} size="narrow" onClose={() => setHelpOpen(false)} testId="cas-help">
            <p className="event-detail">{t('cas.help.text')}</p>
            <div className="modal-actions"><button type="button" className="btn primary" onClick={() => setHelpOpen(false)}>{t('common.close')}</button></div>
          </AtelierDialog>
        )}
      </>
    )}>
      <PageHead
        title={t('common.cas')}
        total={loaded && !loadError ? t('cas.total', { count: cas.length }) : ''}
        intent={t('cas.intent')}
        actions={(
          <>
            {chainRepair && !repairNeeded && (
              <Btn tone="quiet" icon="link" aria-expanded={repairOpen} onClick={() => setRepairOpen((v) => !v)}>{t('dashboard.chainRepair')}</Btn>
            )}
            <Btn icon="help" data-action="ca-help" onClick={() => setHelpOpen(true)}>{t('cas.help.title')}</Btn>
            {isMobile && (
              <IconBtn icon="more" quiet label={t('cas.pageActions')} id="ca-page-menu" aria-haspopup="dialog" onClick={() => setPageMenu(true)} />
            )}
            {canWriteCAs && (
              <>
                {canImport && <Btn tone="quiet" icon="upload" write data-action="import" onClick={() => setShowImportModal(true)}>{t('common.import')}</Btn>}
                {canSetupPki && (
                  <Btn icon="layers" write data-action="setup-pki" disabled={!listReady || undefined} onClick={() => setPkiOpen(true)}>{t('cas.pkiWizard.open')}</Btn>
                )}
                <Btn tone="primary" icon="plus" data-action="create-ca" onClick={() => openCreate()}>{t('common.createCA')}</Btn>
              </>
            )}
          </>
        )}
      />
      {showRepair && (
        <ChainRepairBar data={chainRepair} running={repairRunning} onRun={runChainRepair} canRunRepair={canWriteCAs} t={t} locale={i18n?.language}
          findings={crossFindings} canConvert={canWriteCAs && canDelete('cas')} canRestore={canWriteCAs}
          onConvert={handleConvertToCross} onRestore={(finding, caId) => setRestoreFinding({ ...finding, caId })}
          caName={(id) => nameOfCA(cas.find((c) => c.id === id)) || `#${id}`} />
      )}
      {cas.length > 0 && (
        <>
          <Toolbar>
            <SearchField id="ca-search" name="caSearch" label={t('cas.searchLabel')} placeholder={t('cas.searchPlaceholder')}
              value={searchQuery} onChange={setSearchQuery} />
            <FilterChips views={views} active={activeView} onChange={setView} label={t('cas.viewsLabel')} />
            <CATagFilter id="ca-tag-filter" label={t('cas.tag.filter')} allLabel={t('cas.tag.all')} tags={tags} value={activeTag} onChange={setTag} />
            <div className="segmented" role="group" aria-label={t('cas.viewMode')}>
              {VIEW_MODES.map((mode) => (
                <button key={mode} type="button" aria-pressed={viewMode === mode} data-view-mode={mode} onClick={() => setViewMode(mode)}>
                  {t(mode === 'tree' ? 'cas.hierarchy' : 'cas.listMode')}
                </button>
              ))}
            </div>
          </Toolbar>
        </>
      )}
      {body}

      {pkiDialog}
      <CreateCAModal
        key={createSeed.n}
        initialType={createSeed.type}
        initialParentId={createSeed.parentId}
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        cas={cas}
        onSuccess={(created) => {
          loadCAs()
          if (created?.id) select(created.id)
        }}
      />
      <SmartImportModal
        isOpen={showImportModal}
        onClose={() => setShowImportModal(false)}
        onImportComplete={(result) => {
          setShowImportModal(false)
          loadCAs()
          const sole = soleImported(result)
          if (sole?.type === 'ca') select(sole.id)
          else if (sole) openEntity(sole.type, sole.id)
        }}
      />
      <RestorePrimaryModal
        open={!!restoreFinding}
        onClose={() => setRestoreFinding(null)}
        ca={restoreFinding ? cas.find((c) => c.id === restoreFinding.caId) : null}
        onDone={loadCAs}
      />
      <ManageTemplatePinsModal open={showPinsModal} onOpenChange={setShowPinsModal} ca={pinsModalCA} t={t} />
      <IssueCertificateDialog
        open={!!issueCA}
        onOpenChange={(open) => { if (!open) setIssueCA(null) }}
        cas={cas}
        casListed={loaded}
        initialData={issueCA ? { ca_id: issueCA.id } : null}
        onMutate={muteToasts}
        onIssued={() => loadCAs()}
        onOpen={(issued) => { if (issued?.id) openEntity('certificate', issued.id) }}
      />
    </Zone>
  )
}
