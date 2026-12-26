/**
 * The detail panel: dockFrame() of the mockup (the frame, its resize grip, the kept objects with their « +N »
 * menu) and dockBody() (the heading with the object's actions, its section tabs and the panel). It stands at the
 * right of the list; where the two have no room, or once enlarged, it covers the page; the account may put it at
 * the bottom. Its head holds enlarge and close, the rest is in its menu. On a phone it covers the screen as a
 * modal dialog: its close button takes the focus, Tab stays in it and the page behind is inert.
 * Escape closes it from anywhere on the page, unless a dialog or a menu answers Escape itself; on
 * close the focus returns to the row button of the object, else to the control that opened it.
 * Its position, size and fold are the user's one dock preference, the same on every page.
 */
import { useContext, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMobile } from '../../contexts/MobileContext'
import { splitTabs, tabsThatFit } from '../inspector/tabFit'
import { useToolbarMenu } from '../list/useToolbarMenu'
import { Icon } from './Icon'
import { dockPage, heightMax, heightMin, listRoom } from './helpers'
import { DOCK_DEFAULTS, DOCK_WIDTH as WIDTH, DockSideContext, useDockPreference, widthBeside } from './dockSide'

const STEP = 20
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v))
const OWN_ESCAPE = '[role="dialog"][aria-modal="true"]:not(.inspector), dialog[open], [role="alertdialog"], [role="menu"]:not([hidden]), [role="listbox"], [data-radix-popper-content-wrapper]'
const ownLayerOpen = () => [...document.querySelectorAll(OWN_ESCAPE)].some((el) => !el.closest('[hidden]'))
const visible = (el) => el && el.isConnected && el.getClientRects().length > 0
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]'
// What the panel covers is inert while it is open: the page, and on a phone the bar too
const BEHIND = '.skip, .masthead, .shell-banners, .page-content'
/** The width the stage gives its content; no measure (nothing laid out) counts as all the room. */
const stageWidth = (dock) => {
  const stage = dock?.closest('.stage')
  if (!stage?.clientWidth) return Infinity
  const { paddingLeft, paddingRight } = getComputedStyle(stage)
  return stage.clientWidth - (parseFloat(paddingLeft) || 0) - (parseFloat(paddingRight) || 0)
}
const MODAL = 'dialog[open], [role="dialog"][aria-modal="true"], [role="alertdialog"]'

/** The section tabs and the panel of the active object. idPrefix: set where the body is shown twice (a detached window beside the dock), so its ids stay unique. */
export function DockBody({ icon, title, badge, actions, sections, section, onSection, sectionsLabel, busy = false, idPrefix = '', children }) {
  const ref = useRef(null)
  const ids = sections.map(([v]) => v)
  const onKey = (e) => {
    const n = ids.length
    const i = ids.indexOf(section)
    const to = { ArrowRight: (i + 1) % n, ArrowLeft: (i - 1 + n) % n, Home: 0, End: n - 1 }[e.key]
    if (to === undefined) return
    e.preventDefault()
    onSection(ids[to])
    requestAnimationFrame(() => ref.current?.querySelector(`#${idPrefix}tab-${ids[to]}`)?.focus())
  }
  return (
    <div className="dock-body">
      <header className="dock-heading">
        {/* A low window cuts the name short: its tooltip gives it whole */}
        <div className="detail-title"><Icon name={icon} /><h2 title={typeof title === 'string' || typeof title === 'number' ? String(title) : undefined}>{title}</h2>{badge}</div>
        <div className="actions">{actions}</div>
      </header>
      <div ref={ref} className="detail-tabs" role="tablist" aria-label={sectionsLabel}>
        {sections.map(([value, label]) => (
          <button key={value} type="button" role="tab" id={`${idPrefix}tab-${value}`} data-detail-tab={value} aria-selected={section === value}
            aria-controls={`${idPrefix}detail-panel`} tabIndex={section === value ? 0 : -1} onClick={() => onSection(value)} onKeyDown={onKey}>
            {label}
          </button>
        ))}
      </div>
      <div className="detail-panel" id={`${idPrefix}detail-panel`} role="tabpanel" aria-labelledby={`${idPrefix}tab-${section}`} tabIndex={0} aria-busy={busy || undefined}>
        {children}
      </div>
    </div>
  )
}

/** The objects kept open: closable tabs, the active one always shown, those beyond the width in the « +N » menu. */
function OpenTabs({ tabs, activeKey, onSelect, onClose, label, moreTitle, hiddenLabel }) {
  const { t } = useTranslation()
  const strip = useRef(null)
  const more = useRef(null)
  const [avail, setAvail] = useState(0)
  const [min, setMin] = useState(120)
  const [menu, setMenu] = useState(false)
  const { buttonRef, menuRef, onButtonKeyDown } = useToolbarMenu(menu, setMenu)
  // The width the strip and its « +N » button share, followed as the dock resizes (the mockup's fitTabs)
  useLayoutEffect(() => {
    const el = strip.current
    if (!el) return undefined
    const measure = () => {
      setAvail(el.clientWidth + (more.current?.offsetWidth || 0))
      setMin(parseFloat(getComputedStyle(el).getPropertyValue('--tab-min')) || 120)
    }
    measure()
    if (typeof ResizeObserver !== 'function') return undefined
    const ro = new ResizeObserver(measure)
    ro.observe(el.parentElement)
    return () => ro.disconnect()
  }, [])
  const keys = tabs.map((x) => x.key)
  const { shown, hidden } = splitTabs(keys, activeKey, tabsThatFit(avail, min, keys.length))
  const byKey = Object.fromEntries(tabs.map((x) => [x.key, x]))
  useLayoutEffect(() => {
    const el = strip.current
    if (!el) return
    el.classList.remove('tight')
    el.classList.toggle('tight', el.scrollWidth > el.clientWidth)
  })
  useEffect(() => { if (!hidden.length) setMenu(false) }, [hidden.length])
  // A click or the focus elsewhere closes the menu, as the mockup's focusout does
  useEffect(() => {
    if (!menu) return undefined
    const inside = (el) => menuRef.current?.contains(el) || buttonRef.current?.contains(el)
    const away = (e) => { if (!inside(e.target)) setMenu(false) }
    const out = (e) => { if (e.relatedTarget && !inside(e.relatedTarget)) setMenu(false) }
    document.addEventListener('pointerdown', away)
    document.addEventListener('focusout', out)
    return () => { document.removeEventListener('pointerdown', away); document.removeEventListener('focusout', out) }
  }, [menu, menuRef, buttonRef])
  const onKey = (e, key) => {
    if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); onClose(key); return }
    const i = shown.indexOf(key)
    const to = { ArrowRight: (i + 1) % shown.length, ArrowLeft: (i - 1 + shown.length) % shown.length }[e.key]
    if (to === undefined) return
    e.preventDefault()
    onSelect(shown[to])
    requestAnimationFrame(() => strip.current?.querySelector(`[data-active="${CSS.escape(String(shown[to]))}"]`)?.focus())
  }
  return (
    <>
      <div ref={strip} className="open-tabs" aria-label={label}>
        {shown.map((key) => {
          const tab = byKey[key]
          const active = key === activeKey
          return (
            <div key={key} className={active ? 'open-tab active' : 'open-tab'}>
              <button type="button" data-active={key} aria-pressed={active} title={tab.title} onClick={() => onSelect(key)} onKeyDown={(e) => onKey(e, key)}>
                <Icon name={tab.icon} /><span className="tab-name">{tab.title}</span>
              </button>
              <button type="button" className="icon-btn" data-close-tab={key} aria-label={t('inspector.closeTab', { name: tab.title })} onClick={() => onClose(key)}>
                <Icon name="close" />
              </button>
            </div>
          )
        })}
      </div>
      {hidden.length > 0 && (
        <div ref={more} className="tabs-more" id="tabs-more-wrap">
          <button ref={buttonRef} type="button" className="tabs-more-btn" id="tabs-more-btn" aria-haspopup="menu" aria-expanded={menu}
            aria-controls="tabs-menu" title={moreTitle(hidden.length)} onClick={() => setMenu(!menu)} onKeyDown={onButtonKeyDown}>
            +{hidden.length}<span className="sr-only"> {hiddenLabel(hidden.length)}</span><Icon name="down" />
          </button>
          <ul ref={menuRef} className="pop-menu tabs-menu" id="tabs-menu" role="menu" aria-label={label} hidden={!menu}>
            {hidden.map((key) => {
              const tab = byKey[key]
              return (
                <li key={key} role="none">
                  <button type="button" role="menuitem" tabIndex={-1} className="tabs-menu-open" data-active={key} title={tab.title}
                    onClick={() => { onSelect(key); setMenu(false) }}>
                    <Icon name={tab.icon} /><span className="pop-label">{tab.title}</span>{tab.badge}
                  </button>
                  <button type="button" role="menuitem" tabIndex={-1} className="icon-btn tabs-menu-close" data-close-tab={key}
                    aria-label={t('inspector.closeTab', { name: tab.title })} onClick={() => onClose(key)}>
                    <Icon name="close" />
                  </button>
                </li>
              )
            })}
          </ul>
        </div>
      )}
    </>
  )
}

/** What the panel can do besides growing and closing; an item: { id, icon, label, onClick, checked? }. */
function PanelMenu({ items }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const { buttonRef, menuRef, onButtonKeyDown } = useToolbarMenu(open, setOpen)
  useEffect(() => {
    if (!open) return undefined
    const away = (e) => { if (!menuRef.current?.contains(e.target) && !buttonRef.current?.contains(e.target)) setOpen(false) }
    document.addEventListener('pointerdown', away)
    return () => document.removeEventListener('pointerdown', away)
  }, [open, menuRef, buttonRef])
  if (!items.length) return null
  const run = (item) => { setOpen(false); buttonRef.current?.focus(); item.onClick() }
  return (
    <div className="pop-wrap">
      <button ref={buttonRef} type="button" className="icon-btn" data-action="dock-menu" aria-haspopup="menu" aria-expanded={open}
        aria-controls="dock-menu" aria-label={t('inspector.panelMenu')} title={t('inspector.panelMenu')} onClick={() => setOpen(!open)} onKeyDown={onButtonKeyDown}>
        <Icon name="more" />
      </button>
      <ul ref={menuRef} className="pop-menu" id="dock-menu" role="menu" aria-label={t('inspector.panelMenu')} hidden={!open}>
        {items.map((item) => (
          <li key={item.id} role="none">
            <button type="button" tabIndex={-1} className="pop-item" data-action={item.id} onClick={() => run(item)}
              {...(item.checked === undefined ? { role: 'menuitem' } : { role: 'menuitemcheckbox', 'aria-checked': item.checked })}>
              <Icon name={item.icon} /><span className="pop-label">{item.label}</span>
              {item.checked !== undefined && <span className="pop-check"><Icon name="check" /></span>}
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}

/**
 * @param {object} p
 * @param {string} p.label  the dock's name (« Detail: Templates »)
 * @param {string} p.tabsLabel  the name of the kept objects' tabs
 * @param {Array<{key, title, icon, badge?}>} p.tabs  the open object; with `onCloseTab` there may be several, drawn as tabs
 * @param {string} p.activeKey
 * @param {() => void} p.onClose
 * @param {() => void} [p.onDetach]  opens the active object in a detached window
 * @param {boolean} [p.kept] @param {() => void} [p.onKeep]  the active object stays open when another opens
 * @param {import('react').ReactNode} p.children  a DockBody
 */
export function Dock({ label, tabsLabel, tabs, activeKey, onSelectTab, onCloseTab, onClose, onDetach, kept = false, onKeep, children }) {
  const { t } = useTranslation()
  const { isMobile } = useMobile()
  const setZoneSide = useContext(DockSideContext)
  const ref = useRef(null)
  const { height: stored, width: storedW, position, collapsed, setCollapsed, setGeometry } = useDockPreference()
  const [stage, setStage] = useState(Infinity)
  // Enlarged over the page, for as long as the panel is open
  const [grown, setGrown] = useState(false)
  const [drag, setDrag] = useState(null)
  // What the page's list leaves the bottom dock (listRoom); the stored height is held to it on screen, never rewritten
  const [room, setRoom] = useState(Infinity)
  const beside = widthBeside(stage)
  const atRight = position !== 'bottom'
  const cover = !isMobile && (grown || (atRight && !beside))
  const right = atRight && !cover && !isMobile
  const bottom = !atRight && !cover && !isMobile
  const folded = collapsed && bottom
  const height = clamp(drag ?? (Number(stored) || DOCK_DEFAULTS.height), heightMin(room), heightMax(room))
  const width = clamp(drag ?? (Number(storedW) || DOCK_DEFAULTS.width), WIDTH[0], beside || WIDTH[1])
  const side = cover ? 'cover' : right ? 'right' : null
  const opener = useRef(typeof document !== 'undefined' ? document.activeElement : null)
  const active = useRef(activeKey)
  active.current = activeKey
  const close = useRef(onClose)
  close.current = onClose

  // Read again after each render (rows arriving, another object) and on each resize of the stage or the page's parts
  // eslint-disable-next-line react-hooks/exhaustive-deps -- every render; set only on a change
  useLayoutEffect(() => {
    setStage(stageWidth(ref.current))
    setRoom(bottom ? listRoom(ref.current) : Infinity)
  })
  useEffect(() => {
    const dock = ref.current
    const box = dock?.closest('.stage')
    if (!box || typeof ResizeObserver === 'undefined') return undefined
    const observer = new ResizeObserver(() => {
      setStage(stageWidth(dock))
      if (bottom) setRoom(listRoom(dock))
    })
    observer.observe(box)
    if (bottom) for (const el of dockPage(dock)?.children || []) observer.observe(el)
    return () => observer.disconnect()
  }, [bottom])
  useLayoutEffect(() => {
    setZoneSide?.(side)
    return () => setZoneSide?.(null)
  }, [side, setZoneSide])

  // A module object opened unfolds the dock (the mockup's openItem()); Certificates unfold in openEntity
  useEffect(() => {
    if (!onCloseTab) setCollapsed(false)
  }, [activeKey]) // eslint-disable-line react-hooks/exhaustive-deps

  // Over the page the panel holds the focus: on a phone always, else when it was on what is now covered
  const over = isMobile || cover
  useLayoutEffect(() => {
    if (!over) return
    const cur = document.activeElement
    if (isMobile || !cur || cur === document.body || cur.closest?.('.page-content')) ref.current?.querySelector('[data-action="close-dock"]')?.focus()
  }, [over, isMobile])

  // What the panel covers is inert, as the mockup's cover; a part that holds a modal dialog
  // opened over the dock is not (the dialog makes the rest inert)
  useEffect(() => {
    if (!over) return undefined
    const dock = ref.current
    const page = dockPage(dock)
    const covered = (isMobile ? [...document.querySelectorAll(BEHIND)] : [page]).filter((el) => el && !el.hasAttribute('inert') && !el.contains(dock))
    const sync = () => covered.forEach((el) => {
      const holds = el.querySelector(MODAL)
      if (holds && el.hasAttribute('inert')) el.removeAttribute('inert')
      else if (!holds && !el.hasAttribute('inert')) el.setAttribute('inert', '')
    })
    sync()
    const watch = new MutationObserver(sync)
    covered.forEach((el) => watch.observe(el, { subtree: true, childList: true, attributes: true, attributeFilter: ['open', 'aria-modal'] }))
    return () => {
      watch.disconnect()
      covered.forEach((el) => el.removeAttribute('inert'))
    }
  }, [over, isMobile])

  // On a phone Tab and Shift Tab go round the dock's controls; a dialog over it keeps its own
  useEffect(() => {
    if (!isMobile) return undefined
    const onKey = (e) => {
      const dock = ref.current
      const cur = document.activeElement
      if (e.key !== 'Tab' || e.defaultPrevented || !dock) return
      if (cur && !dock.contains(cur) && cur.closest?.('dialog, [role="dialog"], [role="alertdialog"]')) return
      const els = [...dock.querySelectorAll(FOCUSABLE)].filter((el) => el.tabIndex >= 0 && !el.closest('[hidden]') && visible(el))
      if (!els.length) return
      const inside = dock.contains(cur)
      const edge = e.shiftKey ? els[0] : els.at(-1)
      if (inside && cur !== edge) return
      e.preventDefault()
      ;(e.shiftKey ? els.at(-1) : els[0]).focus()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [isMobile])

  // The focus goes back to the row button of the object, else to the opener, once the dock is gone;
  // a mobile record carries the key too but takes no focus: its name button does
  useEffect(() => () => {
    const key = active.current
    const back = opener.current
    requestAnimationFrame(() => {
      const row = [...document.querySelectorAll(`[data-open="${CSS.escape(String(key))}"]`)].find((el) => visible(el) && !el.closest('.inspector') && el.matches(FOCUSABLE))
      const target = row || (visible(back) ? back : null)
      if (target) target.focus()
    })
  }, [])

  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== 'Escape' || e.defaultPrevented || ownLayerOpen()) return
      e.preventDefault()
      close.current?.()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  // The saved height is bound by the window alone; at the list's ceiling a taller saved height stays as it is
  const setSize = (v) => {
    if (right) setGeometry({ width: Math.round(clamp(v, WIDTH[0], beside)) })
    else {
      const saved = Number(stored) || DOCK_DEFAULTS.height
      const want = Math.round(clamp(v, heightMin(), heightMax()))
      const next = want >= heightMax(room) && saved >= heightMax(room) ? saved : want
      if (next !== Number(stored)) setGeometry({ height: next })
    }
    setCollapsed(false)
  }
  const [min, max] = right ? [WIDTH[0], beside] : [heightMin(room), heightMax(room)]
  const size = right ? width : height
  const onGripKey = (e) => {
    const v = { [right ? 'ArrowLeft' : 'ArrowUp']: size + STEP, [right ? 'ArrowRight' : 'ArrowDown']: size - STEP, Home: min, End: max }[e.key]
    if (v === undefined) return
    e.preventDefault()
    setSize(v)
  }
  const onGripDown = (e) => {
    e.preventDefault()
    const start = right ? e.clientX : e.clientY
    const from = size
    let last = from
    e.currentTarget.setPointerCapture?.(e.pointerId)
    const move = (ev) => {
      last = clamp(from + start - (right ? ev.clientX : ev.clientY), min, max)
      setDrag(last)
    }
    const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); setDrag(null); setSize(last) }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  const several = !!onCloseTab && tabs.length > 1
  const items = [
    onKeep && { id: 'dock-keep', icon: 'pin', label: t('inspector.keepOpen'), checked: kept, onClick: onKeep },
    !isMobile && { id: 'dock-side', icon: atRight ? 'dockBottom' : 'dockRight', label: t(atRight ? 'inspector.dockBottom' : 'inspector.dockRight'),
      onClick: () => { setGrown(false); setCollapsed(false); setGeometry({ position: atRight ? 'bottom' : 'right' }) } },
    bottom && !folded && { id: 'dock-collapse', icon: 'minimize', label: t('inspector.collapse'), onClick: () => setCollapsed(true) },
    onDetach && !isMobile && { id: 'dock-detach', icon: 'layers', label: t('inspector.detach'), onClick: onDetach },
  ].filter(Boolean)
  // Nothing to enlarge where the panel covers the page for want of room
  const canGrow = grown || right || (bottom && !folded)
  const tool = (action, icon, key, onClick, more) => (
    <button type="button" className="icon-btn" data-action={action} aria-label={t(key)} title={t(key)} onClick={onClick} {...more}><Icon name={icon} /></button>
  )

  return (
    <aside ref={ref} className={folded ? 'inspector collapsed' : 'inspector'} id="inspector" aria-label={label}
      {...(isMobile ? { role: 'dialog', 'aria-modal': 'true' } : {})} style={{ '--dock': `${height}px`, '--dock-w': `${width}px` }}>
      {(right || bottom) && (
        <div className="resize-grip" id="dock-resize" role="separator" tabIndex={0}
          aria-label={t(right ? 'inspector.resizeWidth' : 'inspector.resizeHeight')} aria-orientation={right ? 'vertical' : 'horizontal'}
          aria-valuemin={min} aria-valuemax={max === Infinity ? undefined : max} aria-valuenow={Math.round(size)}
          onKeyDown={onGripKey} onPointerDown={onGripDown} />
      )}
      {/* One object needs no strip of tabs: the tools sit on its heading's line */}
      <div className={several || folded ? 'dock-tabs' : 'dock-tabs bare'}>
        {several ? (
          <OpenTabs tabs={tabs} activeKey={activeKey} onSelect={(k) => { onSelectTab?.(k); setCollapsed(false) }} onClose={onCloseTab} label={tabsLabel}
            moreTitle={(n) => t('inspector.moreOpen', { count: n })} hiddenLabel={(n) => t('inspector.hiddenObjectsCount', { count: n })} />
        ) : folded && (
          <div className="open-tabs">
            <div className="open-tab active"><span className="open-tab-label"><Icon name={tabs[0]?.icon} /><span className="tab-name">{tabs[0]?.title}</span></span></div>
          </div>
        )}
        <div className="dock-tools">
          {folded && tool('dock-unfold', 'up', 'inspector.expand', () => setCollapsed(false), { 'aria-expanded': false })}
          {canGrow && tool('dock-size', 'expand', grown ? 'inspector.shrink' : 'inspector.grow', () => setGrown(!grown), { 'aria-pressed': grown })}
          <PanelMenu items={items} />
          {tool('close-dock', 'close', 'inspector.close', () => close.current?.())}
        </div>
      </div>
      {!folded && children}
    </aside>
  )
}

export default Dock
