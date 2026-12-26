/**
 * The table of the Atelier lists (tableView, listView, activity): its kinds, sorting, selection
 * (page box, mixed state, names and actions waiting while rows are ticked), opening by the name,
 * the chevron or the row, row actions, skeleton rows, the empty block, the phone records and the
 * width of a column set by hand. Then the list section around it (TableView): columns, density.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'

const size = vi.hoisted(() => ({ isMobile: false }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k, p) => (p ? `${k} ${JSON.stringify(p)}` : k), i18n: { language: 'fr' } }),
}))
vi.mock('../../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: size.isMobile }) }))

import { DataTable } from '../DataTable'
import { TableView } from '../TableView'
import { TableFooter } from '../TableFooter'
import { ListView } from '../ListView'

const rows = [{ id: 1, name: 'vpn.example.com', ca: 'Services CA' }, { id: 2, name: 'api.example.com', ca: 'Services CA' }]
const columns = [
  { id: 'name', label: 'Nom commun', sort: 'name', entity: true, icon: () => 'cert', cell: (r) => r.name },
  { id: 'description', label: 'Description', grow: true, tone: 'muted', cell: () => 'desc', title: () => 'desc' },
  { id: 'ca', label: 'Émetteur', sort: 'ca', tone: 'muted', cell: (r) => r.ca },
]
const sel = (selected, extra = {}) => ({ selected: new Set(selected), onToggle: vi.fn(), onTogglePage: vi.fn(), ...extra })

beforeEach(() => { size.isMobile = false; localStorage.clear() })

describe('the table', () => {
  it('draws the mockup table of its kind', () => {
    const { container, rerender } = render(<DataTable kind="certificates" scrollId="cert-scroll" label="Tableau" caption="Cap" columns={columns} rows={rows} rowLabel={(r) => r.name} onOpen={() => {}} />)
    expect(container.querySelector('.table-container > #cert-scroll.table-scroll[role=region][tabindex="0"]')).toHaveAttribute('aria-label', 'Tableau')
    expect(container.querySelector('table.cert-table caption.sr-only')).toHaveTextContent('Cap')
    expect([...container.querySelectorAll('thead th')].map((th) => th.className)).toEqual(['col-name fit', 'col-description', 'col-ca fit', 'fit'])
    expect(container.querySelector('tbody td.entity-cell > .entity-line > button.entity-name')).toHaveTextContent('vpn.example.com')
    expect(container.querySelector('tbody td.description-cell.muted')).toHaveAttribute('title', 'desc')
    rerender(<DataTable kind="module" columns={columns} rows={rows} rowLabel={(r) => r.name} onOpen={() => {}} />)
    expect(container.querySelector('table')).toHaveClass('cert-table', 'module-table')
    expect([...container.querySelectorAll('thead th')].map((th) => th.className)).toEqual(['fit', 'col-description', 'fit', 'fit'])
    expect(container.querySelector('tbody td .table-actions > button.icon-btn:not(.quiet)')).not.toBeNull()
    rerender(<DataTable kind="audit" columns={columns.map((c) => (c.entity ? { ...c, entity: false, resource: true } : c))} rows={rows} rowLabel={(r) => r.name} onOpen={() => {}} />)
    expect(container.querySelector('.table-container')).toHaveClass('audit-container')
    expect(container.querySelector('.table-container').style.marginBottom).toBe('20px')
    expect(container.querySelector('tbody td > button.resource')).toHaveTextContent('vpn.example.com')
    expect(container.querySelector('tbody td > button.icon-btn.quiet')).not.toBeNull()
  })
  it('a name with nothing to open names the row without a button, its whole text in a title', () => {
    const { container } = render(<DataTable kind="module" columns={[{ ...columns[0], kind: 'entity', priority: 1, extra: () => <i className="mark" /> }]}
      rows={rows} rowLabel={(r) => r.name} />)
    const name = container.querySelector('tbody tr:first-child td.entity-cell > .entity-line > .entity-name')
    expect(name.tagName).toBe('SPAN')
    expect(name.querySelector('.entity-label')).toHaveAttribute('title', 'vpn.example.com')
    expect(container.querySelector('tbody .entity-line > i.mark')).not.toBeNull()
    expect(container.querySelector('tbody button')).toBeNull()
  })
  it('sorts by a column: aria-sort on every sortable header, the arrow on the sorted one, both arrows on the others', () => {
    const onSort = vi.fn()
    render(<DataTable columns={columns} rows={rows} sort={{ key: 'name', asc: false }} onSort={onSort} />)
    const headers = screen.getAllByRole('columnheader')
    expect(headers.map((h) => h.getAttribute('aria-sort'))).toEqual(['descending', null, 'none'])
    expect(within(headers[0]).getByRole('button').querySelector('svg:not(.sort-idle)')).not.toBeNull()
    expect(within(headers[2]).getByRole('button').querySelector('svg.sort-idle')).not.toBeNull()
    expect(within(headers[1]).queryByRole('button')).toBeNull()
    fireEvent.click(within(headers[2]).getByRole('button', { name: 'Émetteur' }))
    expect(onSort).toHaveBeenCalledWith('ca')
  })
  it('ticks rows and the page, the page box mixed while some are ticked', () => {
    const s = sel([2])
    const { container } = render(<DataTable columns={columns} rows={rows} rowLabel={(r) => r.name} selection={s} onOpen={() => {}} />)
    const page = screen.getByRole('checkbox', { name: 'table.selectPage' })
    expect(page.indeterminate).toBe(true)
    expect(page).not.toBeChecked()
    fireEvent.click(page)
    expect(s.onTogglePage).toHaveBeenCalledWith(true)
    fireEvent.click(screen.getByRole('checkbox', { name: 'table.selectRow {"name":"vpn.example.com"}' }))
    expect(s.onToggle).toHaveBeenCalledWith(1)
    expect(container.querySelectorAll('tbody tr')[1]).toHaveClass('checked')
  })
  it('holds the names, row actions and chevrons while rows are ticked', () => {
    const onOpen = vi.fn(); const act = vi.fn()
    const { rerender } = render(<DataTable columns={columns} rows={rows} rowLabel={(r) => r.name} selection={sel([1])} onOpen={onOpen}
      rowActions={() => [{ icon: 'download', label: 'Exporter', main: true, onClick: act }]} />)
    expect(screen.getByRole('button', { name: 'api.example.com' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'table.rowAction {"action":"Exporter","name":"api.example.com"}' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'table.openRow {"name":"api.example.com"}' })).toBeDisabled()
    rerender(<DataTable columns={columns} rows={rows} rowLabel={(r) => r.name} selection={sel([])} onOpen={onOpen}
      rowActions={() => [{ icon: 'download', label: 'Exporter', main: true, onClick: act }]} />)
    fireEvent.click(screen.getByRole('button', { name: 'api.example.com' }))
    fireEvent.click(screen.getByRole('button', { name: 'table.openRow {"name":"vpn.example.com"}' }))
    fireEvent.click(screen.getByRole('button', { name: 'table.rowAction {"action":"Exporter","name":"api.example.com"}' }))
    expect(onOpen.mock.calls.map(([r]) => r.id)).toEqual([2, 1])
    expect(act).toHaveBeenCalledWith(rows[1])
  })
  it('names at most one action on a row, the main one; the rest is in « … »', () => {
    const offer = (list) => {
      const { container, unmount } = render(<DataTable columns={columns} rows={rows.slice(0, 1)} rowLabel={(r) => r.name} rowActions={() => list} />)
      const named = [...container.querySelectorAll('tbody .btn-sm')].map((b) => b.textContent)
      const more = container.querySelector('tbody [aria-haspopup=menu]')
      if (more) fireEvent.click(more)
      const menu = screen.queryAllByRole('menuitem').map((b) => b.textContent)
      unmount()
      return [named, menu]
    }
    const read = { id: 'export', icon: 'download', label: 'Exporter' }
    const edit = { id: 'edit', icon: 'edit', label: 'Modifier', write: true }
    const del = { id: 'delete', icon: 'trash', label: 'Supprimer', write: true, danger: true }
    expect(offer([read])).toEqual([[], ['Exporter']])
    expect(offer([{ ...read, main: true }])).toEqual([['Exporter'], []])
    expect(offer([edit])).toEqual([[], ['Modifier']])
    expect(offer([del])).toEqual([[], ['Supprimer']])
    expect(offer([del, edit, read])).toEqual([[], ['Exporter', 'Modifier', 'Supprimer']])
    expect(offer([del, { ...edit, main: true }, read])).toEqual([['Modifier'], ['Exporter', 'Supprimer']])
    expect(offer([])).toEqual([[], []])
  })
  it('opens from anywhere on the row, never from its controls twice', () => {
    const onOpen = vi.fn()
    const { container } = render(<DataTable columns={columns} rows={rows} rowLabel={(r) => r.name} onOpen={onOpen} selection={sel([])} />)
    const first = container.querySelectorAll('tbody tr')[0]
    expect(first).toHaveClass('opens')
    fireEvent.click(first.querySelector('td.description-cell'))
    fireEvent.click(screen.getByRole('button', { name: 'api.example.com' }))
    expect(onOpen.mock.calls.map(([r]) => r.id)).toEqual([1, 2])
    // The checkbox and its cell only select
    fireEvent.click(first.querySelector('label.check-hit'))
    fireEvent.click(first.querySelector('input[type=checkbox]'))
    expect(onOpen).toHaveBeenCalledTimes(2)
  })
  it('opens nothing when the click ends a text selection inside the row', () => {
    const onOpen = vi.fn()
    const { container } = render(<DataTable columns={columns} rows={rows} rowLabel={(r) => r.name} onOpen={onOpen} />)
    const cell = container.querySelector('tbody tr td.description-cell')
    const range = document.createRange()
    range.selectNodeContents(cell)
    window.getSelection().removeAllRanges()
    window.getSelection().addRange(range)
    fireEvent.click(cell)
    expect(onOpen).not.toHaveBeenCalled()
    window.getSelection().removeAllRanges()
    fireEvent.click(cell)
    expect(onOpen).toHaveBeenCalledTimes(1)
  })
  it('opens nothing from a row while rows are ticked, and drops the pointer', () => {
    const onOpen = vi.fn()
    const { container } = render(<DataTable columns={columns} rows={rows} rowLabel={(r) => r.name} onOpen={onOpen} selection={sel([2])} />)
    const first = container.querySelectorAll('tbody tr')[0]
    expect(first).not.toHaveClass('opens')
    fireEvent.click(first.querySelector('td.description-cell'))
    expect(onOpen).not.toHaveBeenCalled()
  })
  it('a list that opens nothing has no clickable row', () => {
    const { container } = render(<DataTable columns={columns} rows={rows} rowLabel={(r) => r.name} />)
    expect(container.querySelector('tbody tr')).not.toHaveClass('opens')
  })
  it('marks the open row', () => {
    const { container } = render(<DataTable columns={columns} rows={rows} openedId={2} />)
    expect(container.querySelectorAll('tbody tr')[1]).toHaveClass('opened')
    expect(container.querySelectorAll('tbody tr')[0]).not.toHaveClass('opened')
  })
  it('draws at most twelve skeleton rows, the first announcing the read, then the empty block', () => {
    const { container, rerender } = render(<DataTable columns={[...columns.slice(0, 2), { id: 's', label: 'État', cell: () => '', skeleton: { width: '74px', kind: 'pill' } }]}
      rows={[]} loading skeletonRows={50} selection={sel([])} onOpen={() => {}} empty={<p>vide</p>} />)
    const sk = container.querySelectorAll('tbody tr.sk-row')
    expect(sk).toHaveLength(12)
    expect(sk[0]).not.toHaveAttribute('aria-hidden')
    expect(within(sk[0]).getByRole('status')).toHaveTextContent('table.loadingRows')
    expect(sk[1]).toHaveAttribute('aria-hidden', 'true')
    expect(sk[0].querySelector('.sk.sk-box')).not.toBeNull()
    expect(sk[0].querySelector('.sk.sk-pill').style.width).toBe('74px')
    expect(container.querySelector('.table-container')).toHaveAttribute('aria-busy', 'true')
    expect(screen.queryByText('vide')).toBeNull()
    rerender(<DataTable columns={columns} rows={[]} selection={sel([])} onOpen={() => {}} empty={<p>vide</p>} />)
    expect(screen.getByText('vide').closest('td')).toHaveAttribute('colspan', '5')
  })
  it('sets a column width by hand and puts it back on a double click', () => {
    const onWidth = vi.fn()
    const { container } = render(<DataTable columns={columns} rows={rows} columnWidths={{ ca: 180 }} onColumnWidth={onWidth} />)
    const th = container.querySelectorAll('thead th')[2]
    expect(th.style.width).toBe('180px')
    fireEvent.doubleClick(th.querySelector('.col-resize'))
    expect(onWidth).toHaveBeenCalledWith('ca', null)
  })
})

describe('the column handles', () => {
  const grip = (container, i) => container.querySelectorAll('thead th')[i].querySelector('[role=separator]')
  const head = (container, i) => container.querySelectorAll('thead th')[i]

  it('one handle per data column, on its separator, none on the checkbox nor the actions; named and bounded', () => {
    const { container } = render(<DataTable columns={columns} rows={rows} selection={sel([])} onOpen={() => {}} columnWidths={{ ca: 180 }} onColumnWidth={() => {}} />)
    const seps = screen.getAllByRole('separator')
    expect(seps).toHaveLength(3)
    expect(head(container, 0).querySelector('[role=separator]')).toBeNull()
    expect(head(container, 4).querySelector('[role=separator]')).toBeNull()
    const ca = grip(container, 3)
    expect(ca).toHaveAttribute('aria-label', 'table.resizeColumn {"column":"Émetteur"}')
    expect(ca).toHaveAttribute('aria-orientation', 'vertical')
    expect(ca).toHaveAttribute('tabindex', '0')
    expect(ca).toHaveAttribute('aria-valuenow', '180')
    expect(ca).toHaveAttribute('aria-valuemin', '64')
    expect(ca).toHaveAttribute('aria-valuemax', '640')
    // The separator drawn between two data headers is the handle; the last one draws none at rest
    expect(grip(container, 1)).toHaveClass('col-resize', 'col-sep')
    expect(ca).not.toHaveClass('col-sep')
    // A header is named by its label alone, not by its handle's name too, with or without a sort button
    expect(screen.getByRole('columnheader', { name: 'Émetteur' })).toBe(head(container, 3))
  })

  it('a sortable header is named by its button\'s label, its handle apart', () => {
    const { container } = render(<DataTable columns={columns} rows={rows} sort={{ key: 'name', asc: true }} onSort={() => {}} />)
    expect(screen.getByRole('columnheader', { name: 'Nom commun' })).toBe(head(container, 0))
    expect(screen.getByRole('separator', { name: 'table.resizeColumn {"column":"Nom commun"}' })).toBe(grip(container, 0))
  })

  it('drags with the pointer: the width follows, is kept on release, and a click without a move keeps nothing', () => {
    const onWidth = vi.fn()
    const { container } = render(<DataTable columns={columns} rows={rows} columnWidths={{ ca: 180 }} onColumnWidth={onWidth} />)
    fireEvent.pointerDown(grip(container, 2), { clientX: 100, button: 0 })
    fireEvent.pointerMove(window, { clientX: 160 })
    expect(head(container, 2).style.width).toBe('240px')
    expect(grip(container, 2)).toHaveClass('dragging')
    expect(onWidth).not.toHaveBeenCalled()
    fireEvent.pointerUp(window)
    expect(onWidth).toHaveBeenCalledWith('ca', 240)
    expect(grip(container, 2)).not.toHaveClass('dragging')
    // Bounded to 640, and Escape during a drag gives the width back
    fireEvent.pointerDown(grip(container, 2), { clientX: 100, button: 0 })
    fireEvent.pointerMove(window, { clientX: 2000 })
    expect(head(container, 2).style.width).toBe('640px')
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(head(container, 2).style.width).toBe('180px')
    fireEvent.pointerUp(window)
    onWidth.mockClear()
    fireEvent.pointerDown(grip(container, 2), { clientX: 100, button: 0 })
    fireEvent.pointerUp(window)
    expect(onWidth).not.toHaveBeenCalled()
  })

  it('the handle\'s zone straddles the line: its other half, in the next header, drags and resets the same column and never sorts', () => {
    const onWidth = vi.fn()
    const onSort = vi.fn()
    const { container } = render(<DataTable columns={columns} rows={rows} selection={sel([])} onOpen={() => {}} sort={{ key: 'name', asc: true }} onSort={onSort}
      columnWidths={{ ca: 180 }} onColumnWidth={onWidth} />)
    const lead = (i) => head(container, i).querySelector(':scope > .col-resize-lead')
    // None in the checkbox's header nor in the first data header; then one after each handle, the actions' header included
    expect([0, 1, 2, 3, 4].map((i) => Boolean(lead(i)))).toEqual([false, false, true, true, true])
    expect(lead(2)).toHaveAttribute('aria-hidden', 'true')
    expect(lead(2)).not.toHaveAttribute('tabindex')
    // Pressed right of the name's line, in the description's header: the description's sort is not touched, the name widens
    fireEvent.pointerDown(lead(2), { clientX: 100, button: 0 })
    fireEvent.pointerMove(window, { clientX: 400 })
    expect(head(container, 1).style.width).toBe('364px')
    expect(grip(container, 1)).toHaveClass('dragging')
    fireEvent.pointerUp(window)
    fireEvent.click(lead(2))
    expect(onWidth).toHaveBeenCalledWith('name', 364)
    expect(onSort).not.toHaveBeenCalled()
    // A double click there puts the column before it back to automatic
    fireEvent.doubleClick(lead(4))
    expect(onWidth).toHaveBeenLastCalledWith('ca', null)
  })

  it('a gesture that ends on the automatic width sets nothing: no width kept, no Réinitialiser les colonnes', () => {
    const onWidth = vi.fn()
    const { container } = render(<DataTable columns={columns} rows={rows} columnWidths={{}} onColumnWidth={onWidth} />)
    // A column at its narrowest pushed further left, by the pointer then by the keyboard
    fireEvent.pointerDown(grip(container, 2), { clientX: 100, button: 0 })
    fireEvent.pointerMove(window, { clientX: 40 })
    fireEvent.pointerUp(window)
    const g = grip(container, 2)
    fireEvent.keyDown(g, { key: 'ArrowLeft' })
    fireEvent.keyDown(g, { key: 'Enter' })
    fireEvent.keyDown(g, { key: 'Home' })
    fireEvent.blur(g)
    expect(onWidth).not.toHaveBeenCalled()
    expect(container.querySelector('[data-action=reset-columns]')).toBeNull()
    // A real change is kept
    fireEvent.keyDown(g, { key: 'ArrowRight' })
    fireEvent.keyDown(g, { key: 'Enter' })
    expect(onWidth).toHaveBeenCalledWith('ca', 80)
  })

  it('answers the keyboard: arrows by 16 px, Shift by 64, Escape cancels, Enter keeps, Delete goes back to automatic', () => {
    const onWidth = vi.fn()
    const { container } = render(<DataTable columns={columns} rows={rows} columnWidths={{ ca: 180 }} onColumnWidth={onWidth} />)
    const g = grip(container, 2)
    g.focus()
    fireEvent.keyDown(g, { key: 'ArrowRight' })
    expect(head(container, 2).style.width).toBe('196px')
    expect(g).toHaveAttribute('aria-valuenow', '196')
    fireEvent.keyDown(g, { key: 'ArrowRight', shiftKey: true })
    expect(head(container, 2).style.width).toBe('260px')
    fireEvent.keyDown(g, { key: 'Escape' })
    expect(head(container, 2).style.width).toBe('180px')
    expect(onWidth).not.toHaveBeenCalled()
    fireEvent.keyDown(g, { key: 'ArrowLeft' })
    fireEvent.keyDown(g, { key: 'Enter' })
    expect(onWidth).toHaveBeenLastCalledWith('ca', 164)
    fireEvent.keyDown(g, { key: 'ArrowLeft', shiftKey: true })
    fireEvent.keyDown(g, { key: 'ArrowLeft', shiftKey: true })
    fireEvent.keyDown(g, { key: 'ArrowLeft', shiftKey: true })
    expect(head(container, 2).style.width).toBe('64px')
    // Leaving the handle keeps what the arrows set
    fireEvent.blur(g)
    expect(onWidth).toHaveBeenLastCalledWith('ca', 64)
    fireEvent.keyDown(g, { key: 'Delete' })
    expect(onWidth).toHaveBeenLastCalledWith('ca', null)
  })

  it('keeps a list\'s widths in the browser under its key, and Réinitialiser les colonnes in its footer clears them', () => {
    const view = () => render(<DataTable columns={columns} rows={rows} label="Tableau" widthsKey="t-widths" footer={<TableFooter range="1–2 sur 2" />} />)
    const { container, unmount } = view()
    expect(screen.queryByRole('button', { name: 'table.resetColumns' })).toBeNull()
    const g = grip(container, 2)
    fireEvent.pointerDown(g, { clientX: 100, button: 0 })
    fireEvent.pointerMove(window, { clientX: 300 })
    fireEvent.pointerUp(window)
    expect(JSON.parse(localStorage.getItem('t-widths'))).toEqual({ ca: 264 })
    unmount()
    const again = view()
    expect(head(again.container, 2).style.width).toBe('264px')
    fireEvent.click(screen.getByRole('button', { name: 'table.resetColumns' }))
    expect(head(again.container, 2).style.width).toBe('')
    expect(localStorage.getItem('t-widths')).toBeNull()
    expect(screen.queryByRole('button', { name: 'table.resetColumns' })).toBeNull()
    expect(document.activeElement).toBe(screen.getByRole('region', { name: 'Tableau' }))
  })

  it('a list without a footer gets one for the reset while a width is set; a broken storage changes nothing on screen', () => {
    localStorage.setItem('t-bare', JSON.stringify({ ca: 200, gone: 'x' }))
    const { container } = render(<DataTable columns={columns} rows={rows} widthsKey="t-bare" />)
    expect(head(container, 2).style.width).toBe('200px')
    const set = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('quota') })
    const remove = vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => { throw new Error('quota') })
    try {
      fireEvent.keyDown(grip(container, 2), { key: 'ArrowRight' })
      fireEvent.keyDown(grip(container, 2), { key: 'Enter' })
      expect(head(container, 2).style.width).toBe('216px')
      fireEvent.click(container.querySelector('.table-footer button[data-action=reset-columns]'))
      expect(head(container, 2).style.width).toBe('')
      expect(container.querySelector('.table-footer')).toBeNull()
    } finally { set.mockRestore(); remove.mockRestore() }
  })

  it('a journal holds a width set by hand as it is, but never so that its region scrolls sideways', () => {
    const saved = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollWidth')
    // The region overflows while a header carries a width set by hand
    Object.defineProperty(HTMLElement.prototype, 'scrollWidth', {
      configurable: true,
      get() { return this.classList?.contains('table-scroll') && this.querySelector('th[style*="width"]') ? 500 : 0 },
    })
    try {
      const { container } = render(<DataTable kind="audit" columns={columns} rows={rows} columnWidths={{ ca: 300 }} onColumnWidth={() => {}} />)
      expect(head(container, 2).style.width).toBe('')
      expect(grip(container, 2)).toHaveAttribute('aria-valuenow', '300')
    } finally {
      if (saved) Object.defineProperty(HTMLElement.prototype, 'scrollWidth', saved); else delete HTMLElement.prototype.scrollWidth
    }
    const { container } = render(<DataTable kind="audit" columns={columns} rows={rows} columnWidths={{ ca: 300 }} onColumnWidth={() => {}} />)
    expect(head(container, 2).style.width).toBe('300px')
  })

  it('every list offers them, a module list (ListView) too, kept under a key of its own', () => {
    const view = () => render(<ListView label="Modèles" icon="template" rows={rows} rowKey={(r) => r.id} title={(r) => r.name} status={() => 'ok'} onOpen={() => {}}
      columns={[{ id: 'ca', label: 'Émetteur', cell: (r) => r.ca }, { status: true }]} />)
    const { container, unmount } = view()
    expect(screen.getAllByRole('separator')).toHaveLength(3)
    fireEvent.keyDown(grip(container, 1), { key: 'End' })
    fireEvent.keyDown(grip(container, 1), { key: 'Enter' })
    const keys = Object.keys(localStorage).filter((k) => k.startsWith('ucm-widths:'))
    expect(keys).toHaveLength(1)
    expect(keys[0]).toContain('name,ca,status')
    unmount()
    const again = view()
    expect(head(again.container, 1).style.width).toBe('640px')
  })
})

describe('the records on a phone', () => {
  beforeEach(() => { size.isMobile = true })
  const card = (r) => ({ description: 'Desc', meta: [r.ca, null, 'ACME'], status: <span>Valide</span>, end: '11 nov.' })
  it('draws one record per row with its facts, and a chevron when the record opens', () => {
    const { container } = render(<DataTable columns={columns} rows={rows} rowLabel={(r) => r.name} card={card} onOpen={() => {}} recordsId="recs" />)
    expect(container.querySelector('table')).toBeNull()
    const rec = container.querySelectorAll('#recs.mobile-list > article.mobile-record.opens')
    expect(rec).toHaveLength(2)
    expect(within(rec[0]).getByText('Desc')).toHaveClass('row-description')
    expect([...rec[0].querySelectorAll('.row-meta > span')].map((s) => s.textContent)).toEqual(['Services CA', 'ACME'])
    expect(rec[0].querySelector('.row-status .remaining')).toHaveTextContent('11 nov.')
    expect(rec[0].querySelector('.row-top > .icon-btn:last-child')).toHaveAttribute('aria-label', 'table.openRow {"name":"vpn.example.com"}')
  })
  it('opens from anywhere on the record, the checkbox only ticks, nothing opens while rows are ticked', () => {
    const onOpen = vi.fn(); const s = sel([])
    const { container, rerender } = render(<DataTable columns={columns} rows={rows} rowLabel={(r) => r.name} card={card} onOpen={onOpen} selection={s} />)
    fireEvent.click(container.querySelector('article .row-description'))
    expect(onOpen).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole('button', { name: 'vpn.example.com' }))
    expect(onOpen).toHaveBeenCalledTimes(2)
    fireEvent.click(screen.getAllByRole('checkbox')[0])
    expect(onOpen).toHaveBeenCalledTimes(2)
    expect(s.onToggle).toHaveBeenCalledWith(1)
    rerender(<DataTable columns={columns} rows={rows} rowLabel={(r) => r.name} card={card} onOpen={onOpen} selection={sel([1])} />)
    fireEvent.click(container.querySelectorAll('article .row-description')[1])
    expect(onOpen).toHaveBeenCalledTimes(2)
    expect(container.querySelector('article')).toHaveClass('checked')
  })
  it('marks a module\'s open item as the mockup does, not a certificate\'s', () => {
    const { container, rerender } = render(<DataTable kind="module" columns={columns} rows={rows} card={card} openedId={2} />)
    expect(container.querySelectorAll('article')[1]).toHaveClass('checked')
    rerender(<DataTable kind="certificates" columns={columns} rows={rows} card={card} openedId={2} />)
    expect(container.querySelectorAll('article')[1]).not.toHaveClass('checked')
  })
  it('draws six skeleton records while the first read runs', () => {
    const { container } = render(<DataTable columns={columns} rows={[]} loading card={card} />)
    expect(container.querySelectorAll('article.mobile-record.sk-record')).toHaveLength(6)
  })
})

describe('the list section', () => {
  const cols = [...columns.map((c, i) => (i === 0 ? { ...c, always: true } : c)), { id: 'grade', label: 'Conformité', defaultHidden: true, cell: () => 'A' }]
  const view = (extra = {}) => render(<TableView label="Liste" tableLabel="Tableau" storageKey="t-list" columns={cols} rows={rows} rowLabel={(r) => r.name}
    search={<input aria-label="q" />} columnsDialog={{ note: 'Note' }} density exporter={{ label: 'Exporter la liste', onClick: extra.onExport }} {...extra} />)
  it('hides and shows columns from the Colonnes dialog, keeps the choice, never lists those always shown', async () => {
    const { container, unmount } = view()
    expect(screen.queryByRole('columnheader', { name: 'Conformité' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'table.columns' }))
    const dialog = screen.getByRole('dialog', { name: 'table.columnsDialogTitle' })
    expect(within(dialog).queryByRole('checkbox', { name: 'Nom commun' })).toBeNull()
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Conformité' }))
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Émetteur' }))
    expect(screen.getByRole('columnheader', { name: 'Conformité' })).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Émetteur' })).toBeNull()
    // No line about the table itself under it
    expect(container.querySelector('.table-caption')).toBeNull()
    await new Promise((r) => setTimeout(r, 250))
    unmount()
    view()
    expect(screen.getByRole('columnheader', { name: 'Conformité' })).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Émetteur' })).toBeNull()
  })
  it('leaves out a column that asks for it while no row fills it, saying so in the Colonnes dialog; the one that sorts stays', () => {
    const sparse = [cols[0], { id: 'note', label: 'Note', sort: 'note', dropEmpty: true, cell: (r) => r.note || '' }]
    const { unmount } = view({ columns: sparse })
    expect(screen.queryByRole('columnheader', { name: 'Note' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'table.columns' }))
    const box = within(screen.getByRole('dialog')).getByRole('checkbox', { name: /Note/ })
    expect(box).toBeChecked()
    expect(box.closest('label')).toHaveTextContent('table.columnEmpty')
    unmount()
    const filled = view({ columns: sparse, rows: [{ ...rows[0], note: 'x' }, ...rows.slice(1)] })
    expect(screen.getByRole('columnheader', { name: 'Note' })).toBeInTheDocument()
    filled.unmount()
    view({ columns: sparse, sort: { key: 'note', asc: true }, onSort: () => {} })
    expect(screen.getByRole('columnheader', { name: 'Note' })).toBeInTheDocument()
  })
  it('remembers that every column is shown, a default-hidden one included', async () => {
    const { unmount } = view()
    fireEvent.click(screen.getByRole('button', { name: 'table.columns' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('checkbox', { name: 'Conformité' }))
    await new Promise((r) => setTimeout(r, 250))
    unmount()
    view()
    expect(screen.getByRole('columnheader', { name: 'Conformité' })).toBeInTheDocument()
  })
  it('Réinitialiser les colonnes: in the footer the widths, in the Colonnes dialog the widths and the hidden columns', async () => {
    localStorage.setItem('t-list-widths', JSON.stringify({ ca: 222 }))
    localStorage.setItem('t-list-columns', JSON.stringify({ hidden: ['description'] }))
    const { container } = view({ footer: <TableFooter range="1–2 sur 2" /> })
    expect(screen.getByRole('columnheader', { name: 'Émetteur' }).style.width).toBe('222px')
    expect(screen.queryByRole('columnheader', { name: 'Description' })).toBeNull()
    fireEvent.click(container.querySelector('.table-footer [data-action=reset-columns]'))
    expect(screen.getByRole('columnheader', { name: 'Émetteur' }).style.width).toBe('')
    expect(screen.queryByRole('columnheader', { name: 'Description' })).toBeNull()
    expect(container.querySelector('.table-footer [data-action=reset-columns]')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'table.columns' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'table.resetColumns' }))
    expect(screen.getByRole('columnheader', { name: 'Émetteur' }).style.width).toBe('')
    expect(screen.getByRole('columnheader', { name: 'Description' })).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Conformité' })).toBeNull()
    await new Promise((r) => setTimeout(r, 250))
    expect(localStorage.getItem('t-list-widths')).toBeNull()
    expect(localStorage.getItem('t-list-columns') ?? '').not.toContain('description')
  })
  it('toggles the comfortable density and exports from the toolbar', () => {
    const onExport = vi.fn()
    const { container } = view({ onExport })
    const density = screen.getByRole('button', { name: 'table.densityComfortable' })
    expect(density).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(density)
    expect(density).toHaveAttribute('aria-pressed', 'true')
    // The class goes on the zone's #app, for every list (lists.test.jsx)
    expect(container.querySelector('section.table-workspace')).not.toHaveClass('comfortable')
    fireEvent.click(screen.getByRole('button', { name: 'Exporter la liste' }))
    expect(onExport).toHaveBeenCalled()
    expect(screen.getByRole('region', { name: 'Liste' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Tableau' })).toBeInTheDocument()
  })
})
