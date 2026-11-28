/**
 * Sections of the stacked settings page, loaded when shown: the section the address names
 * first, then the frames in view (at the latest after GATE_FALLBACK_MS), then at idle the neighbours of each shown section once it is
 * complete. A section never shown and next to none shown asks nothing.
 */
import { useEffect, useRef, useState } from 'react'

// Moving on the page loads the frames in view even while the named section still waits
const GESTURES = ['wheel', 'touchstart', 'keydown', 'pointerdown']
// And so does this delay: a named section that never answers holds the frames in view no longer
export const GATE_FALLBACK_MS = 1500

export function whenIdle(run) {
  if (typeof window.requestIdleCallback === 'function') {
    const id = window.requestIdleCallback(run, { timeout: 2000 })
    return () => window.cancelIdleCallback?.(id)
  }
  const id = setTimeout(run, 50)
  return () => clearTimeout(id)
}

// The frames a scroll reveals first on a stacked page: the one above and the one below
export function neighboursOf(ids, id) {
  const i = ids.indexOf(id)
  return i < 0 ? [] : [ids[i - 1], ids[i + 1]].filter(Boolean)
}

// Every load tracked so far, those added while waiting included
async function drain(list) {
  let seen
  do {
    seen = list.length
    await Promise.all(list.slice(0, seen))
  } while (list.length !== seen)
}

function createActivation(latest, publish, publishOpened) {
  const st = {
    active: new Set(), shown: new Set(), complete: new Set(), visible: new Set(), opened: new Set(),
    loads: {}, trackers: {}, idle: new Map(), gate: false, gone: false,
  }
  const trackerFor = (id) => {
    if (!st.trackers[id]) {
      st.loads[id] = []
      // A read after the section is complete (a refresh, a poll) no longer delays anything
      st.trackers[id] = (work) => {
        if (!st.complete.has(id)) st.loads[id].push(Promise.resolve(work).catch(() => {}))
        return work
      }
    }
    return st.trackers[id]
  }
  const preload = (id) => {
    if (st.idle.has(id)) return
    const cancel = whenIdle(() => {
      st.idle.set(id, null)
      for (const next of neighboursOf(latest().ids, id)) activate(next, false)
    })
    st.idle.set(id, cancel)
  }
  function activate(id, shown) {
    if (st.gone || !latest().ids.includes(id)) return
    if (shown) st.shown.add(id)
    if (!st.active.has(id)) {
      st.active.add(id)
      const track = trackerFor(id)
      const works = (latest().open(id) || []).map(track)
      // Drawn once the page's own reads of the section have answered: never on default values
      if (works.length === 0) st.opened.add(id)
      else {
        Promise.allSettled(works).then(() => {
          if (st.gone) return
          st.opened.add(id)
          publishOpened(new Set(st.opened))
        })
      }
      publish(new Set(st.active))
      if (works.length === 0) publishOpened(new Set(st.opened))
    } else if (shown && st.complete.has(id)) {
      preload(id)
    }
  }
  const openGate = () => {
    if (st.gate || st.gone) return
    st.gate = true
    for (const id of [...st.visible]) activate(id, true)
  }
  const settle = async (id) => {
    trackerFor(id)
    await drain(st.loads[id])
    if (st.gone || st.complete.has(id)) return
    st.complete.add(id)
    if (id === latest().target) openGate()
    if (st.shown.has(id)) preload(id)
  }
  const seen = (id, inView) => {
    if (!inView) {
      st.visible.delete(id)
      return
    }
    st.visible.add(id)
    if (st.gate) activate(id, true)
  }
  const stop = () => {
    st.gone = true
    // A preload cancelled here may be asked again by a later mount
    for (const [id, cancel] of st.idle) if (cancel) { cancel(); st.idle.delete(id) }
  }
  return { st, activate, openGate, settle, seen, stop, trackerFor }
}

/**
 * `ids`: the sections in page order; `target`: the section shown first; `open(id)`: starts the
 * page's own reads of a section and returns their promises, the section being `opened` once they
 * end; `also`: sections loaded at once (a draft or an error the save bar names); `frameId(id)`:
 * the element observed in view.
 */
export function useSectionActivation({ ids, target, open, also = [], frameId }) {
  const [active, setActive] = useState(() => new Set())
  const [opened, setOpened] = useState(() => new Set())
  const latest = useRef(null)
  latest.current = { ids, target, open }
  const ctl = useRef(null)
  if (!ctl.current) ctl.current = createActivation(() => latest.current, setActive, setOpened)
  const c = ctl.current

  useEffect(() => {
    c.st.gone = false
    return () => c.stop()
  }, [c])

  useEffect(() => {
    if (target) c.activate(target, true)
  }, [c, target])

  const alsoKey = [...new Set(also)].join(',')
  useEffect(() => {
    for (const id of alsoKey ? alsoKey.split(',') : []) c.activate(id, false)
  }, [c, alsoKey])

  const idsKey = ids.join(',')
  useEffect(() => {
    const list = idsKey ? idsKey.split(',') : []
    if (typeof IntersectionObserver === 'undefined') {
      for (const id of list) c.seen(id, true)
      return undefined
    }
    const ofElement = new Map()
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        const id = ofElement.get(entry.target)
        if (id) c.seen(id, entry.isIntersecting)
      }
    })
    for (const id of list) {
      const el = document.getElementById(frameId(id))
      if (el) {
        ofElement.set(el, id)
        observer.observe(el)
      }
    }
    return () => observer.disconnect()
  }, [c, idsKey]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const go = () => c.openGate()
    GESTURES.forEach((e) => window.addEventListener(e, go, { once: true, passive: true }))
    const fallback = setTimeout(go, GATE_FALLBACK_MS)
    return () => {
      clearTimeout(fallback)
      GESTURES.forEach((e) => window.removeEventListener(e, go))
    }
  }, [c])

  // `opened`: the active sections whose reads `open(id)` started have all answered
  return { active, opened, isActive: (id) => c.st.active.has(id), trackerFor: c.trackerFor, settle: c.settle }
}
