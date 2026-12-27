/**
 * The table of the mockup's tableView(), listView() and activity(): `.table-container` holding the
 * scrolling region and its table (caption, sortable headers, a checkbox per row, an entity button,
 * row actions and the opening chevron, skeleton rows, the empty block), or on a phone the mobile
 * records (`.mobile-list`), then the footer. `kind` names which of the mockup's tables it is:
 * 'certificates' (.cert-table), 'module' (.cert-table.module-table) or 'audit' (.audit-table).
 * A row or a record that opens does so from anywhere on it, its controls and a text selection aside;
 * a record keeps its chevron on screen (adjust.css).
 * The columns follow one contract and one layout (columnShare.js).
 */
import { useEffect, useLayoutEffect, useRef, useState, useId } from 'react'
import { useTranslation } from 'react-i18next'
import { useMobile } from '../../contexts/MobileContext'
import { Icon } from './Icon'
import { ActionMenu } from './ActionMenu'
import { FilterSelect } from './Toolbar'
import { SkeletonRows, SkeletonCards } from './Skeleton'
import { columnKind, checkColumns, layoutColumns, columnBounds, NAME_TEXT_FLOOR, RESIZE } from './columnShare'
import { FoldedColumns, ColumnsReset } from './foldedColumns'
import { useColumnWidths, cleanWidths } from './columnWidths'
import { ResetColumns, FoldedNote } from './TableFooter'

// `share`: one column takes the room left, the others their content's width within their bounds (columnShare.js)
const KINDS = {
  certificates: { table: 'cert-table', container: 'table-container', th: (c) => `col-${c.id}`, actionsBox: true, chevronQuiet: false, share: true },
  module: { table: 'cert-table module-table', container: 'table-container', th: (c) => (c.grow ? 'col-description' : ''), actionsBox: true, chevronQuiet: false, share: true },
  // The mockup's activity() sets the journal's bottom margin in a style attribute
  audit: { table: 'audit-table', container: 'table-container audit-container', th: () => '', actionsBox: false, chevronQuiet: true, style: { marginBottom: 20 } },
}
const SORT = { true: 'ascending', false: 'descending' }
const join = (...c) => c.filter(Boolean).join(' ') || undefined
// A click on these keeps its own meaning: a row opens from anywhere else (the name stays its keyboard button)
const OWN_CLICK = '.check-col, button, a, input, label, select, textarea, summary, [role="button"], [role="checkbox"], [contenteditable="true"]'
/** A click that ends a drag selecting text inside the row selects, it does not open. */
const selectingIn = (el) => {
  const sel = window.getSelection?.()
  return Boolean(sel && !sel.isCollapsed && sel.toString().trim() && (el.contains(sel.anchorNode) || el.contains(sel.focusNode)))
}

/** Free text, which may end in an ellipsis with its whole text in a title: the name and the text columns. */
const freeText = (col) => ['entity', 'text'].includes(columnKind(col))

/** The cell's class from its column: the entity, a growing description, other free text, a number, a tone. */
function cellClass(col, kind) {
  const nature = columnKind(col)
  if (nature === 'entity') return 'entity-cell'
  const tones = [].concat(col.tone || [])
  const text = KINDS[kind]?.share && !col.grow && nature === 'text' && 'text-cell'
  const num = nature === 'number' && 'num'
  if (col.grow && kind !== 'audit') return join('description-cell', ...tones)
  return join(text, num, ...tones) || (kind === 'module' ? '' : undefined)
}

const px = (v) => parseFloat(v) || 0

/**
 * The width a header's label asks for: its text and arrow, plus the side padding of the cell and of its sort button,
 * which fills the cell: the button's own box is the column's, not its label's.
 */
function headerWidth(th) {
  const cs = getComputedStyle(th)
  let pad = px(cs.paddingLeft) + px(cs.paddingRight)
  const button = th.querySelector(':scope > button')
  if (button) {
    const bs = getComputedStyle(button)
    pad += px(bs.paddingLeft) + px(bs.paddingRight)
    try {
      const range = document.createRange()
      range.selectNodeContents(button)
      return (range.getBoundingClientRect?.().width || 0) + pad
    } catch { return pad /* jsdom has no layout */ }
  }
  let w = 0
  for (const node of th.childNodes) {
    if (node.nodeType === 1 && node.matches('.col-sep, .col-resize')) continue
    try {
      const range = document.createRange()
      range.selectNode(node)
      w += range.getBoundingClientRect?.().width || 0
    } catch { /* jsdom has no layout */ }
  }
  return w + pad
}

/**
 * A name's floor: its marks beside it whole and NAME_TEXT_FLOOR of its own text, or the widest badge of a group
 * under it (.ca-badges, whose box spans the cell: its content counts, an empty group nothing), plus the cell's padding.
 * By word, the marks go under the name.
 */
function nameFloor(rows, index, byWord) {
  return Math.max(0, ...rows.map((tr) => {
    const td = tr.children[index]
    const line = td?.querySelector('.entity-line')
    if (!line) return 0
    let beside = 0
    let under = 0
    for (const el of line.children) {
      if (el.classList.contains('entity-name')) continue
      if (el.classList.contains('ca-badges')) under = Math.max(under, ...[...el.children].map((b) => b.offsetWidth))
      else if (byWord) under = Math.max(under, el.offsetWidth)
      else {
        const ms = getComputedStyle(el)
        beside += el.offsetWidth + px(ms.marginLeft) + px(ms.marginRight)
      }
    }
    const gap = px(getComputedStyle(line).columnGap) * [...line.children].filter((el) => !el.classList.contains('ca-badges')).slice(1).length
    const cs = getComputedStyle(td)
    return Math.max(byWord ? NAME_TEXT_FLOOR : beside + gap + NAME_TEXT_FLOOR, under) + px(cs.paddingLeft) + px(cs.paddingRight)
  }))
}

/**
 * The layout of the columns at any desktop width: a measuring render (every column at its natural width,
 * table.measuring), then the decision of layoutColumns (ceilings, the absorbing column, the folded ones, the widths
 * set by hand it holds), both before the browser paints. The region's width, the columns, the rows, the sort or the
 * language changing measure again; a width set by hand only decides again. Without measures (a journal) the widths
 * set by hand hold as they are.
 */
function useColumnLayout(scrollRef, columns, { lead, trail, rowsKey, sortKey, active, observe, fixed, lang }) {
  const [layout, setLayout] = useState(null)
  const [width, setWidth] = useState(0)
  const base = `${columns.map((c) => c.id).join(',')}|${rowsKey}|${width}|${sortKey ?? ''}|${lang ?? ''}`
  // A content that changes under the same key (a state, a cell resolved later) and overflows measures once more
  const [again, setAgain] = useState(null)
  const [, setGrown] = useState(0)
  // Every column folded and still no room (a short-lived date and a revoked chain beside the dock): the cells go on
  // several lines, by their parts (1), then by their words (2)
  const [lines, setLines] = useState({ base: null, level: 0 })
  const tight = lines.base === base ? lines.level : 0
  const key = `${base}${again === base ? '|again' : ''}${tight ? `|tight${tight}` : ''}`
  const measuring = active && layout?.key !== key
  useEffect(() => {
    const el = scrollRef.current
    if (!observe || !el || typeof ResizeObserver === 'undefined') return undefined
    const observer = new ResizeObserver(() => {
      setWidth(el.clientWidth)
      // The dock opening shrinks the region: the open row stays in view
      el.querySelector('tbody tr.opened')?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
    })
    observer.observe(el)
    // The table growing past its region without a render of the list renders it, to be checked below
    const table = el.querySelector('table')
    const grows = new ResizeObserver(() => { if (el.scrollWidth > el.clientWidth + 1) setGrown((n) => n + 1) })
    if (table) grows.observe(table)
    return () => { observer.disconnect(); grows.disconnect() }
  }, [observe, scrollRef])
  // Reads the region after each render; measures again at most once per key
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useLayoutEffect(() => {
    const el = scrollRef.current
    if (!active || measuring || again === base || !layout?.measures || !el) return
    if (el.scrollWidth > el.clientWidth + 1) setAgain(base)
  })
  useLayoutEffect(() => {
    if (!measuring) return
    const el = scrollRef.current
    const heads = [...(el?.querySelector('thead tr')?.children || [])]
    if (!el || !el.clientWidth || heads.length !== lead + columns.length + trail) {
      setLayout({ key, measures: null })
      return
    }
    const rows = [...el.querySelectorAll('tbody tr')].filter((tr) => tr.children.length === heads.length)
    const sides = [...heads.slice(0, lead), ...heads.slice(heads.length - trail)].reduce((s, th) => s + th.getBoundingClientRect().width, 0)
    const measures = {}
    columns.forEach((c, i) => {
      const th = heads[lead + i]
      measures[c.id] = {
        natural: th.getBoundingClientRect().width,
        header: headerWidth(th),
        floor: columnKind(c) === 'entity' ? nameFloor(rows, lead + i, tight > 1) : 0,
      }
    })
    const room = el.clientWidth - sides
    const wide = window.innerWidth >= 1800
    if (tight < 2 && !layoutColumns(columns, measures, room, { sortKey, wide }).fits) setLines({ base, level: tight + 1 })
    else setLayout({ key, measures, room, wide })
  }, [measuring, key]) // eslint-disable-line react-hooks/exhaustive-deps -- the key names everything the measure reads
  const shown = (ids) => Object.fromEntries(Object.entries(fixed).filter(([id]) => ids.includes(id)))
  // The widths set by hand give way only once the layout measured again finds no room for them
  const settled = !active || !layout?.measures || again === base
  if (measuring) return { measuring, tight, width, folded: [], caps: {}, held: {}, settled }
  if (!active || !layout?.measures) return { measuring, width, folded: [], caps: {}, held: shown(columns.map((c) => c.id)), settled }
  const out = layoutColumns(columns, layout.measures, layout.room, { sortKey, wide: layout.wide, fixed, tight: tight > 0 })
  // By word, the name keeps its floor and the room left spares the other cells a line
  const name = tight > 1 && columns.find((c) => columnKind(c) === 'entity')
  if (name && !out.fixed[name.id]) out.caps[name.id] = { max: columnBounds(name, layout.measures[name.id], { wide: layout.wide }).min }
  return { measuring, tight, width, folded: out.folded, caps: out.caps, held: out.fixed, widths: out.widths, absorber: out.absorber, measures: layout.measures, wide: layout.wide, settled }
}

/** The sign of a sortable column that is not the sorted one: two solid triangles in the label's colour. */
function SortIdle() {
  return (
    <svg className="icon sort-idle" viewBox="0 0 24 24" fill="currentColor" stroke="none" aria-hidden="true">
      <path d="M12 4l5 6H7zM12 20l-5-6h10z" />
    </svg>
  )
}

/** The direction of a sort: an arrow with its shaft, not a chevron, which reads as a menu. */
export function SortArrow({ asc }) {
  return (
    <svg className="icon sort-arrow" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={asc ? 'M12 19V5m-6 6 6-6 6 6' : 'M12 5v14m-6-6 6 6 6-6'} />
    </svg>
  )
}

const plainLabel = (col) => (typeof col.label === 'string' ? col.label : col.labelFull || col.id)
/** A column's name where there is room for it: its whole label, else its header's. */
const fullLabel = (col) => col.labelFull || plainLabel(col)
/** A data column shows its label: a column labelled for screen readers only is an action, without a separator. */
const labelled = (col) => typeof col.label === 'string' || Boolean(col.labelFull)

/**
 * @param {object} p
 * @param {'certificates'|'module'|'audit'} p.kind
 * @param {Array} p.columns  { id, label, labelFull?, kind?: 'entity'|'text'|'fit'|'number', grow?, priority?: 1-4, sort?, labelled?,
 *   cell(row), title?(row), icon?(row), extra?(row), tone?, skeleton?, resource? } — or the old flags (entity, fit, fold), translated
 * @param {Array} p.rows
 * @param {(row) => string} p.rowLabel  names a row in the labels of its checkbox, actions and chevron
 * @param {(row) => void} [p.onOpen]  the entity button, the chevron and a click anywhere else on the row open it; `rowOpens={false}` keeps the row inert
 * @param {{ selection: Set, onToggle(id), onTogglePage(on) }} [p.selection]
 * @param {(row) => Array<{icon,label,onClick,write,danger,main,disabled}>} [p.rowActions]  before the chevron, in the row's « … » menu; one at
 *   most is a named button, the `main` one: only where it is what the page is for, for it is repeated on every line
 * @param {{key, asc}} [p.sort]  with onSort the sortable headers are buttons; without it the sorted header only shows its arrow
 * @param {(row) => {description?, meta?: Array, status?, end?, note?}} [p.card]  the phone record
 * @param {boolean} [p.cardActions]  the phone record carries the row actions, for a list whose detail does not hold them
 */
export function DataTable({
  kind = 'certificates', scrollId, label, caption, columns: allColumns, rows = [], rowKey = (r) => r.id, rowLabel = (r) => String(r.id),
  onOpen, openLabel, openedId, rowOpens = true, selection, rowActions, sort, onSort, loading = false, skeletonRows = 12,
  empty, card, footer, actionsLabel, columnWidths, onColumnWidth, widthsKey, recordsId, cardActions = false,
}) {
  const { t, i18n } = useTranslation()
  const { isMobile } = useMobile()
  if (!import.meta.env.PROD) checkColumns(allColumns)
  const k = KINDS[kind] || KINDS.certificates
  const selected = selection?.selected || new Set()
  const locked = selected.size > 0
  const hasActions = Boolean(onOpen || rowActions)
  const pageAll = rows.length > 0 && rows.every((r) => selected.has(rowKey(r)))
  const pageSome = rows.some((r) => selected.has(rowKey(r)))
  const master = useRef(null)
  useEffect(() => { if (master.current) master.current.indeterminate = pageSome && !pageAll }, [pageSome, pageAll])
  const chevronLabel = (row) => (openLabel ? openLabel(row) : t('table.openRow', { name: rowLabel(row) }))
  const firstRead = loading && !rows.length
  const scrollRef = useRef(null)
  const cards = isMobile && card
  // The widths set by hand: the page's own (columnWidths, onColumnWidth), else kept here under the list's key;
  // a drag or the arrows show a draft, kept on release, Enter or leaving the handle. Never on a phone.
  const controlled = Boolean(onColumnWidth)
  const storeKey = controlled || cards ? null
    : widthsKey || `ucm-widths:${globalThis.location?.pathname || ''}:${scrollId || kind}:${allColumns.map((c) => c.id).join(',')}`
  const [ownWidths, setOwnWidth, clearOwnWidths] = useColumnWidths(storeKey)
  const widths = controlled ? cleanWidths(columnWidths) : ownWidths
  const [draft, setDraft] = useState(null)
  const live = draft ? { ...widths, [draft.id]: draft.w } : widths
  const liveKey = Object.entries(live).sort().join(';')
  const { measuring, tight, width: regionWidth, folded, caps, held: laid, widths: laidWidths, absorber: laidAbsorber, measures, wide, settled } = useColumnLayout(scrollRef, allColumns, {
    lead: selection ? 1 : 0, trail: hasActions ? 1 : 0, rowsKey: rows.map(rowKey).join(','), sortKey: sort?.key, active: Boolean(k.share && !cards),
    observe: !cards, fixed: live, lang: i18n?.language,
  })
  // A width set by hand never makes the region scroll sideways: past the room it is ignored for this render
  const [dropped, setDropped] = useState(null)
  const guard = `${regionWidth}|${liveKey}`
  const held = dropped === guard ? {} : laid
  // Reads the region after each render; sets once per guard key
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useLayoutEffect(() => {
    const el = scrollRef.current
    if (!el || measuring || !settled || dropped === guard || !Object.keys(laid).length) return
    if (el.scrollWidth > el.clientWidth + 1) setDropped(guard)
  })
  const columns = folded.length ? allColumns.filter((c) => !folded.includes(c.id)) : allColumns
  const foldedLabels = allColumns.filter((c) => folded.includes(c.id)).map(fullLabel)
  // The one column that takes the room left: the growing one, else the name, unless set by hand
  const absorber = laidAbsorber || (columns.find((c) => c.grow) || columns.find((c) => columnKind(c) === 'entity'))?.id
  const sortable = Boolean(onSort) && allColumns.some((c) => c.sort)
  const resetWidths = () => {
    setDraft(null)
    if (controlled) Object.keys(widths).forEach((id) => onColumnWidth(id, null))
    else clearOwnWidths()
    scrollRef.current?.focus()
  }
  const reset = !cards && Object.keys(widths).length ? resetWidths : null
  // Each handle's gestures by its column, so that the half of its zone in the next header starts the same drag
  const grips = useRef({})
  const resize = cards ? null : {
    draft: (id, w) => setDraft({ id, w }),
    commit: (id, w) => { setDraft(null); (controlled ? onColumnWidth : setOwnWidth)(id, w) },
    cancel: () => setDraft(null),
    grips: grips.current,
  }
  // The last data column draws no separator, nor do the columns of buttons after it
  const lastLabelled = columns.reduce((at, c, i) => (labelled(c) ? i : at), -1)
  const gripOf = (c) => (resize && c && c.resizable !== false && labelled(c) ? c.id : undefined)

  // A free-text cell stops at its ceiling or at the width set by hand, an ellipsis after it; any other column holds its content
  const cellStyle = (c) => {
    if (!freeText(c) || measuring) return undefined
    const max = [held[c.id], caps[c.id]?.max].filter(Boolean)
    const style = {}
    if (max.length) style.maxWidth = Math.min(...max)
    if (caps[c.id]?.min) style.minWidth = caps[c.id].min
    return max.length || style.minWidth ? style : undefined
  }
  const colSpan = columns.length + (selection ? 1 : 0) + (hasActions ? 1 : 0)

  // The open row stays in view after a sort or a fold
  const foldedKey = folded.join(',')
  useEffect(() => {
    scrollRef.current?.querySelector('tbody tr.opened')?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
  }, [openedId, sort?.key, sort?.asc, foldedKey])

  // Each change of the sort is said in words to a screen reader
  const [announce, setAnnounce] = useState('')
  const lastSort = useRef(sort)
  useEffect(() => {
    const before = lastSort.current
    lastSort.current = sort
    if (!sort || !before || (before.key === sort.key && before.asc === sort.asc)) return
    const col = allColumns.find((c) => c.sort === sort.key)
    if (col) setAnnounce(t('table.sortedBy', { column: fullLabel(col), order: t(sort.asc ? 'table.sortAscending' : 'table.sortDescending') }))
  }, [sort?.key, sort?.asc]) // eslint-disable-line react-hooks/exhaustive-deps

  const openButton = (row, col) => {
    const name = col.cell(row)
    if (col.resource) {
      return <button type="button" className="resource" data-open={rowKey(row)} disabled={locked || undefined} onClick={(e) => { e.stopPropagation(); onOpen?.(row) }}>{name}</button>
    }
    const label = <>{col.icon && <Icon name={col.icon(row)} />}<span className="entity-label" title={typeof name === 'string' ? name : undefined}>{name}</span></>
    // A list with nothing to open (a task, an archive) names its row without a button
    return (
      <span className="entity-line">
        {onOpen ? (
          <button type="button" className="entity-name" data-open={rowKey(row)} disabled={locked || undefined} onClick={(e) => { e.stopPropagation(); onOpen(row) }}>
            {label}
          </button>
        ) : <span className="entity-name">{label}</span>}
        {col.extra?.(row)}
      </span>
    )
  }

  const chevron = (row) => (
    <button type="button" className={k.chevronQuiet ? 'icon-btn quiet' : 'icon-btn'} data-open={rowKey(row)} aria-label={chevronLabel(row)}
      disabled={locked || undefined} onClick={(e) => { e.stopPropagation(); onOpen(row) }}>
      <Icon name="right" />
    </button>
  )
  const actionButtons = (row) => {
    const list = rowActions?.(row) || []
    if (!list.length) return null
    const named = list.find((a) => a.main)
    const menu = list.filter((a) => a !== named).map((a, i) => ({ ...a, id: a.id || i, onClick: () => a.onClick?.(row) }))
    return (
      <>
        {named && (
          <button type="button" className="btn-sm" aria-label={t('table.rowAction', { action: named.label, name: rowLabel(row) })}
            disabled={locked || named.disabled || undefined} data-write={named.write ? '' : undefined}
            onClick={(e) => { e.stopPropagation(); named.onClick?.(row) }}>
            {named.label}
          </button>
        )}
        <ActionMenu label={t('inspector.moreActions', { name: rowLabel(row) })} name={rowLabel(row)} items={menu} disabled={locked || undefined} />
      </>
    )
  }
  const sortables = allColumns.filter((c) => c.sort)

  return (
    <FoldedColumns.Provider value={foldedLabels.length ? foldedLabels : null}>
    <ColumnsReset.Provider value={reset}>
      {cards && sortable && (
        // On a phone the headers are gone: the same sort from a select and a button that reverses it
        <div className="toolbar mobile-sort">
          <FilterSelect id={scrollId ? `${scrollId}-sort` : undefined} label={t('table.sortBy')} value={sort?.key || ''} onChange={(v) => onSort(v)}
            options={[...(sort?.key ? [] : [{ value: '', label: t('table.sortBy') }]), ...sortables.map((c) => ({ value: c.sort, label: t('table.sortByColumn', { column: fullLabel(c) }) }))]} />
          <button type="button" className="icon-btn" data-action="reverse-sort" disabled={!sort?.key || undefined} onClick={() => onSort(sort.key)}
            aria-label={t(sort?.asc === false ? 'table.descendingReverse' : 'table.ascendingReverse')} title={t(sort?.asc === false ? 'table.descendingReverse' : 'table.ascendingReverse')}>
            <SortArrow asc={sort?.asc !== false} />
          </button>
        </div>
      )}
      <div className={k.container} style={k.style} aria-busy={firstRead || undefined}>
        <span className="sr-only" aria-live="polite">{announce}</span>
        {cards ? (
          <div className="mobile-list" id={recordsId}>
            {firstRead ? <SkeletonCards /> : rows.length ? rows.map((row) => (
              <MobileRecord key={rowKey(row)} row={row} id={rowKey(row)} name={rowLabel(row)} card={card(row) || {}} selection={selection}
                checked={selected.has(rowKey(row))} opened={kind === 'module' && openedId === rowKey(row)} locked={locked} onOpen={onOpen} chevronLabel={chevronLabel(row)}
                actions={cardActions && rowActions ? actionButtons(row) : null} />
            )) : empty}
          </div>
        ) : (
          <div className="table-scroll" ref={scrollRef} id={scrollId} role="region" tabIndex={0} aria-label={label}>
            <table className={join(k.table, measuring && 'measuring', tight > 0 && 'tight', tight > 1 && 'by-word')}>
              {(caption || sortable) && <caption className="sr-only">{[caption, sortable && t('table.sortHint')].filter(Boolean).join(' ')}</caption>}
              <thead>
                <tr>
                  {selection && (
                    <th scope="col" className="check-col">
                      <label className="check-hit">
                        <input ref={master} id="select-all" type="checkbox" aria-label={t('table.selectPage')} checked={pageAll}
                          onChange={() => selection.onTogglePage(!pageAll)} />
                      </label>
                    </th>
                  )}
                  {columns.map((c, i) => (
                    <HeaderCell key={c.id} col={c} sort={sort} onSort={onSort} last={i >= lastLabelled} lead={gripOf(columns[i - 1])}
                      className={join(k.th(c), (k.share ? c.id !== absorber : c.fit) && 'fit', columnKind(c) === 'number' && 'num')}
                      width={measuring ? undefined : held[c.id]} requested={live[c.id]} auto={laidWidths?.[c.id]} resize={resize}
                      bounds={columnBounds(c, measures?.[c.id], { wide, absorber: Boolean(c.grow) })} />
                  ))}
                  {hasActions && (
                    <th scope="col" className={kind === 'audit' || k.share ? 'fit' : undefined}>
                      <span className="sr-only">{actionsLabel || t('common.actions')}</span>
                      <GripLead id={gripOf(columns[columns.length - 1])} resize={resize} />
                    </th>
                  )}
                </tr>
              </thead>
              <tbody>
                {firstRead ? (
                  <SkeletonRows columns={columns} rows={skeletonRows} check={!!selection} actions={hasActions} />
                ) : rows.length ? rows.map((row) => {
                  const id = rowKey(row)
                  const checked = selected.has(id)
                  const opened = openedId === id
                  // While rows are ticked the names wait, and so does the row (the mockup)
                  const opens = rowOpens && onOpen && !locked
                  return (
                    <tr key={id} className={join(opened && 'opened', checked && 'checked', opens && 'opens')} aria-current={opened ? 'true' : undefined}
                      onClick={opens ? (e) => { if (!e.target.closest?.(OWN_CLICK) && !selectingIn(e.currentTarget)) onOpen(row) } : undefined}>
                      {selection && (
                        <td className="check-col">
                          <label className="check-hit">
                            <input type="checkbox" data-select={id} aria-label={t('table.selectRow', { name: rowLabel(row) })} checked={checked}
                              onChange={() => selection.onToggle(id)} />
                          </label>
                        </td>
                      )}
                      {columns.map((c) => {
                        const content = c.entity || c.kind === 'entity' || c.resource ? openButton(row, c) : c.cell(row)
                        // Free text that may end in an ellipsis names its whole text: the column's title, else the text itself
                        const tip = c.title ? c.title(row) : columnKind(c) === 'text' && typeof content === 'string' && content !== '—' ? content : undefined
                        return <td key={c.id} className={cellClass(c, kind)} title={tip || undefined} style={cellStyle(c)}>{content}</td>
                      })}
                      {hasActions && (
                        <td>
                          {k.actionsBox
                            ? <div className="table-actions">{actionButtons(row)}{onOpen && chevron(row)}</div>
                            : <>{actionButtons(row)}{onOpen && chevron(row)}</>}
                        </td>
                      )}
                    </tr>
                  )
                }) : (
                  <tr><td colSpan={colSpan}>{empty}</td></tr>
                )}
              </tbody>
            </table>
          </div>
        )}
        {/* A list without a footer gets one while it folds columns or a width is set */}
        {footer || ((reset || foldedLabels.length > 0) && <footer className="table-footer"><FoldedNote /><ResetColumns /></footer>)}
      </div>
    </ColumnsReset.Provider>
    </FoldedColumns.Provider>
  )
}

/**
 * A header: a sort button when the list sorts by it (aria-sort, an arrow for the sorted direction, both arrows
 * otherwise); without onSort the sorted column only shows its arrow. A separator before the next header, which is
 * the handle that sets the column's width: drag, double-click for the automatic width, or from the keyboard.
 */
/**
 * The half of a handle's zone that lies in the next header: 12 px at its left, on the margin of its label,
 * that starts the same drag and double-click as the handle; hidden from the keyboard and screen readers.
 */
function GripLead({ id, resize }) {
  if (!id || !resize) return null
  const grip = () => resize.grips[id]
  return (
    <span className="col-resize-lead" aria-hidden="true" onPointerDown={(e) => grip()?.down(e)}
      onClick={(e) => e.stopPropagation()} onDoubleClick={(e) => grip()?.reset(e)} />
  )
}

function HeaderCell({ col, className, sort, onSort, last, lead, width, requested, auto, bounds, resize }) {
  const { t } = useTranslation()
  const labelId = useId()
  const thRef = useRef(null)
  const sorted = Boolean(col.sort) && sort?.key === col.sort
  const button = Boolean(col.sort && onSort)
  // The checkbox and the actions are not data columns; a column labelled for screen readers only is an action
  const grip = Boolean(resize) && col.resizable !== false && (typeof col.label === 'string' || Boolean(col.labelFull))
  const [seen, setSeen] = useState(0)
  // The header's painted width, set only when it changes
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useLayoutEffect(() => {
    if (!grip) return
    const w = Math.round(thRef.current?.getBoundingClientRect().width || 0)
    if (w !== seen) setSeen(w)
  })
  const clamp = (w, b = bounds) => Math.round(Math.min(b.max, Math.max(b.min, w)))
  const now = requested ?? (seen || auto || bounds.min)
  const act = useRef(resize)
  act.current = resize
  const drag = useRef(null)
  const pending = useRef(null)
  const pendingFrom = useRef(null)
  const [dragging, setDragging] = useState(false)
  // The automatic width a gesture starts from: a drag or the arrows that end on it set nothing
  const autoWidth = requested === undefined ? Math.round(now) : null
  const keep = (w, from) => (w === from ? resize.cancel() : resize.commit(col.id, w))
  const down = (e) => {
    if (e.button !== undefined && e.button !== 0) return
    e.preventDefault()
    e.stopPropagation()
    drag.current = { x: e.clientX, w: now, bounds, moved: null, from: autoWidth }
    setDragging(true)
  }
  const reset = (e) => { e.stopPropagation(); pending.current = null; resize.commit(col.id, null) }
  if (grip) resize.grips[col.id] = { down, reset }
  useEffect(() => {
    if (!dragging) return undefined
    const move = (e) => {
      const d = drag.current
      d.moved = clamp(d.w + e.clientX - d.x, d.bounds)
      act.current.draft(col.id, d.moved)
    }
    const up = () => {
      setDragging(false)
      const d = drag.current
      if (d.moved !== null && d.moved !== d.from) act.current.commit(col.id, d.moved)
      else act.current.cancel()
    }
    const key = (e) => {
      if (e.key !== 'Escape') return
      e.preventDefault()
      e.stopPropagation()
      setDragging(false)
      act.current.cancel()
    }
    document.body.classList.add('col-resizing')
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    window.addEventListener('pointercancel', up)
    window.addEventListener('keydown', key, true)
    return () => {
      document.body.classList.remove('col-resizing')
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      window.removeEventListener('pointercancel', up)
      window.removeEventListener('keydown', key, true)
    }
  }, [dragging, col.id]) // eslint-disable-line react-hooks/exhaustive-deps -- the drag reads its start from a ref
  // Arrows by 16 px (Shift: 64), Home and End to the bounds; Enter or leaving keeps, Escape cancels, Delete goes automatic
  const keyDown = (e) => {
    const toward = { ArrowLeft: -1, ArrowRight: 1 }[e.key]
    const to = toward ? now + toward * (e.shiftKey ? RESIZE.bigStep : RESIZE.step) : { Home: bounds.min, End: bounds.max }[e.key]
    if (to !== undefined) {
      e.preventDefault()
      if (pending.current === null) pendingFrom.current = autoWidth
      pending.current = clamp(to)
      resize.draft(col.id, pending.current)
    } else if (e.key === 'Enter' && pending.current !== null) {
      e.preventDefault()
      keep(pending.current, pendingFrom.current)
      pending.current = null
    } else if (e.key === 'Escape' && pending.current !== null) {
      e.preventDefault()
      e.stopPropagation()
      pending.current = null
      resize.cancel()
    } else if (e.key === 'Delete') {
      e.preventDefault()
      pending.current = null
      resize.commit(col.id, null)
    }
  }
  const blur = () => {
    if (pending.current === null) return
    keep(pending.current, pendingFrom.current)
    pending.current = null
  }
  const arrow = sorted ? <SortArrow asc={sort.asc} /> : button ? <SortIdle /> : null
  // A number's arrow comes first, so that its label ends on the digits' right edge
  const content = columnKind(col) === 'number' ? <>{arrow}{col.label}</> : <>{col.label}{arrow}</>
  const full = col.labelFull ? { title: col.labelFull, 'aria-label': col.labelFull } : {}
  // The button says what a click does: sort by the column, or reverse the sort it shows
  const does = sorted
    ? t('table.sortedByReverse', { column: fullLabel(col), order: t(sort.asc ? 'table.sortAscending' : 'table.sortDescending') })
    : t('table.sortByColumn', { column: fullLabel(col) })
  // The header is named by its label alone, not by its handle's name too
  const named = !grip ? {} : button ? { 'aria-labelledby': labelId } : { 'aria-label': col.labelFull || col.label }
  return (
    <th ref={thRef} scope="col" className={className} aria-sort={button ? (sorted ? SORT[sort.asc] : 'none') : sorted ? SORT[sort.asc] : undefined}
      style={width ? { width, minWidth: width } : undefined} {...(button ? {} : full)} {...named}>
      {button ? <button type="button" id={grip ? labelId : undefined} data-sort={col.sort} onClick={() => onSort(col.sort)} {...full} title={does}>{content}</button> : content}
      {grip ? (
        <span className={join('col-resize', !last && 'col-sep', dragging && 'dragging')} role="separator" aria-orientation="vertical" tabIndex={0}
          aria-label={t('table.resizeColumn', { column: fullLabel(col) })} aria-valuenow={clamp(now)} aria-valuemin={bounds.min}
          aria-valuemax={bounds.max} title={t('atelier.resizeColumn')} onPointerDown={down} onKeyDown={keyDown} onBlur={blur}
          onDoubleClick={reset} />
      ) : !last && <span className="col-sep" aria-hidden="true" />}
      <GripLead id={lead} resize={resize} />
    </th>
  )
}

/**
 * The mockup's mobile record: the checkbox, the name, then the description, the facts and the
 * state (a module's open item is marked as a ticked one, as the mockup does). A record that opens carries its chevron at the right and opens from anywhere on it;
 * the checkbox only selects, and nothing opens while rows are ticked.
 */
export function MobileRecord({ row, id, name, card, selection, checked, opened, locked, onOpen, chevronLabel, actions }) {
  const { t } = useTranslation()
  const meta = (card.meta || []).filter((m) => m !== null && m !== undefined && m !== false && m !== '')
  return (
    <article className={join('mobile-record', onOpen && 'opens', (checked || opened) && 'checked')} data-open={id}
      onClick={onOpen ? (e) => { if (!locked && !e.target.closest?.('button, a, label, input')) onOpen(row) } : undefined}>
      <div className="row-top">
        {selection && (
          <label className="check-hit">
            <input type="checkbox" data-select={id} aria-label={t('table.selectRow', { name })} checked={checked} onChange={() => selection.onToggle(id)} />
          </label>
        )}
        {/* A record with nothing to open (a task, an archive) names itself without a button */}
        {onOpen
          ? <button type="button" className="entity-name" data-open={id} disabled={locked || undefined} onClick={() => onOpen(row)}>{card.title ?? name}</button>
          : <strong className="entity-name">{card.title ?? name}</strong>}
        {onOpen && (
          <button type="button" className="icon-btn quiet" data-open={id} aria-label={chevronLabel} disabled={locked || undefined} onClick={() => onOpen(row)}>
            <Icon name="right" />
          </button>
        )}
      </div>
      {card.description && <p className="row-description">{card.description}</p>}
      {(meta.length > 0 || card.note) && <div className="row-meta">{meta.map((m, i) => <span key={i}>{m}</span>)}{card.note}</div>}
      {(card.status || card.end || actions) && (
        <div className="row-status">
          {card.status}{card.end !== undefined && <span className="remaining">{card.end}</span>}
          {actions && <span className="row-actions">{actions}</span>}
        </div>
      )}
    </article>
  )
}

export default DataTable
