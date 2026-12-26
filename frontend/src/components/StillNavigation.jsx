/**
 * A page asked for while the console moves in the history itself (the phone's menu leaving its entry, a Back undone) is
 * opened once that step is made: opened before, the step would then leave it. With no step under way, at once.
 */
import { useContext, useState } from 'react'
import { UNSAFE_NavigationContext as NavigationContext } from 'react-router'
import { whenStill } from '../lib/historyGate'

const held = new WeakSet()
function hold(navigator) {
  if (held.has(navigator)) return
  held.add(navigator)
  // The last page asked for and not opened yet: the same link touched again is that request, not another entry
  let waiting = null
  for (const way of ['push', 'replace']) {
    const go = navigator[way]
    navigator[way] = (to, ...rest) => {
      const asked = `${way} ${navigator.createHref(to)}`
      if (way === 'push' && asked === waiting) return
      waiting = asked
      whenStill(() => { waiting = null; go(to, ...rest) })
    }
  }
}

/** Around everything under the router: before the first render of a page, so that every guard of a form holds these. */
export function StillNavigation({ children }) {
  const { navigator } = useContext(NavigationContext)
  useState(() => hold(navigator))
  return children
}
