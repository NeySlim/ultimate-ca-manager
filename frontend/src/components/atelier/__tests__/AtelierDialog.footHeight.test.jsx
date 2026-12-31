/**
 * The sticky actions at a dialog's foot: their height is set on the dialog (--modal-foot), so that
 * scroll-padding-bottom keeps a focused field above them, and followed as they grow or appear.
 */
import { useState } from 'react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, act, fireEvent } from '@testing-library/react'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k) => k }) }))

import { AtelierDialog } from '../AtelierDialog'

// Each observed foot reports the height its data-h says, as the browser's ResizeObserver would
const observers = []
class FakeResizeObserver {
  constructor(callback) { this.callback = callback; this.targets = new Set(); observers.push(this) }
  observe(el) { this.targets.add(el); this.fire() }
  unobserve(el) { this.targets.delete(el) }
  disconnect() { this.targets.clear(); this.disconnected = true }
  fire() { this.callback([...this.targets].map((target) => ({ target })), this) }
}
const resize = () => act(() => { for (const o of observers) o.fire() })

// The tree observers made, each marked when it is disconnected
const trees = []
const RealMutationObserver = global.MutationObserver
class RecordingMutationObserver extends RealMutationObserver {
  constructor(callback) { super(callback); this.disconnected = false; trees.push(this) }
  disconnect() { this.disconnected = true; super.disconnect() }
}

let previous
beforeEach(() => {
  previous = global.ResizeObserver
  global.ResizeObserver = FakeResizeObserver
  global.MutationObserver = RecordingMutationObserver
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function rect() {
    const h = Number(this.dataset?.h || 0)
    return { x: 0, y: 0, top: 0, left: 0, right: 0, bottom: h, width: 0, height: h, toJSON() {} }
  })
})
afterEach(() => {
  global.ResizeObserver = previous
  global.MutationObserver = RealMutationObserver
  observers.length = 0
  trees.length = 0
  vi.restoreAllMocks()
})

const dialog = () => document.querySelector('dialog')
const foot = () => dialog().style.getPropertyValue('--modal-foot')

describe('the dialog foot', () => {
  it('sets the height of the sticky actions on the dialog, and follows it', async () => {
    render(
      <AtelierDialog title="D" onClose={() => {}}>
        <form><input aria-label="a" /><div className="modal-actions" data-h="67"><button type="submit">OK</button></div></form>
      </AtelierDialog>,
    )
    expect(foot()).toBe('67px')
    document.querySelector('.modal-actions').dataset.h = '113.4'
    await resize()
    expect(foot()).toBe('114px')
  })

  it('finds actions that appear later, and forgets them when they go', async () => {
    function Late() {
      const [shown, setShown] = useState(false)
      return (
        <AtelierDialog title="D" onClose={() => {}}>
          <button type="button" onClick={() => setShown((s) => !s)}>toggle</button>
          {shown && <div className="modal-actions" data-h="58"><button type="button">OK</button></div>}
        </AtelierDialog>
      )
    }
    render(<Late />)
    expect(foot()).toBe('')
    fireEvent.click(document.querySelector('button[type="button"]:not([data-action])'))
    await act(() => new Promise((r) => setTimeout(r, 0)))
    expect(foot()).toBe('58px')
    fireEvent.click(document.querySelector('button[type="button"]:not([data-action])'))
    await act(() => new Promise((r) => setTimeout(r, 0)))
    expect(foot()).toBe('')
  })

  it('leaves actions that are not the last of the body alone', () => {
    render(
      <AtelierDialog title="D" onClose={() => {}}>
        <div className="modal-actions" data-h="40"><button type="button">OK</button></div>
        <p>after</p>
      </AtelierDialog>,
    )
    expect(foot()).toBe('')
  })

  it('stops every observer when the dialog goes', () => {
    const { unmount } = render(
      <AtelierDialog title="D" onClose={() => {}}>
        <div className="modal-actions" data-h="40"><button type="button">OK</button></div>
      </AtelierDialog>,
    )
    // The foot's own, and the one that keeps a refusal in view
    expect(observers).toHaveLength(2)
    expect(trees.length).toBeGreaterThan(0)
    expect(observers.some((o) => o.disconnected)).toBe(false)
    unmount()
    expect(observers.every((o) => o.disconnected)).toBe(true)
    expect(trees.every((tree) => tree.disconnected)).toBe(true)
  })
})
