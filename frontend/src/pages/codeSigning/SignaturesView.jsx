/**
 * The journal of the signatures, newest first, paged and filtered by the server. The filters live in the address,
 * so a profile, a certificate or a colleague leads straight to what was signed; the digest of a file comes first.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router'
import { AppliedFilters, Btn, EmptyBlock, FilterSelect, IconBtn, ListView, LoadCause, LoadError, NoMatch, Pill, SearchField, Toolbar, ToolsDivider } from '../../components/atelier'
import { useDockSelection } from '../../components/atelier/useDockParam'
import { MAYBE, certificateName } from '../../lib/codeSigning'
import { formatSerialNumberHex } from '../../lib/utils'
import { codeSigningService } from '../../services'
import { dateOf, dateTimeOf } from '../admin/adminDates'
import { SlotDock } from '../protocols/dockSlot'
import { SignatureDock } from './SignatureDock'
import { FiltersDialog, SignaturesExport } from './SignaturesDialogs'

const FILTERS = ['digest', 'profile', 'state', 'key', 'certificate', 'since', 'until']
const HEX = /^[0-9a-f:\s]{1,191}$/i
const TYPING_MS = 300

const readSignature = (id) => codeSigningService.getSignature(id).then((answer) => answer?.data)

const signatureState = (s, t) => (s.state === MAYBE
  ? { tone: 'warn', label: t('codeSigning.pending') } : { tone: 'good', label: t('codeSigning.signed') })

export default function SignaturesView({ profiles }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const [params, setParams] = useSearchParams()
  const [rows, setRows] = useState([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [failure, setFailure] = useState(null)
  const [page, setPage] = useState(1)
  const [perPage, setPerPage] = useState(25)
  const [dialog, setDialog] = useState(null)
  const chosen = Object.fromEntries(FILTERS.map((f) => [f, params.get(f) || '']).filter(([, v]) => v))
  const mark = JSON.stringify(chosen)
  const [marked, setMarked] = useState(mark)
  if (marked !== mark) { setMarked(mark); setPage(1) }
  const narrowed = mark !== '{}'
  const sel = useDockSelection(rows, { ready: !loading, load: readSignature })

  const change = useCallback((patch) => setParams((current) => {
    const next = new URLSearchParams(current)
    for (const [k, v] of Object.entries(patch)) { if (v) next.set(k, v); else next.delete(k) }
    next.delete('item')
    return next
  }, { replace: true }), [setParams])
  const clear = () => change(Object.fromEntries(FILTERS.map((f) => [f, ''])))

  // The digest is asked once its typing pauses; an address changed elsewhere fills the field
  const digest = chosen.digest || ''
  const [typed, setTyped] = useState(digest)
  const [from, setFrom] = useState(digest)
  if (from !== digest) { setFrom(digest); setTyped(digest) }
  useEffect(() => {
    if (typed.trim() === digest) return undefined
    const timer = setTimeout(() => change({ digest: typed.trim() }), TYPING_MS)
    return () => clearTimeout(timer)
  }, [typed, digest, change])
  const notHex = !!digest && !HEX.test(digest)

  const turn = useRef(0)
  const load = useCallback(async () => {
    const mine = ++turn.current
    const filters = JSON.parse(mark)
    if (notHex) { setRows([]); setTotal(0); setFailure(null); setLoading(false); return }
    try {
      const { data, meta } = await codeSigningService.getSignatures({ ...filters, page, per_page: perPage })
      if (mine !== turn.current) return
      const count = meta?.total ?? (data || []).length
      setRows(data || [])
      setTotal(count)
      setFailure(null)
    } catch (error) {
      if (mine === turn.current) setFailure(error)
    } finally {
      if (mine === turn.current) setLoading(false)
    }
  }, [mark, notHex, page, perPage])
  useEffect(() => { load() }, [load])
  const exportLoader = useCallback((paging) => codeSigningService.getSignatures({ ...JSON.parse(mark), ...paging }), [mark])

  const pill = (s) => { const { tone, label } = signatureState(s, t); return <Pill tone={tone} label={label} /> }
  const byRefid = new Map(profiles.map((p) => [p.certificate_refid, p]))
  const certificate = (s) => (byRefid.has(s.certificate_refid) ? certificateName(byRefid.get(s.certificate_refid)) : formatSerialNumberHex(s.certificate_serial) || '—')
  const title = (s) => s.file_name || t('codeSigning.unnamedFile')
  // A deleted profile keeps its name in the journal: the one filtered on stays a choice
  const names = [...new Set([...profiles.map((p) => p.name), chosen.profile].filter(Boolean))]
  const pages = Math.max(1, Math.ceil(total / perPage))
  const start = total ? (page - 1) * perPage + 1 : 0
  const dates = { since: chosen.since && dateOf(chosen.since, locale), until: chosen.until && dateOf(chosen.until, locale) }
  const chips = ['key', 'certificate', 'since', 'until'].filter((f) => chosen[f]).map((f) => ({
    key: f, label: t('table.filterChip', { label: t(`codeSigning.filters.${f}`), value: dates[f] || chosen[f] }), onRemove: () => change({ [f]: '' }),
  }))

  return (
    <>
      <ListView label={t('codeSigning.signatures')} caption={t('codeSigning.signaturesCaption')} icon="file" nameLabel={t('codeSigning.declaredFile')} rows={rows} loading={loading}
        blank={!loading && !failure && !narrowed && !total}
        error={failure && <LoadError id="code-signatures" title={t('codeSigning.loadSignaturesFailed')} cause={<LoadCause error={failure} />} onRetry={load} />}
        toolbar={<>
          <Toolbar>
            <SearchField id="code-signing-digest" name="digest" label={t('codeSigning.searchDigest')} placeholder={t('codeSigning.searchDigest')} value={typed} onChange={setTyped} />
            <FilterSelect id="code-signing-profile" label={t('codeSigning.profile')} value={chosen.profile || ''} onChange={(v) => change({ profile: v })}
              options={[{ value: '', label: t('codeSigning.allProfiles') }, ...names.map((n) => ({ value: n, label: n }))]} />
            <FilterSelect id="code-signing-state" label={t('atelier.state')} value={chosen.state || ''} onChange={(v) => change({ state: v })}
              options={[{ value: '', label: t('codeSigning.allStates') }, { value: 'signed', label: t('codeSigning.signed') }, { value: MAYBE, label: t('codeSigning.pending') }]} />
            <Btn icon="filter" id="code-signing-filters" onClick={() => setDialog('filters')}>{t('common.filters')}</Btn>
            <ToolsDivider />
            <IconBtn icon="download" id="code-signing-export" label={t('table.exportData')} disabled={!total || undefined} onClick={() => setDialog('export')} />
            <IconBtn icon="refresh" label={t('common.refresh')} onClick={load} />
          </Toolbar>
          <AppliedFilters chips={chips} />
        </>}
        title={title} status={pill} openedId={sel.selected?.id} onOpen={sel.select}
        columns={[
          { id: 'date', label: t('codeSigning.date'), cell: (s) => dateTimeOf(s.requested_at, locale), kind: 'fit', priority: 2 },
          { id: 'digest', label: t('codeSigning.digest'), cell: (s) => <span className="mono">{s.digest.slice(0, 16)}…</span>, title: (s) => s.digest, kind: 'fit', priority: 3, labelled: true },
          { id: 'profile', label: t('codeSigning.profile'), cell: (s) => s.profile_name, title: (s) => s.profile_name, kind: 'text', priority: 2 },
          { id: 'key', label: t('codeSigning.key'), cell: (s) => s.key_name || s.key_prefix || '—', title: (s) => s.key_name, kind: 'text', priority: 3 },
          { id: 'certificate', label: t('common.certificate'), cell: certificate, title: certificate, kind: 'text', priority: 4 },
          { id: 'timestamp', label: t('codeSigning.timestamp'), cell: (s) => t(s.timestamp_time ? 'common.yes' : 'common.no'), kind: 'fit', priority: 4, labelled: true },
          { status: true },
        ]}
        empty={narrowed
          ? <NoMatch title={t(digest ? 'codeSigning.noDigest' : 'table.noResults')} text={t(digest ? 'codeSigning.digestHint' : 'table.adjustFilters')} resetLabel={t('table.clearFilters')} onReset={clear} />
          : <EmptyBlock id="code-signatures" icon="file" title={t('codeSigning.noSignature')} text={t('codeSigning.noSignatureText')} />}
        footer={{
          range: t('codeSigning.signaturesRange', { start, end: Math.min(page * perPage, total), count: total }),
          pagination: { page, pages, perPage, onPage: setPage, onPerPage: (n) => { setPerPage(n); setPage(1) }, jump: pages > 5 },
        }} />
      <SlotDock>{sel.selected && <SignatureDock signature={sel.selected} profile={byRefid.get(sel.selected.certificate_refid)} title={title(sel.selected)} badge={pill(sel.selected)}
        known={profiles.some((p) => p.id === sel.selected.profile_id)} onClose={() => sel.select(null)} />}</SlotDock>
      {dialog === 'filters' && <FiltersDialog chosen={chosen} onChange={change} onClear={clear} narrowed={narrowed} onClose={() => setDialog(null)} />}
      {dialog === 'export' && <SignaturesExport total={total} loader={exportLoader} onClose={() => setDialog(null)} />}
    </>
  )
}
