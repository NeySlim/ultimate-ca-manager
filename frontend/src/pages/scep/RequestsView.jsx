/** The enrollment requests, paged, searched, sorted and filtered by the server, with their approval. */
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router'
import {
  AtelierDialog, Btn, Dock, DockBody, EmptyBlock, Facts, FilterChips, Icon, IconBtn, ListView, NoMatch, Pill, SearchField, Section, Toolbar, useSortParam, PemFrame,
} from '../../components/atelier'
import { copyRow, fact } from '../../components/atelier/facts'
import { asId, useDockSelection } from '../../components/atelier/useDockParam'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks'
import { useLinkedId } from '../../hooks/useLinkedId'
import { reportFailure } from '../../lib/cabfReport'
import { stateLabel } from '../../lib/stateLabel'
import { scepService } from '../../services'
import { dateTimeOf } from '../admin/adminDates'
import { RequestNames } from '../approvals/RequestNames'
import { DecisionTerms, TermsRead } from '../approvals/RequestTerms'
import { TERMS_CHANGED_PROBLEM, useTermsRead } from '../approvals/useRequestTerms'
import { SlotDock } from '../protocols/dockSlot'
import { parseDN } from '../protocols/protocolStates'
import { useServiceActions } from '../protocols/useServiceActions'

const NONE = []
const NEWEST = { key: 'created_at', asc: false }
// The list is paged by the server, so sorted by it: its keys
const SORT_KEYS = ['subject', 'transaction_id', 'created_at', 'status']
const TONES = { pending: 'warn', approved: 'good', issued: 'good', rejected: 'bad' }

export default function RequestsView({ data, cas }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const { showSuccess, showError, showInfo, showConfirm } = useNotification()
  const { hasPermission } = usePermission()
  const [, setParams] = useSearchParams()
  const { stats, profiles } = data
  const [requests, setRequests] = useState(NONE)
  const [total, setTotal] = useState(0)
  const [reading, setReading] = useState(true)
  const [page, setPage] = useState(1)
  const [perPage, setPerPage] = useState(25)
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [rejecting, setRejecting] = useState(null)
  const [reason, setReason] = useState('')
  // The terms read of a request a policy holds, by its approval: it is not approved before they are
  const [termsRead, setTermsRead] = useState({})
  const [round, setRound] = useState(0)
  const { sort, onSort } = useSortParam(NEWEST, SORT_KEYS)
  // A sort read from the address (a click, Back, a shared link) goes back to page one
  const mark = `${sort.key}:${sort.asc}`
  const [marked, setMarked] = useState(mark)
  if (marked !== mark) { setMarked(mark); setPage(1) }

  // An answer older than the last request sent is dropped
  const seq = useRef(0)
  const load = useCallback(async () => {
    const mine = ++seq.current
    try {
      const res = await scepService.getRequests({
        page, per_page: perPage, sort_by: sort.key, sort_order: sort.asc ? 'asc' : 'desc', ...(search && { search }), ...(status && { status: [status] }),
      })
      if (mine !== seq.current) return
      setRequests(res.data || NONE)
      setTotal(res.meta?.total ?? (res.data || NONE).length)
    } catch (error) {
      if (mine === seq.current) showError(error.message || t('messages.errors.loadFailed.scep'))
    } finally {
      if (mine === seq.current) setReading(false)
    }
  }, [page, perPage, search, status, sort]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load() }, [load])
  const reload = () => { load(); data.reload() }
  const { run } = useServiceActions(reload)

  // A request off the page (a reload, a link) is read by id
  const loadOne = useCallback((id) => scepService.getRequest(asId(id)).then((res) => res?.data), [])
  const { selected: req, select, hold } = useDockSelection(requests, { ready: !reading, load: loadOne })
  const close = () => select(null)
  // ?request=N opens that request, even past the latest page
  const linkedId = useLinkedId('request')
  useEffect(() => {
    if (!linkedId) return undefined
    let live = true
    scepService.getRequest(linkedId).then((res) => {
      if (!live || !res?.data) return
      hold(res.data)
      setParams({ tab: 'requests', item: String(res.data.id) }, { replace: true })
      if (res.data.status !== 'pending') showInfo(t('overview.link.handled', { id: res.data.id, status: stateLabel(t, res.data.status) }))
    }).catch((error) => {
      if (!live) return
      if (error?.status === 404) showInfo(t('overview.link.gone', { id: linkedId }))
      else showError(error.message || t('messages.errors.loadFailed.scep'))
    })
    return () => { live = false }
  }, [linkedId]) // eslint-disable-line react-hooks/exhaustive-deps

  const nameOf = (r) => parseDN(r.subject).cn || t('scep.requestNumber', { id: r.id })
  const caName = (refid) => { const ca = cas?.find((c) => c.refid === refid); return ca?.descr || ca?.name || ca?.common_name || refid || '—' }
  const profileName = (r) => (r.profile_id ? profiles.find((p) => p.id === r.profile_id)?.name || t('scep.deletedProfile', { id: r.profile_id }) : t('scep.defaultProfile'))
  const pill = (r) => <Pill label={stateLabel(t, r.status)} tone={TONES[r.status] || 'muted'} />

  const approve = async () => {
    try {
      await scepService.approveRequest(req.id, held ? termsRead[held.id] : read.data?.terms?.digest)
      showSuccess(t('scep.requestApproved'))
      close()
      reload()
    } catch (error) {
      if (error?.data?.type === TERMS_CHANGED_PROBLEM) {
        setTermsRead({})
        setRound((n) => n + 1)
        read.again()
        showError(t('approvals.terms.changedMeanwhile'))
        return
      }
      // A refusal of the CA/Browser Forum mode lists its violations (#483)
      reportFailure(error, t('messages.errors.updateFailed.generic'), { showError, showConfirm }, t)
    }
  }
  const held = req?.status === 'pending' && req.held_by ? { id: req.held_by.approval_id, status: 'pending', request_type: 'scep_request' } : null
  // One no policy holds has its terms itself
  const read = useTermsRead(req?.status === 'pending' && !held ? req.id : null, () => scepService.getRequest(req.id))
  const unread = held ? (termsRead[held.id] ?? null) === null : read.status !== 'ready'
  const closeReject = () => { setRejecting(null); setReason('') }
  const reject = async () => {
    if (!await run(() => scepService.rejectRequest(rejecting.id, reason), 'scep.requestRejected', 'messages.errors.updateFailed.generic')) return
    closeReject()
    close()
  }

  // The rows wait for the profiles and authorities their cells name: the columns are measured on the first rows drawn
  const waiting = reading || data.loading || !cas
  const filtered = search || status
  const chips = [['', t('common.all'), stats.total], ['pending', t('common.pending'), stats.pending], ['approved', t('common.approved'), stats.approved], ['rejected', t('common.rejected'), stats.rejected]]
    .map(([id, label, count]) => ({ id, label, count: count ?? 0, warn: id === 'pending' && count > 0 }))
  return (
    <>
      <ListView label={t('scep.requests')} caption={t('scep.requestsCaption')} icon="globe" rows={waiting ? NONE : requests} loading={waiting}
        blank={!waiting && !total && !filtered}
        toolbar={(
          <Toolbar>
            <SearchField id="scep-request-search" name="q" label={t('scep.searchRequests')} placeholder={t('scep.searchRequests')} value={search}
              onChange={(v) => { setSearch(v); setPage(1) }} />
            <FilterChips views={chips} active={status} onChange={(v) => { setStatus(v); setPage(1) }} label={t('scep.filterByState')} />
            <IconBtn icon="refresh" label={t('common.refresh')} onClick={reload} />
          </Toolbar>
        )}
        title={nameOf} status={pill} openedId={req?.id} onOpen={select} nameSort="subject" sort={sort} onSort={onSort}
        columns={[
          // The name takes the room left; the transaction id, a long identifier, folds first with its whole value in its title
          { id: 'tx', label: t('scep.transactionId'), cell: (r) => <span className="mono">{r.transaction_id}</span>, kind: 'text', priority: 4,
            title: (r) => r.transaction_id || undefined, sort: 'transaction_id' },
          { id: 'profile', label: t('scep.columns.profile'), cell: profileName, kind: 'text', priority: 3, labelled: true },
          { id: 'ca', label: t('scep.columns.ca'), cell: (r) => caName(r.ca_refid), kind: 'text', priority: 3 },
          { id: 'created', label: t('scep.requested'), labelFull: t('table.fullRequested'), cell: (r) => dateTimeOf(r.created_at, locale) || '—', kind: 'fit', priority: 2, labelled: true, sort: 'created_at' },
          { status: true, sort: 'status' },
        ]}
        empty={filtered ? (
          <NoMatch title={t('table.noResults')} text={t('table.adjustFilters')} resetLabel={t('table.clearFilters')} onReset={() => { setSearch(''); setStatus(''); setPage(1) }} />
        ) : <EmptyBlock id="scep-requests" icon="globe" title={t('scep.noRequests')} text={t('scep.noRequestsDesc')} />}
        footer={{
          range: t('scep.requestRange', { start: total ? (page - 1) * perPage + 1 : 0, end: Math.min(page * perPage, total), count: total }),
          pagination: { page, pages: Math.max(1, Math.ceil(total / perPage)), perPage, onPage: setPage, onPerPage: (v) => { setPerPage(v); setPage(1) } },
        }} />
      <SlotDock>
        {req && (
          <Dock label={t('atelier.detailOf', { name: t('scep.requests') })} tabsLabel={t('atelier.openItem')} activeKey={req.id}
            tabs={[{ key: req.id, title: nameOf(req), icon: 'globe' }]} onClose={close}>
            <DockBody icon="globe" title={nameOf(req)} badge={pill(req)} section="request" onSection={() => {}}
              sectionsLabel={t('atelier.sectionsOf', { name: nameOf(req) })} sections={[['request', t('common.requestDetails')]]}
              actions={req.status === 'pending' && hasPermission('write:scep') && <>
                <Btn tone="primary" icon="check" id="scep-approve" disabled={unread || undefined} onClick={approve}>{t('scep.approve')}</Btn>
                <Btn tone="danger" icon="refuse" id="scep-reject" onClick={() => setRejecting(req)}>{t('scep.reject')}</Btn>
              </>}>
              <div className="module-detail">
                {held && <Section title={t('approvals.terms.title')}>
                  <DecisionTerms key={`${held.id}:${round}`} req={held}
                    onRead={(id, digest) => setTermsRead((all) => (all[id] === digest ? all : { ...all, [id]: digest }))} />
                </Section>}
                {!held && req.status === 'pending' && (
                  <Section title={t('approvals.terms.title')}>
                    <div data-testid="scep-terms"><TermsRead cn={parseDN(req.subject).cn} read={read} ca={caName(req.ca_refid)} /></div>
                  </Section>)}
                <Section title={t('common.requestDetails')}>
                  <Facts items={[
                    copyRow(t('scep.transactionId'), req.transaction_id, undefined, { long: true }),
                    { ...fact(t('common.subject'), req.subject), long: true },
                    req.renewal && [t('common.type'), t('approvals.requestType.renewal')],
                    [t('scep.columns.profile'), profileName(req)],
                    [t('scep.columns.ca'), caName(req.ca_refid)],
                    req.client_ip && [t('scep.clientIp'), req.client_ip],
                    req.held_by?.policy_name && [t('approvals.policy'), req.held_by.policy_name],
                    fact(t('common.created'), dateTimeOf(req.created_at, locale)),
                    // The server writes « auto » for an approval no one gave: said in words
                    req.approved_at && { label: t('scep.approvedAt'), value: dateTimeOf(req.approved_at, locale), sub: req.approved_by === 'auto' ? t('scep.approvedAuto') : req.approved_by || undefined },
                    req.rejection_reason && { label: t('scep.rejectionReason'), value: req.rejection_reason, long: true },
                  ]} />
                </Section>
                <RequestNames id={req.id} names={req.names} covered={req.held_by?.trigger_names} policy={req.held_by?.policy_name} />
                {req.csr_pem && <Section title={t('common.csrContent')}><PemFrame label={t('common.csrContent')}>{req.csr_pem}</PemFrame></Section>}
              </div>
            </DockBody>
          </Dock>
        )}
      </SlotDock>
      {rejecting && (
        <AtelierDialog size="narrow" title={t('scep.rejectRequest')} onClose={closeReject} returnTo="scep-reject">
          <div className="notice bad"><Icon name="warning" /><span>{t('scep.rejectEnrollment')} <span className="mono">{rejecting.subject || rejecting.transaction_id}</span></span></div>
          <div className="form-fields">
            <div className="field full">
              <label htmlFor="scep-reject-reason">{t('scep.rejectionReason')}</label>
              <textarea id="scep-reject-reason" rows={3} data-autofocus value={reason} placeholder={t('scep.rejectionPlaceholder')} onChange={(e) => setReason(e.target.value)} />
            </div>
          </div>
          <div className="modal-actions">
            <Btn onClick={closeReject}>{t('common.cancel')}</Btn>
            <Btn tone="danger" icon="refuse" id="scep-reject-confirm" onClick={reject}>{t('scep.rejectRequest')}</Btn>
          </div>
        </AtelierDialog>
      )}
    </>
  )
}
