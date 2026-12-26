/**
 * Leaving a form with changes pending: a link, a tab of the same page and the browser's Back are
 * held until the answer; staying keeps the page, leaving goes where the user asked. A change of the
 * address that keeps the view (a sort, a hash) asks nothing.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from 'react-router'
import { useLeaveGuard } from '../useLeaveGuard'

function Form({ active }) {
  const leave = useLeaveGuard(active)
  return (
    <>
      <Link to="/elsewhere">away</Link>
      <Link to="/form?tab=b">tab-b</Link>
      <Link to="/form?tab=c" replace>tab-c</Link>
      <Link to="/form?tab=a&sort=name">sort</Link>
      <Link to="/form?tab=a#field">field</Link>
      {leave.blocked && (
        <div role="dialog">
          <button type="button" onClick={leave.stay}>stay</button>
          <button type="button" onClick={leave.proceed}>leave</button>
        </div>
      )}
    </>
  )
}
const Where = () => { const l = useLocation(); return <output data-testid="where">{l.pathname + l.search + l.hash}</output> }
const where = () => screen.getByTestId('where').textContent

function mount(active = true) {
  return render(
    <BrowserRouter>
      <Where />
      <Routes>
        <Route path="/start" element={<Link to="/form?tab=a">open</Link>} />
        <Route path="/form" element={<Form active={active} />} />
        <Route path="/elsewhere" element={<p>arrived</p>} />
        <Route path="*" element={<Navigate to="/start" replace />} />
      </Routes>
    </BrowserRouter>)
}
const click = (name) => act(async () => { fireEvent.click(screen.getByText(name)) })

beforeEach(() => { window.history.replaceState(null, '', '/start') })
afterEach(() => { window.history.replaceState(null, '', '/') })

describe('useLeaveGuard', () => {
  it('holds a link while changes are pending; staying keeps the page, leaving goes there', async () => {
    mount()
    await click('open')
    await click('away')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(where()).toBe('/form?tab=a')
    await click('stay')
    expect(screen.queryByRole('dialog')).toBeNull()
    await click('away')
    await click('leave')
    expect(screen.getByText('arrived')).toBeInTheDocument()
  })

  it('holds a change of tab, not a sort nor a hash of the same view', async () => {
    mount()
    await click('open')
    await click('sort')
    expect(where()).toBe('/form?tab=a&sort=name')
    await click('field')
    expect(where()).toBe('/form?tab=a#field')
    expect(screen.queryByRole('dialog')).toBeNull()
    await click('tab-b')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(where()).toBe('/form?tab=a#field')
  })

  it('holds a view that replaces the one shown, as the tabs of a page do', async () => {
    mount()
    await click('open')
    await click('tab-c')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(where()).toBe('/form?tab=a')
    const steps = window.history.length
    await click('leave')
    expect(where()).toBe('/form?tab=c')
    expect(window.history.length).toBe(steps)
  })

  it('holds the Back button and puts the address back, then goes back once the answer is to leave', async () => {
    mount()
    await click('open')
    await act(async () => { window.history.back() })
    await waitFor(() => expect(screen.getByRole('dialog')).toBeInTheDocument())
    await waitFor(() => expect(window.location.pathname).toBe('/form'))
    expect(where()).toBe('/form?tab=a')
    await click('leave')
    await waitFor(() => expect(where()).toBe('/start'))
  })

  it('answered before the address is put back, counts its step from the page, not from where Back led', async () => {
    mount()
    await click('open')
    const go = window.history.go.bind(window.history)
    let putBack
    const spy = vi.spyOn(window.history, 'go').mockImplementationOnce((n) => { putBack = () => go(n) })
    try {
      await act(async () => { window.history.back() })
      await waitFor(() => expect(screen.getByRole('dialog')).toBeInTheDocument())
      await click('leave')
      expect(spy.mock.calls).toEqual([[1]])
      await act(async () => { putBack() })
      await waitFor(() => expect(where()).toBe('/start'))
      expect(spy.mock.calls).toEqual([[1], [-1]])
    } finally { spy.mockRestore() }
  })

  it('asks the browser before a reload, and nothing at all once nothing is pending', async () => {
    const { unmount } = mount()
    await click('open')
    const event = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true)
    unmount()
    window.history.replaceState(null, '', '/start')
    mount(false)
    await click('open')
    await click('away')
    expect(screen.getByText('arrived')).toBeInTheDocument()
  })

  it('asks again at the next change, even when the way out it gave has not been drawn', async () => {
    let leave
    function Undone({ active }) { leave = useLeaveGuard(active); return leave.blocked ? <div role="dialog" /> : <Link to="/elsewhere">away</Link> }
    const page = (active) => <BrowserRouter><Undone active={active} /></BrowserRouter>
    const { rerender } = render(page(true))
    act(() => leave.pass(() => {}))
    rerender(page(false))
    rerender(page(true))
    await click('away')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('hears Back before a listener added earlier than the form, as the router of a browser is', async () => {
    const router = vi.fn()
    window.addEventListener('popstate', router)
    try {
      mount()
      await click('open')
      act(() => window.history.back())
      await waitFor(() => expect(screen.getByRole('dialog')).toBeInTheDocument())
      await waitFor(() => expect(window.location.pathname).toBe('/form'))
      expect(router).not.toHaveBeenCalled()
    } finally { window.removeEventListener('popstate', router) }
  })
})
