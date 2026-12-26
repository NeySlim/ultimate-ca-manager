/**
 * The console's menu, down the left side: the registry's plan (menuOf) as the account sees it, the entry of the
 * current page lit, what waits for the account counted on its entry, then the running work and the service. Folded (`rail`), it keeps its icons, each named by a tip on hover and on focus. On a phone, and when
 * the window is too narrow for it, MenuDrawer shows the whole menu over the page.
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useNavigate } from 'react-router'
import { AtelierDialog } from '../atelier/AtelierDialog'
import { Icon } from '../atelier/Icon'
import { markSrc } from '../atelier/icons'
import { entryIdOf, familyOf, glyphOf, menuOf } from '../../navigation/registry'
import { stepUnheard, takePops } from '../../lib/historyGate'
import { prefetchModule } from '../../navigation/prefetch'
import { MenuStatus } from './MenuStatus'
import './side-menu.css'

const COUNT_KEYS = { approvals: 'shell.count.approvals', certificates: 'shell.count.renewals' }

function Entry({ entry, activeId, count, can }) {
  const { t } = useTranslation()
  const { id, module, path } = entry
  const label = t(entry.labelKey)
  const waiting = count > 0 ? t(COUNT_KEYS[id], { count }) : ''
  const lit = entryIdOf(activeId) === id
  const warm = () => prefetchModule(module.id, can)
  return (
    <li>
      {/* `page` on the entry's own page, `true` on a page drawn as one of its tabs */}
      <Link to={path} className="side-link" data-module={id} data-family={familyOf(module)} data-tip={waiting ? `${label} · ${waiting}` : label}
        aria-current={activeId === id ? 'page' : lit ? 'true' : undefined} onMouseEnter={warm} onFocus={warm}>
        <Icon name={glyphOf(module)} /><span className="side-label">{label}</span>
        {waiting && <><span className="side-count" aria-hidden="true">{count > 99 ? '99+' : count}</span><span className="sr-only">{waiting}</span></>}
      </Link>
    </li>
  )
}

/** The ends of the scrolled list out of view (« up », « down », both, none): the entries fade towards them. */
function useMore(ref, drawn) {
  const [more, setMore] = useState('')
  const read = useCallback(() => {
    const el = ref.current
    if (!el) return
    const up = el.scrollTop > 1
    const down = el.scrollTop + el.clientHeight < el.scrollHeight - 1
    setMore([up && 'up', down && 'down'].filter(Boolean).join(' '))
  }, [ref])
  useEffect(() => {
    read()
    if (typeof ResizeObserver === 'undefined') return undefined
    const seen = new ResizeObserver(read)
    seen.observe(ref.current)
    return () => seen.disconnect()
  }, [read, ref, drawn])
  return [more, read]
}

/** The entries and the foot, the same in the menu and in the drawer; idPrefix keeps the ids of the two apart. */
function MenuBody({ can, activeId, work, onShowNodes, modules, idPrefix = 'side' }) {
  const { t } = useTranslation()
  const { top, groups } = menuOf(can, modules)
  const ref = useRef(null)
  const list = (entries, labelledBy) => (
    <ul aria-labelledby={labelledBy}>
      {entries.map((e) => <Entry key={e.id} entry={e} activeId={activeId} count={work.counts[e.id]} can={can} />)}
    </ul>
  )
  // The current entry is in view, whatever the height of the window; the rights may add it after the first frame
  const drawn = top.length + groups.reduce((n, g) => n + g.entries.length, 0)
  const [more, readMore] = useMore(ref, drawn)
  useEffect(() => { ref.current?.querySelector('[aria-current]')?.scrollIntoView?.({ block: 'nearest' }) }, [activeId, drawn])
  return (
    <>
      <div className="side-scroll" ref={ref} data-more={more} onScroll={readMore}>
        <div className="side-group">{list(top)}</div>
        {groups.map((g) => {
          const title = `${idPrefix}-group-${g.id}`
          // A title that would only repeat its single entry is not drawn
          const alone = g.entries.length === 1 && t(g.entries[0].labelKey) === t(g.labelKey)
          return (
            <div key={g.id} className="side-group" data-group={g.id}>
              {!alone && <p className="side-title" id={title}>{t(g.labelKey)}</p>}
              {list(g.entries, alone ? undefined : title)}
            </div>
          )
        })}
      </div>
      <div className="side-foot">
        <MenuStatus jobs={work.jobs} onShowNodes={onShowNodes} idPrefix={idPrefix} />
      </div>
    </>
  )
}

/** The name of the entry pointed at or focused, beside the folded menu; Escape takes it away, and only it: the panel under it waits for the next. */
function useTip(on) {
  const [tip, setTip] = useState(null)
  const show = (e) => {
    const el = e.target.closest?.('[data-tip]')
    const box = el?.getBoundingClientRect()
    setTip(box ? { text: el.dataset.tip, top: box.top + box.height / 2, left: box.right + 8 } : null)
  }
  const hide = () => setTip(null)
  useEffect(() => { if (!on) setTip(null) }, [on])
  return [on && tip, on ? { onMouseOver: show, onMouseLeave: hide, onFocus: show, onBlur: hide, onScrollCapture: hide, onKeyDown: (e) => { if (tip && e.key === 'Escape') { e.preventDefault(); hide() } } } : {}]
}

/** onToggle folds and unfolds; `narrow`, the window has no room for the whole menu and onOpenDrawer shows it over the page. */
export function SideMenu({ can, activeId, work, rail, narrow, onToggle, onOpenDrawer, onShowNodes, modules }) {
  const { t } = useTranslation()
  const [tip, tipProps] = useTip(rail)
  const label = t(rail ? 'shell.menu.expand' : 'shell.menu.collapse')
  return (
    <nav className={rail ? 'side-menu rail' : 'side-menu'} id="side-menu" aria-label={t('shell.mainNav')} {...tipProps}>
      <div className="side-head">
        <Link to="/" className="brand" aria-label="UCM" data-nav="dashboard"><img src={markSrc} width="28" height="32" alt="" /><strong>UCM</strong></Link>
        <button type="button" className="icon-btn quiet" id="side-toggle" data-action="side-toggle" data-tip={rail ? label : undefined} aria-label={label}
          title={rail ? undefined : label} {...(narrow ? { 'aria-haspopup': 'dialog' } : { 'aria-expanded': !rail })} onClick={narrow ? onOpenDrawer : onToggle}>
          <Icon name="dockRight" />
        </button>
      </div>
      <MenuBody can={can} activeId={activeId} work={work} onShowNodes={onShowNodes} modules={modules} />
      {tip && <span className="side-tip" aria-hidden="true" style={{ top: tip.top, left: tip.left }}>{tip.text}</span>}
    </nav>
  )
}

/**
 * While the drawer is drawn it holds an entry of its own in the browser's history, on the page's address and out of the
 * router's sight: Back leaves that entry, closes the drawer and stays on the page. Closed otherwise, the entry goes first,
 * then what `after` holds runs.
 */
function useBackCloses(onClose) {
  const after = useRef(null)
  useEffect(() => {
    const { state } = window.history
    // Numbered after the page's own, when the router numbered it
    window.history.pushState({ ...state, ...(state?.idx != null && { idx: state.idx + 1 }), menuDrawer: true }, '')
    let left = false
    // Several entries back at once pass the page's own: the router hears it and the page follows
    const release = takePops(() => { left = true; onClose(); return window.history.state?.idx === state?.idx })
    return () => {
      release()
      if (left || !window.history.state?.menuDrawer) after.current?.()
      else stepUnheard(-1, () => after.current?.())
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  return after
}

/** The whole menu over the page: a modal dialog (the focus held, Escape), closed by Back, a page chosen or a click beside it. */
export function MenuDrawer({ onClose, ...menu }) {
  const { t } = useTranslation()
  const ref = useRef(null)
  const { pathname, search } = useLocation()
  const opened = useRef(pathname)
  const navigate = useNavigate()
  const after = useBackCloses(onClose)
  useEffect(() => { if (pathname !== opened.current) onClose() }, [pathname]) // eslint-disable-line react-hooks/exhaustive-deps
  useLayoutEffect(() => {
    const dialog = ref.current?.closest('dialog')
    const beside = (e) => { if (e.target === dialog) onClose() }
    dialog?.addEventListener('click', beside)
    return () => dialog?.removeEventListener('click', beside)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  // The page chosen opens once the drawer's own entry is gone from the history
  const choose = (e) => {
    const link = e.target.closest('a')
    if (!link || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
    e.preventDefault()
    const to = link.getAttribute('href')
    after.current = () => navigate(to, { replace: to === pathname + search })
    onClose()
  }
  return (
    <AtelierDialog title={t('common.menu')} size="side-drawer" onClose={onClose} testId="menu-drawer">
      <nav className="side-menu" ref={ref} aria-label={t('shell.mainNav')} onClickCapture={choose}>
        <MenuBody {...menu} idPrefix="drawer" />
      </nav>
    </AtelierDialog>
  )
}
