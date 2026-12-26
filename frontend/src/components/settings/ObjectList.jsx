/**
 * The objects a settings screen holds (webhooks, targets, connections): a search once the list is long, the
 * table, whose name opens the object's form, and the empty block. The sort is in the address under `scope`.
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { DataTable, NoMatch, SearchField, TableFooter, Toolbar, useClientList, useSortParam } from '../atelier'
import { cardFacts } from '../atelier/cardFacts'
import RowActions from './RowActions'

const BY_NAME = { key: 'name', asc: true }
// Under this many objects a search finds nothing the eye does not
const SEARCH_FROM = 6

/**
 * columns: those of DataTable between the name and the state, each with its `sort` read by `by(row)`;
 * status(row): the state's pills, sorted by `stateRank(row)`; words(row): what the search reads;
 * actions(row): { main, more } of RowActions; add: the buttons beside the search; empty: the block of a list that holds nothing.
 */
export default function ObjectList({ scope, icon, label, rows, loading, columns, status, stateRank, words, searchLabel, actions, add, onOpen, empty, sort: initial = BY_NAME, nameOf = (row) => row.name, rowLabel = nameOf }) {
  const { t } = useTranslation()
  const [search, setSearch] = useState('')
  const needle = search.trim().toLowerCase()
  const shown = needle ? rows.filter((row) => words(row).some((v) => String(v || '').toLowerCase().includes(needle))) : rows
  const sorts = { name: nameOf, state: stateRank, ...Object.fromEntries(columns.filter((c) => c.sort).map((c) => [c.sort, c.by])) }
  const sortParam = useSortParam(initial, Object.keys(sorts), { scope })
  const list = useClientList(shown, { sortParam, resetKey: needle, sorts })
  if (!loading && !rows.length) return empty

  const actionsOf = (row) => { const a = actions?.(row); return a ? <RowActions name={rowLabel(row)} {...a} /> : null }
  const cols = [
    { id: 'name', label: t('atelier.name'), kind: 'entity', priority: 1, sort: 'name', icon: () => icon, cell: nameOf },
    ...columns.map(({ by: _by, ...column }) => column),
    { id: 'status', label: t('atelier.state'), kind: 'fit', priority: 1, sort: 'state', cell: status },
    ...(actions ? [{ id: 'actions', label: <span className="sr-only">{t('common.actions')}</span>, kind: 'fit', priority: 1, resizable: false, cell: actionsOf }] : []),
  ]
  const card = (row) => ({ meta: cardFacts(cols.filter((c) => c.id !== 'actions'), row), status: status(row), end: actionsOf(row) })
  return (
    <section className="table-workspace module-workspace object-list" aria-label={label}>
      {(add || rows.length >= SEARCH_FROM) && (
        <Toolbar>
          {rows.length >= SEARCH_FROM && <SearchField id={`${scope}-search`} label={searchLabel} placeholder={searchLabel} value={search} onChange={setSearch} />}
          {add}
        </Toolbar>
      )}
      <DataTable kind="module" scrollId={`${scope}-scroll`} label={t('atelier.tableOf', { name: label })} columns={cols} rows={list.rows} rowLabel={rowLabel}
        sort={list.sort} onSort={list.onSort} onOpen={onOpen} openLabel={(row) => t('atelier.openDetail', { name: rowLabel(row) })} loading={loading} card={card}
        empty={<NoMatch title={t('common.noResults')} resetLabel={t('common.clear')} onReset={() => setSearch('')} />}
        footer={list.paged && <TableFooter range={t('table.range', { start: list.start, end: list.end, total: list.total })} pagination={list.pagination} />} />
    </section>
  )
}
