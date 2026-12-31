/**
 * Clicks as soon as React has written what `ready` waits for, before its effects run: a user can click there.
 * What the form shows at that moment is what it must send.
 */
export function clickOnceShown(ready, button) {
  return new Promise((resolve) => {
    const watch = new MutationObserver(() => {
      if (!ready()) return
      watch.disconnect()
      button().click()
      resolve()
    })
    watch.observe(document.body, { childList: true, subtree: true, attributes: true, characterData: true })
  })
}
