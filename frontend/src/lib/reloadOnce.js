/** A reload the console decides by itself: one a minute at most, so that an error it does not mend does not loop. */
const KEY = 'chunk_reload'
const PAUSE = 60_000

/** True too when the browser gives no storage: with no memory of a reload, none is decided. */
export function reloadedLately() {
  try {
    return Date.now() - (Number(sessionStorage.getItem(KEY)) || 0) <= PAUSE
  } catch { return true }
}

export function reloadOnce() {
  if (reloadedLately()) return false
  try { sessionStorage.setItem(KEY, String(Date.now())) } catch { return false }
  window.location.reload()
  return true
}
