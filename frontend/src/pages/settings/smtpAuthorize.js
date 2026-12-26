/**
 * The OAuth2 consent of the mail account, in a popup: `onEnd(ok)` is called once, on the callback page's
 * word (same origin, the popup opened here) or once the popup is closed, where `onClosed()` says how it went.
 */
export function followConsent(url, { onEnd, onClosed }) {
  const popup = window.open(url, 'smtp-oauth', 'width=600,height=700')
  let ended = false
  let channel = null
  const end = (ok) => {
    if (ended) return
    ended = true
    window.removeEventListener('message', onMessage)
    clearInterval(poll)
    channel?.close?.()
    onEnd(ok)
  }
  const heard = (data) => { if (data?.type === 'smtp-oauth') end(Boolean(data.ok)) }
  const onMessage = (e) => { if (e.origin === window.location.origin && popup && e.source === popup) heard(e.data) }
  window.addEventListener('message', onMessage)
  // Heard even where the popup lost its opener (COOP)
  try {
    channel = new BroadcastChannel('smtp-oauth')
    channel.onmessage = (e) => heard(e.data)
  } catch { /* the popup's close settles it */ }
  // Both ways blocked: the popup's close is the last sign
  const poll = setInterval(async () => {
    if (!popup?.closed || ended) return
    clearInterval(poll)
    let ok = false
    try { ok = await onClosed() } catch { /* unread: said as a failure */ }
    end(ok)
  }, 1000)
}
