/**
 * The detached windows: several at once, cascaded, the touched one in front, moved by the title
 * bar and the keyboard, closed by the cross or Escape (which the dock under them does not see),
 * kept for the session and inside the viewport; none on a phone.
 */
import { useEffect } from 'react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, act, within } from '@testing-library/react'

const size = vi.hoisted(() => ({ isMobile: false, signedIn: true }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k, p) => (p?.name ? `${k} ${p.name}` : k) }) }))
vi.mock('../../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: size.isMobile }) }))
vi.mock('../../../contexts/AuthContext', () => ({ useAuth: () => ({ isAuthenticated: size.signedIn }) }))
vi.mock('../../../pages/certificates/CertificateFloat', () => ({
  default: function Body({ ids, onTitle }) {
    useEffect(() => { onTitle(`cert ${ids[0]}`) }, [ids[0]]) // eslint-disable-line react-hooks/exhaustive-deps
    // Keyed by its object, as an authority's side panel: a replaced object draws a new one
    return <><p>{`body ${ids[0]}`}</p><button key={ids[0]} type="button">{`pick ${ids[0]}`}</button></>
  },
}))

vi.mock('../../../pages/certificates/compare/CompareFloat', () => ({
  default: function Body({ ids, onTitle }) {
    useEffect(() => { onTitle(`compare ${ids.join(',')}`) }, []) // eslint-disable-line react-hooks/exhaustive-deps
    return <p>compare body</p>
  },
}))

import { DetachedProvider } from '../DetachedContext'
import { DetachedLayer } from '../DetachedLayer'
import { useDetached } from '../useDetached'
import { STEP } from '../geometry'

if (!window.PointerEvent) {
  window.PointerEvent = class extends MouseEvent {
    constructor(type, init = {}) { super(type, init); this.pointerId = init.pointerId ?? 1 }
  }
}

let api
function Grab() { api = useDetached(); return null }
const setup = () => render(<DetachedProvider><Grab /><DetachedLayer /></DetachedProvider>)
const win = (name) => screen.getByRole('dialog', { name })
const box = (el) => ({ x: parseInt(el.style.left, 10), y: parseInt(el.style.top, 10), w: parseInt(el.style.width, 10), h: parseInt(el.style.height, 10), z: Number(el.style.zIndex) })

// The shell around the windows: the masthead's 62 px above the stage, the status bar's 25 px under it
function shell() {
  const app = document.createElement('div')
  app.className = 'shell-app'
  app.innerHTML = '<div class="shell-main"></div><footer class="statusbar"></footer>'
  document.body.appendChild(app)
  const at = (top, bottom) => () => ({ top, bottom, left: 0, right: window.innerWidth, x: 0, y: top, width: window.innerWidth, height: bottom - top })
  app.querySelector('.shell-main').getBoundingClientRect = () => at(62, window.innerHeight - 25)()
  app.querySelector('.statusbar').getBoundingClientRect = () => at(window.innerHeight - 25, window.innerHeight)()
  return app
}
const maxButton = (w) => w.querySelector('[data-action="float-max"]')

beforeEach(() => {
  document.querySelectorAll('.shell-app').forEach((el) => el.remove())
  size.isMobile = false
  size.signedIn = true
  sessionStorage.clear()
  window.innerWidth = 1600
  window.innerHeight = 1000
})
afterEach(() => { vi.restoreAllMocks() })

describe('detached windows', () => {
  it('opens several non-modal windows, cascaded, named by their object, the last in front', async () => {
    setup()
    act(() => { api.open('certificate', [7]) })
    act(() => { api.open('certificate', [8]) })
    const a = await screen.findByRole('dialog', { name: 'cert 7' })
    const b = await screen.findByRole('dialog', { name: 'cert 8' })
    expect(a).toHaveAttribute('aria-modal', 'false')
    expect(within(a).getByText('body 7')).toBeInTheDocument()
    expect(box(b).x).toBeGreaterThan(box(a).x)
    expect(box(b).y).toBeGreaterThan(box(a).y)
    expect(box(b).z).toBeGreaterThan(box(a).z)
  })

  // The inspector under the bar names the object: the bar shows its type, the window keeps the object's name
  it('names the type in the bar of an object window, the comparison by its own title', async () => {
    setup()
    act(() => { api.open('certificate', [7]); api.open('compare', [1, 2]) })
    const a = await screen.findByRole('dialog', { name: 'cert 7' })
    const bar = a.querySelector('.float-title h2')
    expect(bar.querySelector('[aria-hidden="true"]')).toHaveTextContent('common.certificate')
    expect(bar.querySelector('.sr-only')).toHaveTextContent('cert 7')
    const c = await screen.findByRole('dialog', { name: 'compare 1,2' })
    expect(c.querySelector('.float-title h2').textContent).toBe('compare 1,2')
  })

  // A comparison opens tall enough for its fourteen properties, within the window less the bars
  it('opens a comparison 820 px high where the window allows it', async () => {
    setup()
    act(() => { api.open('compare', [1, 2]) })
    const w = await screen.findByRole('dialog', { name: 'compare 1,2' })
    expect(box(w)).toMatchObject({ w: 1120, h: 820 })
  })

  it('brings the window touched in front of the others', async () => {
    setup()
    act(() => { api.open('certificate', [7]); api.open('certificate', [8]) })
    const a = await screen.findByRole('dialog', { name: 'cert 7' })
    fireEvent.pointerDown(within(a).getByText('body 7'))
    expect(box(win('cert 7')).z).toBeGreaterThan(box(win('cert 8')).z)
    // Its node stays where it is: moved under a press, the browser would drop the click that follows
    expect([...document.querySelectorAll('[data-detached]')].map((el) => el.dataset.detached)).toEqual(['certificate:7', 'certificate:8'])
  })

  it('closes the window that has the focus on Escape, the event marked handled for the dock', async () => {
    setup()
    act(() => { api.open('certificate', [7]); api.open('certificate', [8]) })
    const a = await screen.findByRole('dialog', { name: 'cert 7' })
    const seen = vi.fn()
    window.addEventListener('keydown', seen)
    fireEvent.keyDown(within(a).getByText('body 7'), { key: 'Escape' })
    window.removeEventListener('keydown', seen)
    expect(screen.queryByRole('dialog', { name: 'cert 7' })).toBeNull()
    expect(screen.getByRole('dialog', { name: 'cert 8' })).toBeInTheDocument()
    expect(seen.mock.calls[0][0].defaultPrevented).toBe(true)
  })

  it('closes by its cross', async () => {
    setup()
    act(() => { api.open('certificate', [7]) })
    const a = await screen.findByRole('dialog', { name: 'cert 7' })
    fireEvent.click(within(a).getByRole('button', { name: 'detached.close cert 7' }))
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('moves by its title bar and by the keyboard of its handle, resizes with Shift', async () => {
    setup()
    act(() => { api.open('certificate', [7]) })
    const a = await screen.findByRole('dialog', { name: 'cert 7' })
    const start = box(a)
    fireEvent.pointerDown(a.querySelector('.float-title'), { clientX: 300, clientY: 200, button: 0 })
    fireEvent.pointerMove(window, { clientX: 350, clientY: 230 })
    fireEvent.pointerUp(window, { clientX: 350, clientY: 230 })
    expect(box(win('cert 7'))).toMatchObject({ x: start.x + 50, y: start.y + 30, w: start.w, h: start.h })
    const handle = within(win('cert 7')).getByRole('button', { name: 'detached.moveHandle' })
    fireEvent.keyDown(handle, { key: 'ArrowLeft' })
    expect(box(win('cert 7')).x).toBe(start.x + 50 - STEP)
    fireEvent.keyDown(handle, { key: 'ArrowDown', shiftKey: true })
    expect(box(win('cert 7'))).toMatchObject({ y: start.y + 30, h: start.h + STEP })
  })

  it('resizes by an edge', async () => {
    setup()
    act(() => { api.open('certificate', [7]) })
    const a = await screen.findByRole('dialog', { name: 'cert 7' })
    const start = box(a)
    fireEvent.pointerDown(a.querySelector('[data-edge="se"]'), { clientX: 500, clientY: 500, button: 0 })
    fireEvent.pointerMove(window, { clientX: 540, clientY: 560 })
    fireEvent.pointerUp(window)
    expect(box(win('cert 7'))).toMatchObject({ x: start.x, y: start.y, w: start.w + 40, h: start.h + 60 })
  })

  it('keeps its place for the session and comes back inside a narrower browser window', async () => {
    const first = setup()
    act(() => { api.open('certificate', [7]) })
    const a = await screen.findByRole('dialog', { name: 'cert 7' })
    fireEvent.keyDown(within(a).getByRole('button', { name: 'detached.moveHandle' }), { key: 'ArrowRight' })
    const placed = box(win('cert 7'))
    first.unmount()
    setup()
    expect(box(await screen.findByRole('dialog', { name: 'cert 7' }))).toMatchObject({ x: placed.x, y: placed.y })
    act(() => { window.innerWidth = 700; window.dispatchEvent(new Event('resize')) })
    const now = box(win('cert 7'))
    expect(now.x + now.w).toBeLessThanOrEqual(700)
    expect(now.x).toBeGreaterThanOrEqual(0)
  })

  // The place is the user's: a narrower browser draws the window inside it, a wider one gives the place back
  it('gives back the place and the size chosen once the browser grows again, a phone width passed', async () => {
    shell()
    setup()
    act(() => { api.open('compare', [1, 2]) })
    const w = await screen.findByRole('dialog', { name: 'compare 1,2' })
    fireEvent.pointerDown(w.querySelector('.float-title'), { clientX: 300, clientY: 200, button: 0 })
    fireEvent.pointerMove(window, { clientX: 400, clientY: 240 })
    fireEvent.pointerUp(window)
    const placed = box(win('compare 1,2'))
    for (const [width, height] of [[1280, 720], [800, 600], [390, 844]]) {
      act(() => { window.innerWidth = width; window.innerHeight = height; window.dispatchEvent(new Event('resize')) })
      const now = box(win('compare 1,2'))
      expect(now.y).toBeGreaterThanOrEqual(62)
      expect(now.x + now.w).toBeLessThanOrEqual(width)
      expect(now.y + now.h).toBeLessThanOrEqual(height - 25)
      // Touched without being moved, it comes in front and keeps the place chosen
      fireEvent.pointerDown(win('compare 1,2').querySelector('.float-title'), { clientX: 300, clientY: 200, button: 0 })
      fireEvent.pointerUp(window)
    }
    act(() => { window.innerWidth = 1600; window.innerHeight = 1000; window.dispatchEvent(new Event('resize')) })
    expect(box(win('compare 1,2'))).toEqual(placed)
    expect(api.rects['compare:1,2']).toEqual({ x: placed.x, y: placed.y, w: placed.w, h: placed.h })
  })

  // Moved in a smaller browser, by a slip of the pointer or the arrows, the window keeps the size chosen
  it('keeps the size chosen when moved in a smaller browser, by the pointer or the keyboard', async () => {
    shell()
    setup()
    act(() => { api.open('compare', [1, 2]) })
    const placed = box(await screen.findByRole('dialog', { name: 'compare 1,2' }))
    act(() => { window.innerWidth = 1000; window.innerHeight = 700; window.dispatchEvent(new Event('resize')) })
    fireEvent.pointerDown(win('compare 1,2').querySelector('.float-title'), { clientX: 300, clientY: 200, button: 0 })
    fireEvent.pointerMove(window, { clientX: 301, clientY: 200 })
    fireEvent.pointerUp(window)
    fireEvent.keyDown(within(win('compare 1,2')).getByRole('button', { name: 'detached.moveHandle' }), { key: 'ArrowDown' })
    act(() => { window.innerWidth = 1600; window.innerHeight = 1000; window.dispatchEvent(new Event('resize')) })
    expect(box(win('compare 1,2'))).toMatchObject({ w: placed.w, h: placed.h })
    expect(api.rects['compare:1,2']).toMatchObject({ w: placed.w, h: placed.h })
  })

  // Only a real move rewrites the place: a press that slips under 3 px, or a drag the work area holds still, keeps it
  it('gives back the place chosen once the browser grows again unless the window was really moved', async () => {
    shell()
    window.innerWidth = 1000
    window.innerHeight = 700
    const stored = { x: 500, y: 300, w: 620, h: 500 }
    sessionStorage.setItem('ucm-detached', JSON.stringify({
      windows: [{ key: 'certificate:7', uid: 'w1', kind: 'certificate', ids: [7], title: '', z: 1 }],
      rects: { 'certificate:7': stored }, maxed: {},
    }))
    setup()
    const drawn = box(await screen.findByRole('dialog', { name: 'cert 7' }))
    expect(drawn).toMatchObject({ x: 380, y: 175, w: 620, h: 500 })
    const press = (dx, dy) => {
      fireEvent.pointerDown(win('cert 7').querySelector('.float-title'), { clientX: 600, clientY: 200, button: 0 })
      fireEvent.pointerMove(window, { clientX: 600 + dx, clientY: 200 + dy })
      fireEvent.pointerUp(window)
    }
    press(40, 0)
    expect(api.rects['certificate:7']).toEqual(stored)
    press(-2, 2)
    expect(api.rects['certificate:7']).toEqual(stored)
    act(() => { window.innerWidth = 1600; window.innerHeight = 1000; window.dispatchEvent(new Event('resize')) })
    expect(box(win('cert 7'))).toMatchObject(stored)
    act(() => { window.innerWidth = 1000; window.innerHeight = 700; window.dispatchEvent(new Event('resize')) })
    press(-100, -20)
    expect(api.rects['certificate:7']).toEqual({ x: 280, y: 155, w: 620, h: 500 })
    act(() => { window.innerWidth = 1600; window.innerHeight = 1000; window.dispatchEvent(new Event('resize')) })
    expect(box(win('cert 7'))).toMatchObject({ x: 280, y: 155, w: 620, h: 500 })
  })

  // A window whose place in the session is unreadable is dropped, not kept counted and never drawn
  it('drops a window read from the session without a valid place, and opens it again on demand', async () => {
    sessionStorage.setItem('ucm-detached', JSON.stringify({
      windows: [{ key: 'certificate:7', uid: 'w1', kind: 'certificate', ids: [7], title: '', z: 1 }],
      rects: { 'certificate:7': { x: 'a' } }, maxed: {},
    }))
    setup()
    expect(api.windows).toHaveLength(0)
    act(() => { api.open('certificate', [7]) })
    expect(await screen.findByRole('dialog', { name: 'cert 7' })).toBeInTheDocument()
    expect(api.windows).toHaveLength(1)
  })

  // A place read back from the session, taken in a larger browser, is drawn inside this one and kept as it was
  it('draws a place read from the session inside the work area without rewriting it', async () => {
    shell()
    window.innerWidth = 1000
    window.innerHeight = 700
    const stored = { x: 400, y: 140, w: 620, h: 560 }
    sessionStorage.setItem('ucm-detached', JSON.stringify({
      windows: [{ key: 'certificate:7', uid: 'w1', kind: 'certificate', ids: [7], title: '', z: 1 }],
      rects: { 'certificate:7': stored }, maxed: {},
    }))
    setup()
    const now = box(await screen.findByRole('dialog', { name: 'cert 7' }))
    expect(now.x + now.w).toBeLessThanOrEqual(1000)
    expect(now.y).toBeGreaterThanOrEqual(62)
    expect(now.y + now.h).toBeLessThanOrEqual(700 - 25)
    expect(JSON.parse(sessionStorage.getItem('ucm-detached')).rects['certificate:7']).toEqual(stored)
  })

  it('never takes a window over the masthead: drag, top edge and arrow up stop at the work area', async () => {
    shell()
    setup()
    act(() => { api.open('certificate', [7]) })
    const a = await screen.findByRole('dialog', { name: 'cert 7' })
    fireEvent.pointerDown(a.querySelector('.float-title'), { clientX: 300, clientY: 200, button: 0 })
    fireEvent.pointerMove(window, { clientX: 300, clientY: -2000 })
    fireEvent.pointerUp(window)
    expect(box(win('cert 7')).y).toBe(62)
    fireEvent.keyDown(within(win('cert 7')).getByRole('button', { name: 'detached.moveHandle' }), { key: 'ArrowDown' })
    fireEvent.pointerDown(win('cert 7').querySelector('[data-edge="n"]'), { clientX: 300, clientY: 82, button: 0 })
    fireEvent.pointerMove(window, { clientX: 300, clientY: -2000 })
    fireEvent.pointerUp(window)
    expect(box(win('cert 7')).y).toBe(62)
    const handle = within(win('cert 7')).getByRole('button', { name: 'detached.moveHandle' })
    for (let i = 0; i < 5; i++) fireEvent.keyDown(handle, { key: 'ArrowUp' })
    expect(box(win('cert 7')).y).toBe(62)
  })

  it('keeps the windows while the session is checked at load, and drops them at a sign-out', async () => {
    const first = setup()
    act(() => { api.open('certificate', [7]) })
    await screen.findByRole('dialog', { name: 'cert 7' })
    first.unmount()
    // A reload: the session is not known yet when the shell mounts
    size.signedIn = false
    const second = setup()
    size.signedIn = true
    second.rerender(<DetachedProvider><Grab /><DetachedLayer /></DetachedProvider>)
    expect(await screen.findByRole('dialog', { name: 'cert 7' })).toBeInTheDocument()
    size.signedIn = false
    second.rerender(<DetachedProvider><Grab /><DetachedLayer /></DetachedProvider>)
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(api.windows).toEqual([])
  })

  it('maximizes into the work area by its button or a double-click on its title, and restores the exact place', async () => {
    shell()
    setup()
    act(() => { api.open('certificate', [7]) })
    const a = await screen.findByRole('dialog', { name: 'cert 7' })
    fireEvent.keyDown(within(a).getByRole('button', { name: 'detached.moveHandle' }), { key: 'ArrowRight' })
    const placed = box(win('cert 7'))
    // Three drawings: the handle says move, the button says maximize, then restore
    const drawn = (el) => el.querySelector('svg').innerHTML
    const handleIcon = drawn(a.querySelector('.float-handle'))
    const maxIcon = drawn(maxButton(a))
    expect(handleIcon).not.toBe(maxIcon)
    fireEvent.click(within(a).getByRole('button', { name: 'detached.maximize' }))
    expect([handleIcon, maxIcon]).not.toContain(drawn(maxButton(win('cert 7'))))
    // Under the masthead, above the status bar, inside the stage's 24 px margins at 1600 px
    expect(box(win('cert 7'))).toMatchObject({ x: 24, y: 62 + 24, w: 1600 - 48, h: 1000 - 62 - 25 - 48 })
    expect(win('cert 7')).toHaveClass('maximized')
    // Maximized, it neither moves nor resizes: no edges, its title bar and its handle hold still
    expect(win('cert 7').querySelector('[data-edge]')).toBeNull()
    fireEvent.pointerDown(win('cert 7').querySelector('.float-title'), { clientX: 300, clientY: 100, button: 0 })
    fireEvent.pointerMove(window, { clientX: 360, clientY: 160 })
    fireEvent.pointerUp(window)
    expect(box(win('cert 7'))).toMatchObject({ x: 24, y: 86 })
    expect(win('cert 7').querySelector('.float-handle')).toBeDisabled()
    fireEvent.click(within(win('cert 7')).getByRole('button', { name: 'detached.restore' }))
    expect(box(win('cert 7'))).toEqual(placed)
    expect(win('cert 7')).not.toHaveClass('maximized')

    fireEvent.doubleClick(win('cert 7').querySelector('.float-title'))
    expect(box(win('cert 7'))).toMatchObject({ x: 24, y: 86 })
    // A double-click on a tool of the bar is the tool's own, not a toggle
    fireEvent.doubleClick(maxButton(win('cert 7')))
    expect(win('cert 7')).toHaveClass('maximized')
    fireEvent.doubleClick(win('cert 7').querySelector('.float-head'))
    expect(box(win('cert 7'))).toEqual(placed)
  })

  it('gives each window its own state, the one maximized in front, kept for the session and across a browser resize', async () => {
    shell()
    const first = setup()
    act(() => { api.open('certificate', [7]); api.open('certificate', [8]) })
    const a = await screen.findByRole('dialog', { name: 'cert 7' })
    await screen.findByRole('dialog', { name: 'cert 8' })
    const placed = box(a)
    // The press itself would bring it in front: the keyboard does not press
    act(() => { maxButton(a).click() })
    expect(box(win('cert 7')).z).toBeGreaterThan(box(win('cert 8')).z)
    expect(win('cert 8')).not.toHaveClass('maximized')
    act(() => { window.innerWidth = 1200; window.innerHeight = 800; window.dispatchEvent(new Event('resize')) })
    expect(box(win('cert 7'))).toMatchObject({ x: 24, y: 86, w: 1200 - 48, h: 800 - 62 - 25 - 48 })
    first.unmount()
    setup()
    expect(await screen.findByRole('dialog', { name: 'cert 7' })).toHaveClass('maximized')
    fireEvent.click(maxButton(win('cert 7')))
    expect(box(win('cert 7'))).toMatchObject({ x: placed.x, y: placed.y, w: placed.w, h: placed.h })
  })

  it('keeps the state when its object is replaced, and gives the keyboard the maximize button once the handle sleeps', async () => {
    shell()
    setup()
    act(() => { api.open('certificate', [7]) })
    const a = await screen.findByRole('dialog', { name: 'cert 7' })
    const handle = within(a).getByRole('button', { name: 'detached.moveHandle' })
    handle.focus()
    fireEvent.doubleClick(a.querySelector('.float-title'))
    await vi.waitFor(() => expect(document.activeElement).toBe(maxButton(win('cert 7'))))
    act(() => { api.replace('certificate:7', [9]) })
    expect(await screen.findByRole('dialog', { name: 'cert 9' })).toHaveClass('maximized')
    act(() => { document.body.focus(); api.front('certificate:9', { focus: true }) })
    await vi.waitFor(() => expect(document.activeElement).toBe(maxButton(win('cert 9'))))
  })

  it('keeps the window and its focus when its object is replaced, and gives the focus back to its opener on close', async () => {
    setup()
    const opener = document.createElement('button')
    opener.getClientRects = () => [{ width: 10, height: 10 }]
    document.body.appendChild(opener)
    opener.focus()
    act(() => { api.open('certificate', [7]) })
    const a = await screen.findByRole('dialog', { name: 'cert 7' })
    within(a).getByRole('button', { name: 'pick 7' }).focus()
    act(() => { api.replace('certificate:7', [9]) })
    const b = await screen.findByRole('dialog', { name: 'cert 9' })
    expect(b).toBe(a)
    // The control that had the focus went with the former object: the window takes it, not the page
    await vi.waitFor(() => expect(b.contains(document.activeElement)).toBe(true))
    act(() => { api.close('certificate:9') })
    await vi.waitFor(() => expect(document.activeElement).toBe(opener))
    opener.remove()
  })

  it('gives the focus to the window already showing the object it is replaced by', async () => {
    setup()
    act(() => { api.open('certificate', [9]); api.open('certificate', [7]) })
    const a = await screen.findByRole('dialog', { name: 'cert 7' })
    within(a).getByRole('button', { name: 'pick 7' }).focus()
    act(() => { api.replace('certificate:7', [9]) })
    expect(screen.queryByRole('dialog', { name: 'cert 7' })).toBeNull()
    await vi.waitFor(() => expect(win('cert 9').contains(document.activeElement)).toBe(true))
  })

  it('draws no window on a phone', () => {
    size.isMobile = true
    setup()
    act(() => { api.open('certificate', [7]) })
    expect(api.available).toBe(false)
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})
