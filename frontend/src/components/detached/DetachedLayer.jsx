/**
 * The detached windows drawn over the console, under the zone's scope (.atl) so the inspector's
 * sections keep their look. Each kind brings its body on demand, so the shell does not carry the
 * pages' code. Nothing is drawn on a phone.
 */
import { Suspense, lazy, useEffect, useReducer, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AtlScopeContext } from '../atelier/scope'
import { SkeletonPanel } from '../atelier/Skeleton'
import { DetachedWindow } from './DetachedWindow'
import { useDetached } from './useDetached'
import { KIND_ICONS } from './kindIcons'
import { clampRect, maxRect, workArea } from './geometry'

// The window's body for each kind, read when the first window of that kind opens; `label`: the type its bar names
export const KINDS = {
  certificate: { icon: KIND_ICONS.certificate, label: 'common.certificate', Body: lazy(() => import('../../pages/certificates/CertificateFloat')) },
  ca: { icon: KIND_ICONS.ca, label: 'common.ca', Body: lazy(() => import('../../pages/cas/CAFloat')) },
  csr: { icon: KIND_ICONS.csr, label: 'common.csr', Body: lazy(() => import('../../pages/csrs/CsrFloat')) },
  compare: { icon: KIND_ICONS.compare, Body: lazy(() => import('../../pages/certificates/compare/CompareFloat')) },
}

// Read once; a window is drawn only once they are in, never with the page's rules alone (its size queries unset)
let sheets = null
const loadSheets = () => {
  sheets ||= Promise.all([
    import('../../styles/atelier/scope.css'), import('../../styles/atelier/maquette.css'), import('../../styles/atelier/extensions.css'),
    import('../../styles/atelier/detached.css'),
  ]).then(() => true, () => { sheets = null; return true })
  return sheets
}

// The windows' rank inside the layer, whose own place in the page's stacking is --z-detached (index.css)
const BASE_Z = 1

export function DetachedLayer() {
  const { t } = useTranslation()
  const detached = useDetached()
  const any = !!detached?.windows.length
  const [styled, setStyled] = useState(false)
  useEffect(() => {
    if (!any || styled) return undefined
    let live = true
    loadSheets().then(() => { if (live) setStyled(true) })
    return () => { live = false }
  }, [any, styled])
  // A browser resize draws the windows again, fitted to the new work area
  const [, redraw] = useReducer((n) => n + 1, 0)
  useEffect(() => {
    if (!any) return undefined
    window.addEventListener('resize', redraw)
    return () => window.removeEventListener('resize', redraw)
  }, [any])
  if (!detached?.available || !any || !styled) return null
  const { windows, rects, maxed = {}, focusKey, clearFocus, close, front, place, toggleMax, retitle, replace } = detached
  // Read at each drawing: the place chosen is fitted to the work area, never rewritten
  const area = workArea()
  const full = windows.some((w) => maxed[w.key]) ? maxRect(area, window.innerWidth) : null
  // Drawn in the order they opened, stacked by their rank in front (z)
  const ranks = new Map([...windows].sort((a, b) => (a.z || 0) - (b.z || 0)).map((w, i) => [w.key, i]))
  const top = [...ranks.keys()].at(-1)
  return (
    <div className="atl atl-island detached-layer">
      <AtlScopeContext.Provider value>
        {windows.map((w) => {
          const kind = KINDS[w.kind]
          if (!kind || !rects[w.key]) return null
          const { Body } = kind
          const prefix = `float-${w.key.replace(/[^a-z0-9]/gi, '-')}-`
          const maximized = !!maxed[w.key]
          return (
            <DetachedWindow key={w.uid || w.key} wkey={w.key} icon={kind.icon} kindLabel={kind.label && t(kind.label)} title={w.title || t('common.loading')} rect={maximized ? full : clampRect(rects[w.key], area)}
              maximized={maximized} onToggleMax={() => toggleMax(w.key)}
              z={BASE_Z + ranks.get(w.key)} front={w.key === top} onPlace={(r, how) => place(w.key, r, how)} onFront={() => front(w.key)} onClose={() => close(w.key)}
              takeFocus={focusKey === w.key} onFocused={clearFocus}>
              <Suspense fallback={<SkeletonPanel label={t('common.loading')} />}>
                <Body ids={w.ids} idPrefix={prefix} onTitle={(title) => retitle(w.key, title)}
                  onClose={() => close(w.key)} onReplace={(ids) => replace(w.key, ids)} />
              </Suspense>
            </DetachedWindow>
          )
        })}
      </AtlScopeContext.Provider>
    </div>
  )
}

export default DetachedLayer
