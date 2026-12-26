/** A reload the console decides by itself: one a minute at most, so that an error it does not mend never loops. */
const KEY = 'chunk_reload'
const PAUSE = 60_000

export const reloadedLately = () => Date.now() - (Number(sessionStorage.getItem(KEY)) || 0) <= PAUSE

export function reloadOnce() {
  if (reloadedLately()) return false
  sessionStorage.setItem(KEY, String(Date.now()))
  window.location.reload()
  return true
}
