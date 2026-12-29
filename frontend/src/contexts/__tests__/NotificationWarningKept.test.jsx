/**
 * A passing warning keeps its time on screen: a success or an information raised after it (the answer of
 * the same action, an event of the server) waits for its end, and another warning or an error covers it
 * without using up its delay.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render } from '@testing-library/react'

import { NotificationProvider, useNotification } from '../NotificationContext'

let api
function Probe() {
  api = useNotification()
  return null
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  render(<NotificationProvider><Probe /></NotificationProvider>)
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.useRealTimers()
})

const line = () => document.getElementById('toast')
const raise = (type, ...args) => act(async () => { api[type](...args) })
const wait = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

describe('a passing warning', () => {
  it.each(['showSuccess', 'showInfo'])('is not replaced by %s, which comes after it for its own time', async (type) => {
    await raise('showWarning', 'The revocation is not published.')
    await wait(20)
    await raise(type, 'Certificate revoked: CN=a')
    expect(line()).toHaveTextContent('The revocation is not published.')
    await wait(4500)
    expect(line()).toHaveTextContent('The revocation is not published.')
    await wait(600)
    expect(line()).toHaveTextContent('Certificate revoked: CN=a')
    await wait(4500)
    expect(line()).toHaveTextContent('Certificate revoked: CN=a')
    await wait(700)
    expect(line()).not.toHaveClass('visible')
  })

  it('is followed by the newest of the messages that waited, not by each in turn', async () => {
    await raise('showWarning', 'Not published.')
    for (const n of [1, 2, 3]) await raise('showSuccess', `Certificate ${n} revoked.`)
    expect(line()).toHaveTextContent('Not published.')
    await wait(5100)
    expect(line()).toHaveTextContent('Certificate 3 revoked.')
    await wait(5100)
    expect(line()).not.toHaveClass('visible')
  })

  it.each(['showWarning', 'showError'])('covered by %s, comes back with the time it had left', async (type) => {
    await raise('showWarning', 'The parent CA is offline.')
    await wait(1000)
    await raise(type, 'Other certificates of this key are still accepted.')
    expect(line()).toHaveTextContent('Other certificates of this key are still accepted.')
    await wait(5100)
    expect(line()).toHaveTextContent('The parent CA is offline.')
    await wait(3500)
    expect(line()).toHaveTextContent('The parent CA is offline.')
    await wait(700)
    expect(line()).not.toHaveClass('visible')
  })

  it('gives its place when it is closed, and pauses under the pointer with what waits', async () => {
    await raise('showWarning', 'Not published.')
    await raise('showSuccess', 'Revoked.')
    fireEvent.pointerMove(line(), { clientX: 10, clientY: 10 })
    await wait(20000)
    expect(line()).toHaveTextContent('Not published.')
    fireEvent.pointerLeave(line())
    await act(async () => { fireEvent.keyDown(document.body, { key: 'Escape' }) })
    expect(line()).toHaveTextContent('Revoked.')
    await wait(5100)
    expect(line()).not.toHaveClass('visible')
  })

  it('stays apart from a message raised in the same millisecond', async () => {
    vi.spyOn(Math, 'random').mockReturnValue(0.5)
    vi.setSystemTime(Date.now())
    act(() => { api.showWarning('Not published.'); api.showSuccess('Revoked.') })
    await wait(5100)
    expect(line()).toHaveTextContent('Revoked.')
  })
})

describe('an event of the server', () => {
  it.each(['showWarning', 'showInfo'])('waits behind the warning of what the user just did (%s)', async (type) => {
    await raise('showWarning', 'The revocation is not published.')
    for (const n of [1, 2, 3]) await raise(type, `Certificate revoked: CN=${n}`, { event: true })
    expect(line()).toHaveTextContent('The revocation is not published.')
    await wait(5100)
    expect(line()).toHaveTextContent('Certificate revoked: CN=3')
    await wait(5100)
    expect(line()).not.toHaveClass('visible')
  })

  it('takes the place of an older event at once: a burst does not queue', async () => {
    for (const n of [1, 2, 3]) await raise('showWarning', `Certificate revoked: CN=${n}`, { event: true })
    expect(line()).toHaveTextContent('Certificate revoked: CN=3')
    await wait(5100)
    expect(line()).not.toHaveClass('visible')
  })

  it('that is an error shows at once', async () => {
    await raise('showWarning', 'Not published.')
    await raise('showError', 'CA revoked: Root', { event: true })
    expect(line()).toHaveTextContent('CA revoked: Root')
  })
})

it('a warning that stays gives way to a passing message and comes back: nothing of it is lost', async () => {
  await raise('showWarning', 'Restart needed.', 0)
  await raise('showSuccess', 'Saved.')
  expect(line()).toHaveTextContent('Saved.')
  await wait(5100)
  expect(line()).toHaveTextContent('Restart needed.')
})

describe('a message that stays, raised over a passing warning', () => {
  const cover = async () => {
    await raise('showWarning', 'Not published.')
    await wait(1000)
    await raise('showError', 'Update failed.', { duration: 0, action: { label: 'Retry', onClick: () => {} } })
    await wait(60000)
    expect(line()).toHaveTextContent('Update failed.')
  }

  it.each(['showSuccess', 'showInfo'])('does not hold back %s, and stays under it', async (type) => {
    await cover()
    await raise(type, 'Saved.')
    expect(line()).toHaveTextContent('Saved.')
    await wait(5100)
    expect(line()).toHaveTextContent('Update failed.')
  })

  it('is followed by the newest of the messages, not by each in turn, and the warning keeps its time', async () => {
    await cover()
    for (const n of [1, 2, 3]) await raise('showSuccess', `Certificate ${n} renewed.`)
    expect(line()).toHaveTextContent('Certificate 3 renewed.')
    await wait(5100)
    expect(line()).toHaveTextContent('Update failed.')
    await act(async () => { fireEvent.keyDown(document.body, { key: 'Escape' }) })
    expect(line()).toHaveTextContent('Not published.')
    await wait(3500)
    expect(line()).toHaveTextContent('Not published.')
    await wait(700)
    expect(line()).not.toHaveClass('visible')
  })

  it('leaves its time to what waited behind the warning before it', async () => {
    await raise('showWarning', 'Not published.')
    await raise('showSuccess', 'Revoked.')
    await raise('showError', 'Update failed.', 0)
    await wait(60000)
    await act(async () => { fireEvent.keyDown(document.body, { key: 'Escape' }) })
    expect(line()).toHaveTextContent('Not published.')
    await wait(5100)
    expect(line()).toHaveTextContent('Revoked.')
  })
})
