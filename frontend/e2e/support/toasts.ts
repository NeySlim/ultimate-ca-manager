import type { Page } from '@playwright/test'

/** Records every message the toast line shows from now on: another test's live event can replace
 * this test's message at once, so an expectation reads the record, not the line. */
export async function recordToasts(page: Page) {
  await page.evaluate(() => {
    const shown: string[] = []
    ;(window as any).__toastsShown = shown
    new MutationObserver(() => {
      const line = document.getElementById('toast')
      const text = line?.classList.contains('visible') ? line.textContent?.trim() : ''
      if (text && shown[shown.length - 1] !== text) shown.push(text)
    }).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['class'] })
  })
  return () => page.evaluate(() => (window as any).__toastsShown as string[])
}
