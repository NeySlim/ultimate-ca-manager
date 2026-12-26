/**
 * CRL / OCSP: whether the responder answers, then the authorities with their CRL, the nearest update first;
 * an authority opens on its publication, its responder and the addresses its certificates carry.
 */
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Zone, IconBtn, PageHead, Toolbar, SearchField, FilterChips, ListView, LoadError, LoadCause, NoMatch, useClientList, useSortParam,
} from '../components/atelier'
import { asId, useDockParam } from '../components/atelier/useDockParam'
import { SetupEmptyBlock } from '../components/shell/SetupEmptyBlock'
import { useNotification } from '../contexts'
import { usePermission } from '../hooks'
import { useLinkedId } from '../hooks/useLinkedId'
import { lazyWithRetry } from '../navigation/pages'
import { casService, crlService } from '../services'
import { dateTimeOf } from './admin/adminDates'
import CrlPill from './crlocsp/CrlPill'
import { STATE_ORDER, crlRows, nameOf, ocspText } from './crlocsp/crlRows'
import { ProtocolStatus, ProtocolStatusWaiting } from './protocols/ProtocolStatus'
import { crlState } from './protocols/protocolStates'
import { titleKey } from '../navigation/registry'

const CrlDock = lazyWithRetry(() => import('./crlocsp/CrlDock'))

const SECTIONS = ['overview', 'publication', 'ocsp', 'distribution']
const NEXT_FIRST = { key: 'next', asc: true }
const SORT_KEYS = ['name', 'number', 'published', 'next', 'ocsp', 'state']
const NONE = []

export default function CRLOCSPPage() {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const { showError, showInfo } = useNotification()
  const { canWrite, hasPermission } = usePermission()
  const [{ loading, error, cas, crls, responder, stats }, setData] = useState({ loading: true, error: null, cas: NONE, crls: NONE, responder: {}, stats: {} })
  const [query, setQuery] = useState('')
  const [state, setState] = useState('')
  // The open authority and its section live in the URL (`item`, `section`); the work queue's ?ca= opens it too
  const dock = useDockParam({ sections: SECTIONS, aliases: ['ca'] })
  const openId = dock.item == null ? null : asId(dock.item)

  const load = useCallback(async () => {
    try {
      const [list, published, status, figures] = await Promise.all([casService.getAll(), crlService.getAll(), crlService.getOcspStatus(), crlService.getOcspStats()])
      setData({ loading: false, error: null, cas: list.data || NONE, crls: published.data || NONE, responder: status.data || {}, stats: figures.data || {} })
    } catch (e) {
      setData((d) => ({ ...d, loading: false, error: e }))
      showError(e.message || t('messages.errors.loadFailed.crl'))
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  // At the opening, and when an authority changes elsewhere
  useEffect(() => {
    load()
    const handler = (e) => { if (e.detail?.type === 'ca') load() }
    window.addEventListener('ucm:data-changed', handler)
    return () => window.removeEventListener('ucm:data-changed', handler)
  }, [load])
  const patchCa = (id, now) => setData((d) => ({ ...d, cas: d.cas.map((c) => (c.id === id ? { ...c, ...now } : c)) }))

  const rows = useMemo(() => crlRows(cas, crls), [cas, crls])
  const open = rows.find((r) => r.id === openId)
  // An authority the URL names that the list does not hold leaves it
  useEffect(() => {
    if (!loading && dock.item && !rows.some((r) => String(r.id) === dock.item)) dock.close()
  }, [loading, rows, dock.item]) // eslint-disable-line react-hooks/exhaustive-deps
  // /crl-ocsp?ca=N (a CRL to publish, from the work queue) opens that authority on its publication
  const linkedCa = useLinkedId('ca')
  const openedCa = useRef(null)
  useEffect(() => {
    if (!linkedCa || loading || openedCa.current === linkedCa) return
    openedCa.current = linkedCa
    const ca = rows.find((c) => String(c.id) === linkedCa)
    if (ca) dock.open(ca.id, { section: 'publication' })
    else showInfo(t('overview.link.gone', { id: linkedCa }))
  }, [linkedCa, loading, rows]) // eslint-disable-line react-hooks/exhaustive-deps

  const q = query.trim().toLowerCase()
  const found = rows.filter((r) => (!q || [r.descr, r.name, r.common_name].some((v) => String(v || '').toLowerCase().includes(q))) && (!state || crlState(r) === state))
  const list = useClientList(found, {
    resetKey: `${query}|${state}`,
    // The nearest next update first, kept in the address
    sortParam: useSortParam(NEXT_FIRST, SORT_KEYS),
    sorts: {
      name: nameOf, number: (r) => (r.has_crl ? r.crl_number : null), published: (r) => r.crl_updated && Date.parse(r.crl_updated),
      next: (r) => r.crl_next_update && Date.parse(r.crl_next_update), ocsp: (r) => (r.ocsp_enabled ? 0 : 1), state: (r) => STATE_ORDER.indexOf(crlState(r)),
    },
  })
  const chips = [{ id: '', label: t('common.all'), count: rows.length },
    ...STATE_ORDER.map((s) => ({ id: s, label: t(`crlOcsp.states.${s}`), count: rows.filter((r) => crlState(r) === s).length }))]
  const title = t(titleKey('crl-ocsp'))

  return (
    <Zone dock={open && (
      <Suspense fallback={null}>
        <CrlDock ca={open} section={dock.section} onSection={dock.setSection} onClose={dock.close} stats={stats} onPatch={patchCa} reload={load} />
      </Suspense>
    )}>
      <PageHead title={title} />
      {loading && <ProtocolStatusWaiting />}
      {!loading && !error && rows.length > 0 && (
        <ProtocolStatus label={t('crlOcsp.responder')} stateLabel={t('crlOcsp.responder')} enabled={!!responder.enabled}
          facts={[{ id: 'requests', label: t('crlOcsp.requestsAnswered'), value: String(stats.total_requests || 0) }]} />
      )}
      <ListView label={title} caption={t('crlOcsp.caption')} icon="crl" list={list} loading={loading} nameSort="name" blank={!loading && !error && !rows.length}
        toolbar={(
          <Toolbar>
            <SearchField id="crl-search" name="q" label={t('crlOcsp.search')} placeholder={t('crlOcsp.search')} value={query} onChange={setQuery} />
            <FilterChips views={chips} active={state} onChange={setState} label={t('crlOcsp.filterByState')} />
            <IconBtn icon="refresh" label={t('common.refresh')} onClick={load} />
          </Toolbar>
        )}
        title={nameOf} status={(r) => <CrlPill ca={r} />} openedId={openId} onOpen={(r) => dock.open(r.id)}
        columns={[
          // The number reads « n° 4 » in the list as in the panel
          { id: 'number', label: 'CRL', cell: (r) => (r.has_crl ? t('crlOcsp.numberOf', { number: r.crl_number }) : '—'), kind: 'fit', priority: 3, labelled: true, sort: 'number' },
          { id: 'published', label: t('crlOcsp.columns.published'), cell: (r) => dateTimeOf(r.crl_updated, locale) || '—', kind: 'fit', priority: 3, labelled: true, sort: 'published' },
          { id: 'next', label: t('crlOcsp.columns.nextUpdate'), labelFull: t('crlOcsp.nextUpdate'), cell: (r) => dateTimeOf(r.crl_next_update, locale) || '—', kind: 'fit', priority: 2, labelled: true, sort: 'next' },
          { id: 'ocsp', label: 'OCSP', cell: (r) => ocspText(t, r), kind: 'fit', priority: 3, labelled: true, sort: 'ocsp' },
          { status: true, sort: 'state' },
        ]}
        error={error && (
          <LoadError id="crl" journal={hasPermission('read:audit') ? '/audit' : undefined} title={t('messages.errors.loadFailed.crl')} onRetry={load}
            cause={<LoadCause error={{ status: error.status, request: error.status && 'GET /api/v2/crl', message: error.message }} />} />
        )}
        empty={rows.length ? (
          <NoMatch title={t('table.noResults')} text={t('table.adjustFilters')} resetLabel={t('table.clearFilters')} onReset={() => { setQuery(''); setState('') }} />
        ) : (
          <SetupEmptyBlock id="crl" icon="crl" title={t('crlOcsp.emptyTitle')} text={t('crlOcsp.emptyText')}
            action={canWrite('cas') ? { label: t('crlOcsp.createCa'), icon: 'plus', to: '/cas', primary: true } : undefined} />
        )}
        footer={{ range: t('crlOcsp.range', list.counts(rows.length)) }} />
    </Zone>
  )
}
