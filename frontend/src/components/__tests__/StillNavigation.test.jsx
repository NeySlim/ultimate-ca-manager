/** A page asked for while a step of the console's own is under way opens once it is made, at once otherwise. */
import { afterEach, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { BrowserRouter, Link, useLocation } from 'react-router'
import { StillNavigation } from '../StillNavigation'
import { stepUnheard } from '../../lib/historyGate'

const Where = () => <output data-testid="where">{useLocation().pathname}</output>
const where = () => screen.getByTestId('where').textContent
const click = (name) => act(async () => { fireEvent.click(screen.getByText(name)) })
afterEach(() => { vi.restoreAllMocks(); window.history.replaceState(null, '', '/') })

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
