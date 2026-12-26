/**
 * The « … » menu of a row, a panel or a page head: one button, its actions anchored to it (a sheet at the foot
 * of a phone), grouped use, change, how the panel is shown, danger, danger last. Arrows, Home and End move, Escape and Tab close.
 * It is drawn in the top layer, so that no scrolling region, dock or window cuts it.
 */
import { useCallback, useContext, useId, useLayoutEffect, useRef, useState } from 'react'
import { useMobile } from '../../contexts/MobileContext'
import { useToolbarMenu } from '../list/useToolbarMenu'
import { Icon } from './Icon'
import { IconBtn } from './Btn'
import { HeadingOptionsContext } from './panelMenu'

const GROUPS = ['use', 'edit', 'view', 'danger']
const EDGE = 8
// Without the top layer (an engine before popovers) the layer is only fixed over the page
const topLayer = () => (typeof HTMLElement.prototype.showPopover === 'function' ? 'manual' : undefined)
const groupOf = (a) => (a.danger ? 'danger' : a.group || (a.write ? 'edit' : 'use'))

/** Under the button, its right edge on the button's; above it when there is more room there. */
function place(button, menu) {
  const b = button.getBoundingClientRect()
  const below = window.innerHeight - b.bottom - EDGE - 4
  const above = b.top - EDGE - 4
  menu.style.maxHeight = ''
  const { width, height } = menu.getBoundingClientRect()
  const up = height > below && above > below
  menu.style.maxHeight = `${Math.max(120, up ? above : below)}px`
  menu.style.left = `${Math.max(EDGE, Math.min(b.right - width, window.innerWidth - width - EDGE))}px`
  menu.style.top = up ? 'auto' : `${b.bottom + 4}px`
  menu.style.bottom = up ? `${window.innerHeight - b.top + 4}px` : 'auto'
}

/**
 * @param {object} p
 * @param {Array<{id, icon, label, onClick, danger?, write?, group?: 'use'|'edit', disabled?, title?, checked?}|false>} p.items
 *   an entry `disabled` stays in the arrows' path and says why in `title`, drawn under its name
 *   `write` marks the action for the write guard and puts it among the changes unless `group` says otherwise
 * @param {string} p.label  the button's and the menu's accessible name
 * @param {string} [p.name]  the object, named at the head of the phone's sheet
 * @param {string} [p.note]  one line under the actions
 * Any other prop goes to the button.
 */
export function ActionMenu({ items, label, name, note, quiet = true, ...button }) {
  const { isMobile } = useMobile()
  const [open, setOpen] = useState(false)
  const { buttonRef, menuRef, onButtonKeyDown } = useToolbarMenu(open, setOpen)
  const layer = useRef(null)
  const noteId = useId()
  // In the heading of a detail panel, the panel's options close the list: one « … » for both
  const panel = useContext(HeadingOptionsContext)
  const claim = panel?.claim
  useLayoutEffect(() => claim?.(), [claim])
  const offered = [...items.filter(Boolean), ...(panel?.items || []).map((a) => ({ ...a, group: 'view' }))]

  const close = useCallback(() => { setOpen(false); buttonRef.current?.focus() }, [buttonRef])

  useLayoutEffect(() => {
    if (!open) return undefined
    if (topLayer()) layer.current.showPopover()
    if (isMobile) return undefined
    const settle = () => place(buttonRef.current, layer.current.firstElementChild)
    settle()
    window.addEventListener('resize', settle)
    return () => window.removeEventListener('resize', settle)
  }, [open, isMobile, buttonRef])

  if (!offered.length) return null
  const groups = GROUPS.map((g) => [g, offered.filter((a) => groupOf(a) === g)]).filter(([, list]) => list.length)
  const pick = (action) => { close(); action.onClick?.() }

  return (
    <>
      <IconBtn quiet={quiet} icon="more" label={label} title={false} {...button} ref={buttonRef} aria-haspopup="menu" aria-expanded={open}
        onKeyDown={onButtonKeyDown} onClick={(e) => { e.stopPropagation(); setOpen(!open) }} />
      {open && (
        // The layer takes the click that closes the menu: nothing under it receives it (the keyboard has Escape)
        <div ref={layer} className="action-layer" popover={topLayer()} onClick={(e) => { e.stopPropagation(); if (e.target === layer.current) close() }}>
          <div className={isMobile ? 'action-menu sheet' : 'action-menu'} data-testid="action-menu">
            {isMobile && name && <p className="action-menu-name">{name}</p>}
            <div ref={menuRef} role="menu" tabIndex={-1} aria-label={label} aria-describedby={note ? noteId : undefined}>
              {groups.map(([group, list]) => (
                <div key={group} role="group" data-group={group} aria-label={group === 'view' ? panel.label : undefined}>
                  {group === 'view' && <p className="action-menu-group" aria-hidden="true">{panel.label}</p>}
                  {list.map((a) => (
                    <button key={a.id} type="button" {...(a.checked === undefined ? { role: 'menuitem' } : { role: 'menuitemcheckbox', 'aria-checked': a.checked })} tabIndex={-1} className={a.danger ? 'pop-item danger' : 'pop-item'} data-action={a.id}
                      data-write={a.write ? '' : undefined} aria-disabled={a.disabled ? true : undefined} title={a.title} onClick={() => { if (!a.disabled) pick(a) }}>
                      <Icon name={a.icon} />{a.disabled && a.title ? <span>{a.label}<small className="pop-why" aria-hidden="true">{a.title}</small></span> : a.label}{a.checked && <span className="pop-check"><Icon name="check" /></span>}
                    </button>
                  ))}
                </div>
              ))}
            </div>
            {note && <p id={noteId} className="action-menu-note">{note}</p>}
          </div>
        </div>
      )}
    </>
  )
}

export default ActionMenu
