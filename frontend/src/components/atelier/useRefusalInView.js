/**
 * A refusal drawn in a dialog is read without scrolling. The actions stay at the dialog's foot, so what
 * answers them may be drawn under that foot or out of the window. Once the user has acted, the refusal
 * that appears is brought into view, and kept there while the content around it settles, until the user
 * scrolls, points or types. One met at the opening, or while the user types, leaves the scroll alone.
 */
import { useEffect } from 'react'

// The actions adjust.css keeps at the dialog's foot (sticky): the last of the body, or of its form
export const FOOT = ':scope > .modal-body > .modal-actions:last-child, :scope > .modal-body > form > .modal-actions:last-child'
// What draws a refusal; a `.notice.bad` without a role may be a plain statement, so it counts only as the answer to a sending
const REFUSAL = '[role="alert"], .field-error'
const ANSWER = `${REFUSAL}, .notice.bad`
const SEND = '.modal-actions :is(.primary, .is-primary, .danger, [type="submit"])'
const ACT = 'button, a[href], summary, [role="button"], [role="menuitem"], [role="option"]'
const PICK = 'select, input:is([type="file"], [type="checkbox"], [type="radio"])'
const USES = ['wheel', 'touchmove', 'pointerdown', 'keydown', 'input']
const GAP = 24

export function useRefusalInView(ref) {
  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return undefined
    let sent = false
    let acted = false
    let answered = false
    // Each refusal on screen with its words: one that appears, or says something else, is new
    let known = new Map()
    let held = null
    const shown = new WeakSet()

    const reveal = () => {
      // Among the actions of the foot it is in view already: scrolling to it would only move the form
      if (!held?.isConnected || dialog.querySelector(FOOT)?.contains(held)) return
      const foot = parseFloat(dialog.style.getPropertyValue('--modal-foot')) || 0
      const room = dialog.clientHeight - foot - GAP
      // Taller than the room above the actions: its beginning, the rest follows by scrolling
      held.scrollIntoView?.({ block: room > 0 && held.getBoundingClientRect().height > room ? 'start' : 'nearest' })
    }
    const look = () => {
      // A dialog drawn in this one, above it, keeps its own refusals
      const now = [...dialog.querySelectorAll(ANSWER)].filter((el) => !el.parentElement.closest(ANSWER)
        && el.closest('dialog') === dialog && !el.closest('[hidden], .sr-only') && el.textContent.trim())
      const fresh = acted && now.find((el) => known.get(el) !== el.textContent && (sent || el.matches(REFUSAL)))
      known = new Map(now.map((el) => [el, el.textContent]))
      if (!fresh) return
      held = fresh
      shown.add(fresh)
      answered = sent
      reveal()
    }
    const act = (sending) => {
      acted = true
      sent = sending
      answered = false
      // Sent again: a refusal shown before may be the answer again, word for word; a field error met while typing refuses this sending
      if (sending) for (const el of known.keys()) if (shown.has(el) || el.matches('.field-error')) known.delete(el)
    }
    const onClick = (e) => { const on = e.target.closest?.(ACT); if (on) act(!!on.closest(SEND)) }
    const onSubmit = () => act(true)
    const onChange = (e) => { if (e.target.matches?.(PICK)) act(false) }
    // Typing ends the act, unless its sending still waits for an answer
    const onInput = () => { if (!sent || answered) acted = false }
    const release = () => { held = null }

    look()
    const tree = new MutationObserver(look)
    tree.observe(dialog, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['class', 'role', 'hidden', 'disabled'] })
    const sizes = typeof ResizeObserver === 'function' ? new ResizeObserver(reveal) : null
    sizes?.observe(dialog)
    const body = dialog.querySelector(':scope > .modal-body')
    if (body) sizes?.observe(body)
    for (const type of USES) dialog.addEventListener(type, release, { capture: true, passive: true })
    dialog.addEventListener('input', onInput, true)
    dialog.addEventListener('click', onClick, true)
    dialog.addEventListener('submit', onSubmit, true)
    dialog.addEventListener('change', onChange, true)
    return () => {
      tree.disconnect()
      sizes?.disconnect()
      for (const type of USES) dialog.removeEventListener(type, release, true)
      dialog.removeEventListener('input', onInput, true)
      dialog.removeEventListener('click', onClick, true)
      dialog.removeEventListener('submit', onSubmit, true)
      dialog.removeEventListener('change', onChange, true)
    }
  }, [ref])
}
