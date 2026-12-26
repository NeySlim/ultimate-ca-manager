/** A step the console makes in the history ends on the entry it aims at, whatever the presses made meanwhile, and never for ever. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { stepUnheard, takePops, whenStill } from '../historyGate'

// Entries 0 to 6 numbered as the router numbers them, the page shown on 3; `go` answers as the browser does, when told
let entries, here, asked, heard, release
const arrive = (i) => {
  here = i
  window.dispatchEvent(new PopStateEvent('popstate', { state: entries[i] }))
}
const router = (e) => heard.push(e.state?.idx)
beforeEach(() => {
  vi.useFakeTimers()
  entries = Array.from({ length: 7 }, (_, idx) => ({ idx }))
  here = 3
  asked = []
  heard = []
  vi.spyOn(window.history, 'state', 'get').mockImplementation(() => entries[here])
  vi.spyOn(window.history, 'go').mockImplementation((delta) => { asked.push(delta) })
  window.addEventListener('popstate', router)
})
afterEach(() => {
  release?.()
  release = null
  vi.runAllTimers()
  window.removeEventListener('popstate', router)
  vi.restoreAllMocks()
  vi.useRealTimers()
})

describe('stepUnheard', () => {
  it('is made at the entry aimed at, unheard; the next press is heard', () => {
    const then = vi.fn()
    here = 2
    stepUnheard(1, then)
    arrive(3)
    expect(then).toHaveBeenCalledTimes(1)
    arrive(2)
    expect([asked, heard]).toEqual([[1], [2]])
  })

  it.each([['further', 1, 2], ['the other way', 5, -2]])('a press that took its place, %s, is not taken for it: the step is made again', (_name, at, delta) => {
    const then = vi.fn()
    here = 2
    stepUnheard(1, then)
    arrive(at)
    expect(then).not.toHaveBeenCalled()
    vi.advanceTimersByTime(150)
    expect(asked).toEqual([1, delta])
    arrive(3)
    expect(then).toHaveBeenCalledTimes(1)
    vi.runAllTimers()
    expect([asked, heard]).toEqual([[1, delta], []])
  })

  it('its own answer, come after such a press, still ends it: nothing is made twice', () => {
    here = 2
    stepUnheard(1)
    arrive(1)
    arrive(3)
    vi.runAllTimers()
    expect([asked, heard]).toEqual([[1], []])
  })

  it('never answered, it is tried three times more, then the page follows the address, once', () => {
    const then = vi.fn()
    here = 2
    stepUnheard(1, then)
    vi.runAllTimers()
    expect(asked).toEqual([1, 1, 1, 1])
    expect(heard).toEqual([2])
    expect(then).toHaveBeenCalledTimes(1)
    arrive(1)
    expect(heard).toEqual([2, 1])
  })

  it('from a page the router did not number, the first answer is taken, and nothing waits', () => {
    const then = vi.fn()
    entries[3] = null
    stepUnheard(-1, then)
    vi.runAllTimers()
    expect(asked).toEqual([-1])
    arrive(2)
    expect(then).toHaveBeenCalledTimes(1)
    expect(heard).toEqual([])
  })

  it('a press that lands on an entry of no number is a press like another', () => {
    entries[1] = { key: 'x' }
    const take = vi.fn(() => false)
    release = takePops(take)
    here = 2
    stepUnheard(1)
    arrive(1)
    expect(take).toHaveBeenCalledTimes(1)
    expect(heard).toEqual([undefined])
    vi.runAllTimers()
    expect(asked).toEqual([1])
  })
})

describe('the menu\'s entry with no menu over the page', () => {
  beforeEach(() => { entries[4] = { idx: 4, menuDrawer: true } })
  it('is left by a step like another: a page asked for waits for it, and the page under it is heard', () => {
    const go = vi.fn()
    arrive(4)
    expect([asked, heard]).toEqual([[-1], []])
    whenStill(go)
    expect(go).not.toHaveBeenCalled()
    arrive(3)
    expect(heard).toEqual([3])
    expect(go).toHaveBeenCalledTimes(1)
  })
  it('reached from another page, the page under it opens, its form asked first', () => {
    const take = vi.fn(() => false)
    release = takePops(take)
    here = 1
    arrive(4)
    expect(take).not.toHaveBeenCalled()
    arrive(3)
    expect([take.mock.calls.length, heard]).toEqual([1, [3]])
  })
})

describe('whenStill', () => {
  it('waits for the step under way, and for none otherwise', () => {
    const go = vi.fn()
    whenStill(go)
    expect(go).toHaveBeenCalledTimes(1)
    here = 2
    stepUnheard(1)
    whenStill(go)
    arrive(1)
    expect(go).toHaveBeenCalledTimes(1)
    vi.advanceTimersByTime(150)
    arrive(3)
    expect(go).toHaveBeenCalledTimes(2)
  })

  it('is not held for ever by a step of no number the browser never answers', () => {
    const go = vi.fn()
    entries[3] = null
    stepUnheard(-1)
    whenStill(go)
    expect(go).not.toHaveBeenCalled()
    vi.runAllTimers()
    expect(go).toHaveBeenCalledTimes(1)
  })
})
