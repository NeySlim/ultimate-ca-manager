/** A list's tools beside the open panel: short of room they go in one « … », each still there. */
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

vi.mock('react-i18next', async () => {
  const { enI18n } = await import('../../../test/enT')
  return { useTranslation: () => enI18n, Trans: ({ children }) => children }
})
vi.mock('../../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: false }) }))

import { TableView } from '../TableView'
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
