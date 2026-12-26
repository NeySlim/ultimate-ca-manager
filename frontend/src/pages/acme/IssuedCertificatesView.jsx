/**
 * The certificates one side of ACME obtained (`source`: acme for the server, external for the client): their
 * page, filters and sort, asked of the server.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useDockSelection } from '../../components/atelier/useDockParam'
import { useSortParam } from '../../components/atelier'
import { useNotification } from '../../contexts'
import { acmeService } from '../../services'
import HistoryTab from './HistoryTab'

const LATEST = { key: 'created_at', asc: false }
const SORT_KEYS = ['common_name', 'source', 'valid_to', 'created_at', 'status']

export default function IssuedCertificatesView({ source, onTotal }) {
  const { t } = useTranslation()
  const { showError } = useNotification()
  const [rows, setRows] = useState([])
  const [total, setTotal] = useState(0)
  const [cas, setCas] = useState([])
  const [loading, setLoading] = useState(true)
  const [page, setPage] = useState(1)
  const [perPage, setPerPage] = useState(25)
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [ca, setCa] = useState('')
  const { sort, onSort } = useSortParam(LATEST, SORT_KEYS)
  // A sort read from the address (a click, Back, a shared link) goes back to page one, as a filter does
  const mark = `${sort.key}:${sort.asc}:${search}:${status}:${ca}`
  const [marked, setMarked] = useState(mark)
  if (marked !== mark) { setMarked(mark); setPage(1) }
  const sel = useDockSelection(rows, { ready: !loading })

  const paramsOf = useCallback((paging) => ({
    ...paging, source, ...(status && { status: [status] }), ...(ca && { ca }), ...(search && { search }),
    sort_by: sort.key, sort_order: sort.asc ? 'asc' : 'desc',
  }), [source, status, ca, search, sort])

  const seq = useRef(0)
  const load = useCallback(async () => {
    // An answer older than the last request sent is dropped
    const turn = ++seq.current
    try {
      const res = await acmeService.getHistory(paramsOf({ page, per_page: perPage }))
      if (turn !== seq.current) return
      const count = res.meta?.total ?? (res.data || []).length
      setRows(res.data || [])
      setTotal(count)
      setCas((res.meta?.cas || []).map((name) => ({ value: name, label: name })))
      // Unfiltered, the total is the view's: its tab says it
      if (!search && !status && !ca) onTotal?.(count)
    } catch (error) {
      if (turn === seq.current) showError(error.message || t('messages.errors.loadFailed.acme'))
    } finally {
      if (turn === seq.current) setLoading(false)
    }
  }, [paramsOf, page, perPage]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load() }, [load])

  // Every page as filtered and sorted on screen, for the export
  const exportLoader = useCallback((paging) => acmeService.getHistory(paramsOf(paging)), [paramsOf])

  return (
    <HistoryTab source={source} history={rows} total={total} loading={loading} page={page} perPage={perPage} onPageChange={setPage}
      onPerPageChange={(v) => { setPerPage(v); setPage(1) }} search={search} onSearchChange={setSearch} sort={sort} onSort={onSort}
      caOptions={cas} exportLoader={exportLoader} onRefresh={load} filterStatus={status} onFilterStatusChange={setStatus}
      filterCA={ca} onFilterCAChange={setCa} selectedCert={sel.selected} onSelectCert={sel.select} />
  )
}
