/** A list's tools beside the open panel: short of room they go in one « … », each still there. */
import { describe, it, expect, vi, afterEach } from 'vitest'
import { act, render, screen, fireEvent } from '@testing-library/react'

vi.mock('react-i18next', async () => {
  const { enI18n } = await import('../../../test/enT')
  return { useTranslation: () => enI18n, Trans: ({ children }) => children }
})
vi.mock('../../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: false }) }))

import { TableView } from '../TableView'
import { FilterSelect, SearchField, Toolbar } from '../Toolbar'
import { setComfortable } from '../density'

const onExport = vi.fn()
const onFilters = vi.fn()
const draw = (className) => render(
  <div className={className}>
    <TableView label="Certificates" columns={[{ id: 'cn', label: 'Name', cell: (r) => r.cn }]} rows={[{ id: 1, cn: 'a.example.com' }]} rowLabel={(r) => r.cn} onOpen={() => {}}
      search={<input aria-label="Search" />} columnsDialog={{}} density exporter={{ label: 'Export the list', onClick: onExport }}
      moreTools={[{ id: 'filters', icon: 'filter', label: 'Advanced filters', onClick: onFilters }]} />
  </div>)
const short = (yes) => vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(function width() { return yes && this.classList.contains('toolbar') ? 900 : 0 })
const toolbar = () => document.querySelector('.toolbar')
const buttons = () => [...toolbar().querySelectorAll('button')].map((b) => b.dataset.action || b.getAttribute('aria-label'))

afterEach(() => { vi.restoreAllMocks(); onExport.mockClear(); onFilters.mockClear(); setComfortable(false) })

describe('the tools of a list', () => {
  it('are buttons while they fit, and away from the panel', () => {
    short(false)
    const { unmount } = draw('dock-right')
    expect(buttons()).toEqual(['columns', 'density', 'export-list', 'filters'])
    unmount()
    short(true)
    draw('')
    expect(buttons()).toEqual(['columns', 'density', 'export-list', 'filters'])
  })

  it('beside the panel, short of room, share one menu: columns, density, export, advanced filters', () => {
    short(true)
    draw('dock-right')
    expect(buttons()).toEqual(['More list tools'])
    const open = () => { fireEvent.click(screen.getByRole('button', { name: 'More list tools' })); return screen.getByRole('menu') }
    const items = [...open().querySelectorAll('[data-action]')]
    expect(items.map((b) => b.dataset.action).sort()).toEqual(['columns', 'density', 'export-list', 'filters'])
    fireEvent.click(items.find((b) => b.dataset.action === 'export-list'))
    expect(onExport).toHaveBeenCalledTimes(1)
    fireEvent.click(open().querySelector('[data-action="filters"]'))
    expect(onFilters).toHaveBeenCalledTimes(1)
    fireEvent.click(open().querySelector('[data-action="columns"]'))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    fireEvent.click(open().querySelector('[data-action="density"]'))
    expect(open().querySelector('[data-action="density"]')).toHaveAttribute('aria-checked', 'true')
  })
})

// jsdom has no layout: the field takes what the other tools (600 px) leave of the room, at least its floor of 170 px
describe('the toolbar beside the right dock', () => {
  const room = { width: 0, over: 0 }
  const observers = new Set()
  const box = (name, get) => vi.spyOn(HTMLElement.prototype, name, 'get').mockImplementation(get)
  const drawn = (width, over = 0) => {
    Object.assign(room, { width, over })
    observers.clear()
    vi.stubGlobal('ResizeObserver', class {
      constructor(cb) { this.cb = cb }
      observe() { observers.add(this) }
      unobserve() {}
      disconnect() { observers.delete(this) }
    })
    box('clientWidth', function width_() { return this.classList.contains('toolbar') ? room.width : 0 })
    box('scrollWidth', function width_() { return this.classList.contains('toolbar') ? room.width + room.over : 0 })
    box('offsetWidth', function width_() {
      if (!this.classList.contains('search')) return 0
      return this.closest('.toolbar').classList.contains('folded') ? room.width : Math.max(170, room.width - 600)
    })
    render(
      <div className="dock-right"><style>{'.search{min-width:170px}'}</style>
        <Toolbar>
          <SearchField label="Search" value="" onChange={() => {}} />
          <FilterSelect label="CA" value="" options={[{ value: '', label: 'All CAs' }]} />
        </Toolbar>
      </div>)
  }
  const resize = (width) => act(() => { room.width = width; for (const o of [...observers]) o.cb([]) })
  afterEach(() => vi.unstubAllGlobals())

  it('folds when its search field is at its floor, its tools fitting', () => {
    drawn(676)
    expect(toolbar()).toHaveClass('folded')
  })

  it('unfolds when the room comes back, and folds again without it', () => {
    drawn(676)
    resize(1076)
    expect(toolbar()).not.toHaveClass('folded')
    resize(700)
    expect(toolbar()).toHaveClass('folded')
  })
})
