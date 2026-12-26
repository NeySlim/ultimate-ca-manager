/**
 * The actions of an object in a list: the usual one by its name, the others in a menu named after the
 * object. action: { id, icon, label, onClick, write, disabled, danger }; the dangerous ones come last, apart.
 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Icon, IconBtn } from '../atelier'
import './settings.css'

const EDGE = 8

/** Under its button, at its right edge, above it when the window has no room below. */
function place(button, menu) {
  const b = button.getBoundingClientRect()
  const { offsetWidth: w, offsetHeight: h } = menu
  const below = window.innerHeight - b.bottom - EDGE
  menu.style.left = `${Math.max(EDGE, Math.min(b.right - w, window.innerWidth - w - EDGE))}px`
  menu.style.top = `${below >= h + 4 || b.top < h ? b.bottom + 4 : b.top - h - 4}px`
}

function RowMenu({ name, items }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const root = useRef(null)
  const button = useRef(null)
  const menu = useRef(null)
  const entries = () => [...(menu.current?.querySelectorAll('[role=menuitem]:not([disabled])') || [])]
  const close = (back) => { setOpen(false); if (back) button.current?.focus() }

  // In the top layer: a scrolling table neither clips it nor holds it
  useLayoutEffect(() => {
    if (!open) return undefined
    const el = menu.current
    el.showPopover?.()
    place(button.current, el)
    entries()[0]?.focus({ preventScroll: true })
    return () => { if (el.isConnected) el.hidePopover?.() }
  }, [open])
  useEffect(() => {
    if (!open) return undefined
    const away = (e) => { if (!root.current?.contains(e.target)) setOpen(false) }
    const gone = () => setOpen(false)
    document.addEventListener('pointerdown', away)
    window.addEventListener('scroll', gone, true)
    window.addEventListener('resize', gone)
    return () => {
      document.removeEventListener('pointerdown', away)
      window.removeEventListener('scroll', gone, true)
      window.removeEventListener('resize', gone)
    }
  }, [open])

  const onKeyDown = (e) => {
    if (!open) return
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(true); return }
    if (e.key === 'Tab') { setOpen(false); return }
    const list = entries()
    const i = list.indexOf(document.activeElement)
    const to = { ArrowDown: (i + 1) % list.length, ArrowUp: (i - 1 + list.length) % list.length, Home: 0, End: list.length - 1 }[e.key]
    if (to === undefined) return
    e.preventDefault()
    list[to]?.focus()
  }
  const safe = items.filter((a) => !a.danger)
  const danger = items.filter((a) => a.danger)
  const entry = (a) => (
    <li key={a.id} role="none">
      <button type="button" role="menuitem" tabIndex={-1} className={a.danger ? 'pop-item danger' : 'pop-item'} data-row-action={a.id} data-write={a.write ? '' : undefined}
        disabled={a.disabled || undefined} onClick={() => { close(true); a.onClick() }}>
        <Icon name={a.icon} />{a.label}
      </button>
    </li>
  )
  return (
    <span className="row-menu" ref={root} onKeyDown={onKeyDown}>
      <IconBtn ref={button} icon="more" label={t('settings.actionsFor', { name })} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)} />
      <ul className="pop-menu" role="menu" aria-label={t('settings.actionsFor', { name })} popover="manual" ref={menu} hidden={!open}>
        {open && <>{safe.map(entry)}{safe.length > 0 && danger.length > 0 && <li role="separator" className="pop-sep" />}{danger.map(entry)}</>}
      </ul>
    </span>
  )
}

export default function RowActions({ name, main, more = [] }) {
  const items = more.filter(Boolean)
  return (
    <span className="row-actions object-actions" onClick={(e) => e.stopPropagation()} role="presentation">
      {main && <Btn icon={main.icon} write={main.write || undefined} disabled={main.disabled || undefined} aria-label={`${main.label} ${name}`} data-row-action={main.id} onClick={main.onClick}>{main.label}</Btn>}
      {items.length > 0 && <RowMenu name={name} items={items} />}
    </span>
  )
}
