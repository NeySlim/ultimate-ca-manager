/**
 * useClipboard is the one copy path (DUP-FE-009), so its two silent gaps are
 * everyone's gaps.
 *
 * The non-secure-context fallback reports success by RETURNING false, never by
 * throwing: a browser that refuses the synthetic copy (no user gesture, a
 * locked-down policy) left the hook answering `true`, and every caller that
 * trusts that answer then tells the operator a challenge or a private key is
 * on the clipboard when it is not.
 *
 * And the "Copied!" reset timer was never cleared on unmount, so closing a
 * detail panel right after a copy left a setState scheduled on a gone tree.
 */
import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useClipboard } from '../useClipboard'

/** jsdom runs on http:// — pin the flag explicitly rather than assume it. */
function setSecureContext(value) {
  Object.defineProperty(window, 'isSecureContext', {
    value, configurable: true, writable: true,
  })
}

const originalExecCommand = document.execCommand

beforeEach(() => {
  setSecureContext(false)
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.useRealTimers()
  document.execCommand = originalExecCommand
})

describe('useClipboard fallback honesty', () => {
  it('answers false when execCommand refuses the copy', async () => {
    const execCommand = vi.fn(() => false)
    document.execCommand = execCommand

    const { result } = renderHook(() => useClipboard())
    let answered
    await act(async () => { answered = await result.current.copy('challenge', 'k') })

    expect(execCommand).toHaveBeenCalledWith('copy')
    expect(answered).toBe(false)
    // …and no "Copied!" badge for a copy that never happened.
    expect(result.current.isCopied('k')).toBe(false)
  })

  it('copies from inside the open dialog, the page beside a modal one being inert', async () => {
    document.body.innerHTML = '<dialog open><button>copy</button></dialog>'
    document.querySelector('button').focus()
    let host
    document.execCommand = vi.fn(() => { host = document.querySelector('textarea').parentElement; return true })
    const { result } = renderHook(() => useClipboard())
    await act(async () => { await result.current.copy('secret') })
    expect(host).toBe(document.querySelector('dialog'))
    expect(document.querySelector('textarea')).toBeNull()
    document.body.innerHTML = ''
  })

  it('still answers true, and flags the key, when execCommand accepts', async () => {
    document.execCommand = vi.fn(() => true)

    const { result } = renderHook(() => useClipboard())
    let answered
    await act(async () => { answered = await result.current.copy('challenge', 'k') })

    expect(answered).toBe(true)
    expect(result.current.isCopied('k')).toBe(true)
  })

  it('leaves the textarea it borrowed out of the document either way', async () => {
    document.execCommand = vi.fn(() => false)

    const { result } = renderHook(() => useClipboard())
    await act(async () => { await result.current.copy('challenge') })

    expect(document.querySelectorAll('textarea')).toHaveLength(0)
  })
})

describe('useClipboard timer ownership', () => {
  it('cancels the pending reset when the component unmounts', async () => {
    vi.useFakeTimers()
    document.execCommand = vi.fn(() => true)

    // A distinctive delay so the hook's own timer is identifiable among the
    // ones React's scheduler also books.
    const RESET_MS = 1234
    const setSpy = vi.spyOn(globalThis, 'setTimeout')

    const { result, unmount } = renderHook(() => useClipboard(RESET_MS))
    await act(async () => { await result.current.copy('pem') })

    const index = setSpy.mock.calls.findIndex(([, delay]) => delay === RESET_MS)
    expect(index).toBeGreaterThanOrEqual(0)
    const timerId = setSpy.mock.results[index].value

    const clearSpy = vi.spyOn(globalThis, 'clearTimeout')
    unmount()
    expect(clearSpy.mock.calls.map(([id]) => id)).toContain(timerId)
  })
})

describe('useClipboard copyLater: a secret still to be fetched', () => {
  const realItem = window.ClipboardItem
  const setClipboard = (value) => Object.defineProperty(navigator, 'clipboard', { value, configurable: true, writable: true })
  afterEach(() => { setClipboard(undefined); window.ClipboardItem = realItem })
  const later = async (load) => {
    const { result } = renderHook(() => useClipboard())
    let answered
    await act(async () => { answered = await result.current.copyLater(load, 'k') })
    return { answered, flagged: result.current.isCopied('k') }
  }

  it('fetches nothing without the clipboard API, and borrows no field', async () => {
    setClipboard({ writeText: vi.fn() })
    document.execCommand = vi.fn(() => true)
    const load = vi.fn()
    expect(await later(load)).toEqual({ answered: false, flagged: false })
    expect(load).not.toHaveBeenCalled()
    expect(document.execCommand).not.toHaveBeenCalled()
  })

  it('writes the text once read where the browser has no clipboard item', async () => {
    setSecureContext(true)
    window.ClipboardItem = undefined
    const writeText = vi.fn(async () => {})
    setClipboard({ writeText })
    expect(await later(async () => 'secret')).toEqual({ answered: true, flagged: true })
    expect(writeText).toHaveBeenCalledWith('secret')
  })

  it('throws the refusal of the server, not the one the browser makes of it', async () => {
    setSecureContext(true)
    window.ClipboardItem = class { constructor(parts) { this.parts = parts } }
    setClipboard({ write: vi.fn(async ([item]) => { await item.parts['text/plain'].catch(() => { throw new DOMException('no data', 'DataError') }) }) })
    await expect(later(async () => { throw new Error('kept key') })).rejects.toThrow('kept key')
  })

  it('answers false when the browser refuses the write', async () => {
    setSecureContext(true)
    window.ClipboardItem = class {}
    setClipboard({ write: vi.fn(async () => { throw new DOMException('denied', 'NotAllowedError') }) })
    expect(await later(async () => 'secret')).toEqual({ answered: false, flagged: false })
  })
})

describe('useClipboard copyLater: the last copy started is the one kept', () => {
  const realItem = window.ClipboardItem
  const setClipboard = (value) => Object.defineProperty(navigator, 'clipboard', { value, configurable: true, writable: true })
  const textOf = (blob) => new Promise((done) => { const r = new FileReader(); r.onload = () => done(r.result); r.readAsText(blob) })
  const held = () => { let give; const text = new Promise((done) => { give = done }); return { load: () => text, give } }
  const settle = () => act(async () => { for (let i = 0; i < 5; i += 1) await new Promise((done) => setTimeout(done, 0)) })
  let board, landing
  beforeEach(() => {
    board = []
    landing = null
    setSecureContext(true)
    window.ClipboardItem = class { constructor(parts) { this.parts = parts } }
    setClipboard({
      // The first text reaches the clipboard a while after the browser was given it (`landing`)
      write: vi.fn(async ([item]) => { const text = await textOf(await item.parts['text/plain']); const wait = landing; landing = null; await wait; board.push(text) }),
      writeText: vi.fn(async (text) => { board.push(text) }),
    })
  })
  afterEach(() => { setClipboard(undefined); window.ClipboardItem = realItem })
  const start = (hook, load, key) => { const run = {}; act(() => { hook.current.copyLater(load, key).then((v) => { run.answer = v }, (e) => { run.error = e }) }); return run }

  it('gives up a secret still awaited when its component goes', async () => {
    const a = held()
    const { result, unmount } = renderHook(() => useClipboard())
    const first = start(result, a.load, 'a')
    unmount()
    a.give('A')
    await settle()
    expect(board).toEqual([])
    expect(first).toEqual({ answer: null })
  })

  it.each([
    ['a secret', (hook) => hook.current.copyLater(async () => 'B', 'b')],
    ['a text', (hook) => hook.current.copy('B', 'b')],
  ])('gives it up when another component copies %s, and marks the other alone', async (_name, copyB) => {
    const a = held()
    const one = renderHook(() => useClipboard()).result
    const two = renderHook(() => useClipboard()).result
    const first = start(one, a.load, 'a')
    await act(async () => { expect(await copyB(two)).toBe(true) })
    a.give('A')
    await settle()
    expect(board).toEqual(['B'])
    expect(first).toEqual({ answer: null })
    expect([one.current.isCopied('a'), two.current.isCopied('b')]).toEqual([false, true])
  })

  it('gives it up when the user copies from the page', async () => {
    const a = held()
    const { result } = renderHook(() => useClipboard())
    const first = start(result, a.load, 'a')
    act(() => { document.dispatchEvent(new Event('copy')) })
    a.give('A')
    await settle()
    expect(board).toEqual([])
    expect(first).toEqual({ answer: null })
  })

  it.each([
    ['a secret', (hook) => hook.current.copyLater(async () => 'B', 'b')],
    ['a text', (hook) => hook.current.copy('B', 'b')],
  ])('writes %s after the one the browser already holds, which is not said copied', async (_name, copyB) => {
    let land
    landing = new Promise((done) => { land = done })
    const { result } = renderHook(() => useClipboard())
    const first = start(result, async () => 'A', 'a')
    await settle()
    let second
    act(() => { copyB(result).then((v) => { second = v }) })
    await settle()
    land()
    await settle()
    expect(board).toEqual(['A', 'B'])
    expect([first.answer, second]).toEqual([null, true])
    expect(result.current.isCopied('b')).toBe(true)
  })

  it('drops a secret that waits for its turn when a third copy starts', async () => {
    let land
    landing = new Promise((done) => { land = done })
    const { result } = renderHook(() => useClipboard())
    start(result, async () => 'A', 'a')
    await settle()
    const second = start(result, async () => 'B', 'b')
    await settle()
    act(() => { result.current.copy('C', 'c') })
    land()
    await settle()
    expect(board).toEqual(['A', 'C'])
    expect(second).toEqual({ answer: null })
  })

  it('says nothing of a refusal of the server once given up', async () => {
    let refuse
    const { result } = renderHook(() => useClipboard())
    const first = start(result, () => new Promise((_, no) => { refuse = no }), 'a')
    await act(async () => { await result.current.copy('B', 'b') })
    refuse(new Error('403'))
    await settle()
    expect(first).toEqual({ answer: null })
  })
})
