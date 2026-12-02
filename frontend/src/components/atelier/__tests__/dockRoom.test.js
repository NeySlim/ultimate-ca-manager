/**
 * The bottom dock's room: what the page's list leaves it once its header and three rows are kept,
 * read with the dock at its floor so that a dock too tall for the window has not crushed the list.
 */
import { describe, it, expect, beforeEach } from 'vitest'
import { listRoom, heightMax, heightMin, DOCK_FLOOR } from '../helpers'

const set = (el, props) => {
  for (const [k, v] of Object.entries(props)) Object.defineProperty(el, k, { configurable: true, get: typeof v === 'function' ? v : () => v })
}

/** A stage of `total` px: the page head takes `fixed`, the list's region the rest beside the dock (never less than 0). */
function stage({ total = 400, fixed = 100, stored = 450, rows = [36, 36, 36, 36], head = 34, slot = false } = {}) {
  const main = document.createElement('main')
  main.className = 'stage'
  const aside = '<aside id="inspector"></aside>'
  main.innerHTML = `<div class="page-content"><header class="page-head"></header><div class="table-container"><div class="table-scroll">
    <table><thead><tr><th></th><th></th></tr></thead><tbody></tbody></table></div></div></div>${slot ? `<div class="dock-slot">${aside}</div>` : aside}`
  const dock = main.querySelector('#inspector')
  const scroll = main.querySelector('.table-scroll')
  const body = main.querySelector('tbody')
  for (const h of rows) {
    const tr = document.createElement('tr')
    tr.innerHTML = h === 'empty' ? '<td colspan="2"></td>' : '<td></td><td></td>'
    set(tr, { offsetHeight: h === 'empty' ? 200 : h })
    body.appendChild(tr)
  }
  const dockHeight = () => parseFloat(dock.style.height) || stored
  set(dock, { offsetHeight: dockHeight })
  set(scroll, { clientHeight: () => Math.max(0, total - fixed - dockHeight()) })
  scroll.getClientRects = () => [{}]
  set(main.querySelector('thead'), { offsetHeight: head })
  document.body.appendChild(main)
  return dock
}

describe('listRoom', () => {
  beforeEach(() => { document.body.innerHTML = '' })

  it('leaves the list its header and three rows, read with the dock at its floor', () => {
    // 400 px of stage, 100 of page head: 300 for the list and the dock; 34 + 3 x 36 for the list
    const dock = stage({ total: 400, fixed: 100, stored: 450 })
    expect(listRoom(dock)).toBe(300 - 34 - 3 * 36)
    expect(dock.style.height).toBe('')
  })

  it('counts a default row when the list shows none of its own', () => {
    const dock = stage({ total: 600, fixed: 100, stored: 278, rows: ['empty'] })
    expect(listRoom(dock)).toBe(500 - 34 - 3 * 44)
  })

  it('has no bound on a page without a list, or without a page beside it', () => {
    const lone = document.createElement('aside')
    document.body.appendChild(lone)
    expect(listRoom(lone)).toBe(Infinity)
    const dock = stage()
    dock.previousElementSibling.querySelector('.table-container').remove()
    expect(listRoom(dock)).toBe(Infinity)
  })

  it('gives the list and the page back their scroll, which a browser clamps while the dock sits at its floor', () => {
    const dock = stage({ total: 400, fixed: 100, stored: 278 })
    const scroll = dock.closest('.stage').querySelector('.table-scroll')
    const page = dock.closest('.stage').querySelector('.page-content')
    // Firefox moves scrollTop into the range of the taller list and keeps it there when the height comes back
    for (const el of [scroll, page]) {
      let top = 0
      Object.defineProperty(el, 'scrollTop', { configurable: true, get: () => top, set: (v) => { top = v } })
    }
    const clamp = dock.style.setProperty.bind(dock.style)
    dock.style.setProperty = (name, value, ...rest) => {
      if (name === 'height') { scroll.scrollTop = Math.min(scroll.scrollTop, 226); page.scrollTop = 0 }
      return clamp(name, value, ...rest)
    }
    Object.defineProperty(dock.style, 'height', { configurable: true, get: () => dock.style.getPropertyValue('height'), set: (v) => dock.style.setProperty('height', v) })
    scroll.scrollTop = 324
    page.scrollTop = 40
    listRoom(dock)
    expect(scroll.scrollTop).toBe(324)
    expect(page.scrollTop).toBe(40)
  })

  it('gives every scroller between the list and the page its scroll back, as Settings\' .scroll-view', () => {
    const dock = stage({ total: 400, fixed: 100, stored: 278 })
    const page = dock.closest('.stage').querySelector('.page-content')
    const view = document.createElement('div')
    view.className = 'scroll-view'
    page.insertBefore(view, page.querySelector('.table-container'))
    view.appendChild(page.querySelector('.table-container'))
    let top = 0
    Object.defineProperty(view, 'scrollTop', { configurable: true, get: () => top, set: (v) => { top = v } })
    const raw = dock.style.setProperty.bind(dock.style)
    // The intermediate scroller grows with the dock at its floor and is moved into its range (158 px less)
    dock.style.setProperty = (name, value, ...rest) => {
      if (name === 'height') view.scrollTop = Math.min(view.scrollTop, 18398)
      return raw(name, value, ...rest)
    }
    Object.defineProperty(dock.style, 'height', { configurable: true, get: () => dock.style.getPropertyValue('height'), set: (v) => dock.style.setProperty('height', v) })
    view.scrollTop = 18556
    listRoom(dock)
    expect(view.scrollTop).toBe(18556)
  })

  it('finds the page of a dock drawn in a view\'s slot (a portal in .dock-slot)', () => {
    const dock = stage({ total: 400, fixed: 100, stored: 450, slot: true })
    expect(dock.parentElement.className).toBe('dock-slot')
    expect(listRoom(dock)).toBe(300 - 34 - 3 * 36)
  })
})

describe('heightMax and heightMin', () => {
  it('hold the dock to its room, never under its floor nor over 450 px', () => {
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 1000 })
    expect(heightMax()).toBe(450)
    expect(heightMax(246)).toBe(246)
    expect(heightMax(30)).toBe(DOCK_FLOOR)
    expect(heightMin(246)).toBe(210)
    expect(heightMin(150)).toBe(150)
  })
})
