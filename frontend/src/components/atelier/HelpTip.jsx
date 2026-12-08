/**
 * The « ? » beside a label and the bubble it opens: on hover, on keyboard focus, or on a click
 * that pins it until a second click, Escape or a click elsewhere. The text stays in the DOM under
 * its id while closed, so the control that names it (aria-describedby) is read without opening it.
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { textOf } from './hintRule'

const GAP = 6
const EDGE = 8

/** The room the bubble may take: its dialog when it sits in one, else the window. */
function boundsOf(el) {
  const vw = window.innerWidth || document.documentElement.clientWidth
  const vh = window.innerHeight || document.documentElement.clientHeight
  const d = el.closest('dialog')?.getBoundingClientRect()
  return d && d.width > 0
    ? { left: Math.max(d.left, 0), top: Math.max(d.top, 0), right: Math.min(d.right, vw), bottom: Math.min(d.bottom, vh) }
    : { left: 0, top: 0, right: vw, bottom: vh }
}

/**
 * Under the button when it fits there (or has more room than above), else above; never past the room's
 * edges, even with the button out of it: as wide as the room allows, as high as the side it opens on,
 * scrolling beyond.
 */
function place(btn, bubble) {
  const room = boundsOf(btn)
  bubble.style.setProperty('--help-tip-room', `${Math.max(room.right - room.left - 2 * EDGE, 0)}px`)
  bubble.style.maxHeight = ''
  bubble.style.overflowY = ''
  bubble.style.left = '0px'
  bubble.style.top = '0px'
  // A fixed bubble inside a transformed ancestor is offset by it: measured at 0,0, then corrected
  const origin = bubble.getBoundingClientRect()
  const b = btn.getBoundingClientRect()
  const w = origin.width
  let h = origin.height
  const below = room.bottom - b.bottom - GAP
  const above = b.top - room.top - GAP
  const down = below >= h + EDGE || below >= above
  const fits = Math.max(Math.min((down ? below : above) - EDGE, room.bottom - room.top - 2 * EDGE), 0)
  if (h > fits) {
    bubble.style.maxHeight = `${fits}px`
    bubble.style.overflowY = 'auto'
    h = fits
  }
  // A button scrolled out of the room drags the bubble to the room's edge, never past it
  const top = Math.min(Math.max(down ? b.bottom + GAP : b.top - GAP - h, room.top + EDGE), room.bottom - EDGE - h)
  const left = Math.min(Math.max(b.left + b.width / 2 - 16, room.left + EDGE), Math.max(room.right - EDGE - w, room.left + EDGE))
  bubble.style.left = `${Math.round(left - origin.left)}px`
  bubble.style.top = `${Math.round(top - origin.top)}px`
  bubble.dataset.side = down ? 'bottom' : 'top'
}

/**
 * id: the id of the text (what aria-describedby names); label: the label it explains, which names
 * the button (« Help: <label> »).
 */
export function HelpTip({ id, label, children, className }) {
  const { t } = useTranslation()
  // null closed, 'peek' while hovered or focused, 'pin' after a click
  const [mode, setMode] = useState(null)
  const root = useRef(null)
  const btn = useRef(null)
  const bubble = useRef(null)
  const open = mode !== null
  const words = textOf(label).trim()
  const name = words ? t('common.helpFor', { label: words }) : t('common.help')

  const reposition = useCallback(() => {
    if (btn.current && bubble.current) place(btn.current, bubble.current)
  }, [])
  useLayoutEffect(() => {
    if (!open) return undefined
    // In the top layer no panel (a backdrop filter, overflow hidden) nor dialog clips or holds it
    const el = bubble.current
    const layered = typeof el?.showPopover === 'function'
    if (layered) el.showPopover()
    reposition()
    // It follows its button: a scroll, a resize, or content loading above that moves it without either
    let at = ''
    let frame = 0
    const follow = () => {
      const b = btn.current?.getBoundingClientRect()
      const now = b ? `${b.left},${b.top},${window.innerWidth},${window.innerHeight}` : ''
      if (now !== at) {
        at = now
        reposition()
      }
      frame = window.requestAnimationFrame(follow)
    }
    frame = window.requestAnimationFrame(follow)
    window.addEventListener('scroll', reposition, true)
    return () => {
      window.cancelAnimationFrame(frame)
      window.removeEventListener('scroll', reposition, true)
      if (layered && el.isConnected) el.hidePopover()
    }
  }, [open, reposition])

  useEffect(() => {
    if (!open) return undefined
    // Escape closes the bubble only: the dialog around it stays open
    const onKey = (e) => {
      if (e.key !== 'Escape') return
      e.preventDefault()
      e.stopPropagation()
      setMode(null)
    }
    const onDown = (e) => { if (!root.current?.contains(e.target)) setMode(null) }
    document.addEventListener('keydown', onKey, true)
    document.addEventListener('pointerdown', onDown, true)
    return () => {
      document.removeEventListener('keydown', onKey, true)
      document.removeEventListener('pointerdown', onDown, true)
    }
  }, [open])

  const peek = () => setMode((m) => m ?? 'peek')
  const unpeek = () => setMode((m) => (m === 'peek' ? null : m))
  return (
    <span className={className ? `help-tip ${className}` : 'help-tip'} ref={root} onMouseEnter={peek} onMouseLeave={unpeek}>
      <button type="button" ref={btn} className="help-tip-btn" aria-expanded={open} aria-controls={id}
        onFocus={peek} onBlur={unpeek} onClick={() => setMode((m) => (m === 'pin' ? null : 'pin'))}>
        <span aria-hidden="true">?</span><span className="sr-only">{name}</span>
      </button>
      <span ref={bubble} id={id} role="tooltip" popover="manual" className={open ? 'help-tip-text open' : 'help-tip-text'}>{children}</span>
    </span>
  )
}

/** A label (or a check line) followed by the « ? » of its hint when `tip`; the label alone otherwise. */
export function WithTip({ tip, id, label, hint, children }) {
  if (!tip) return children
  return <span className="field-head">{children}<HelpTip id={id} label={label}>{hint}</HelpTip></span>
}

export default HelpTip
