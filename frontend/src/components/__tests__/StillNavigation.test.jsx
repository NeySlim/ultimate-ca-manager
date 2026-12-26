/** A page asked for while a step of the console's own is under way opens once it is made, at once otherwise. */
import { afterEach, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { BrowserRouter, Link, useLocation, useNavigate } from 'react-router'
import { StillNavigation } from '../StillNavigation'
import { stepUnheard } from '../../lib/historyGate'

const Where = () => <output data-testid="where">{useLocation().pathname}</output>
const where = () => screen.getByTestId('where').textContent
const click = (name) => act(async () => { fireEvent.click(screen.getByText(name)) })
afterEach(() => { vi.restoreAllMocks(); window.history.replaceState(null, '', '/') })

it('the same link touched twice meanwhile opens one entry, another one its own', async () => {
  window.history.replaceState(null, '', '/start')
  render(<BrowserRouter><StillNavigation><Where /><Link to="/one">one</Link><Link to="/two">two</Link><Link to="/three">three</Link></StillNavigation></BrowserRouter>)
  fireEvent.click(screen.getByText('one'))
  const { idx } = window.history.state
  for (const [names, entries] of [[['two', 'two'], 1], [['one', 'three', 'one'], 3]]) {
    window.history.pushState({ ...window.history.state, idx: window.history.state.idx + 1 }, '')
    const from = window.history.state.idx - 1
    stepUnheard(-1)
    for (const name of names) fireEvent.click(screen.getByText(name))
    await waitFor(() => expect(where()).toBe(`/${names.at(-1)}`))
    expect(window.history.state.idx - from).toBe(entries)
  }
  expect(window.history.state.idx).toBe(idx + 4)
})

it('a page asked for again once it is open is opened again', () => {
  window.history.replaceState(null, '', '/start')
  const Again = () => { const navigate = useNavigate(); return <button type="button" onClick={() => navigate('/one')}>again</button> }
  render(<BrowserRouter><StillNavigation><Again /></StillNavigation></BrowserRouter>)
  fireEvent.click(screen.getByText('again'))
  const { idx } = window.history.state
  fireEvent.click(screen.getByText('again'))
  expect(window.history.state.idx).toBe(idx + 1)
})

it.each([['push', false], ['replace', true]])('%s', async (_way, replace) => {
  window.history.replaceState(null, '', '/start')
  render(<BrowserRouter><StillNavigation><Where /><Link to="/one">one</Link><Link to="/two" replace={replace}>two</Link></StillNavigation></BrowserRouter>)
  fireEvent.click(screen.getByText('one'))
  // Nothing under way: opened within the click itself
  expect(window.location.pathname).toBe('/one')
  window.history.pushState({ ...window.history.state, idx: window.history.state.idx + 1, own: true }, '')
  const go = window.history.go.bind(window.history)
  let step
  vi.spyOn(window.history, 'go').mockImplementationOnce((n) => { step = () => go(n) })
  stepUnheard(-1)
  await click('two')
  expect([where(), window.location.pathname]).toEqual(['/one', '/one'])
  await act(async () => { step() })
  await waitFor(() => expect(where()).toBe('/two'))
  expect(window.location.pathname).toBe('/two')
  expect(window.history.state.own).toBeUndefined()
})
