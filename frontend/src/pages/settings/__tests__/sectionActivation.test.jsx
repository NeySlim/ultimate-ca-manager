/**
 * The frames in view load once the named section is complete or the user moves; a named section
 * that never answers holds them back no longer than a short delay.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, act } from '@testing-library/react'
import { useSectionActivation, GATE_FALLBACK_MS } from '../sectionActivation'

let activation
function Probe({ open }) {
  activation = useSectionActivation({ ids: ['named', 'below'], target: 'named', open, frameId: (id) => `f-${id}` })
  return null
}

describe('section activation', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    // Without an observer every frame counts as in view
    vi.stubGlobal('IntersectionObserver', undefined)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.useRealTimers()
  })

  it('a named section that never answers lets the frames in view load after the delay', () => {
    const open = vi.fn((id) => (id === 'named' ? [new Promise(() => {})] : []))
    render(<Probe open={open} />)
    act(() => { activation.settle('named') })
    expect(activation.active.has('below')).toBe(false)
    act(() => { vi.advanceTimersByTime(GATE_FALLBACK_MS - 100) })
    expect(activation.active.has('below')).toBe(false)
    act(() => { vi.advanceTimersByTime(200) })
    expect(activation.active.has('below')).toBe(true)
    expect(open).toHaveBeenCalledWith('below')
  })

  it('the delay is not needed once the named section is complete', async () => {
    const open = vi.fn(() => [])
    render(<Probe open={open} />)
    await act(async () => { await activation.settle('named') })
    expect(activation.active.has('below')).toBe(true)
  })

  it('a section is opened once the reads its opening started have answered', async () => {
    let answer
    const read = new Promise((resolve) => { answer = resolve })
    render(<Probe open={(id) => (id === 'named' ? [read] : [])} />)
    expect(activation.active.has('named')).toBe(true)
    expect(activation.opened.has('named')).toBe(false)
    await act(async () => { answer() })
    expect(activation.opened.has('named')).toBe(true)
  })
})
