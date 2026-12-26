import type { Locator, Page } from '@playwright/test'
import { test, expect, createCA, issueCert } from './support/fixtures'

// A dialog never scrolls sideways, at any width and in any language; the search palette keeps its
// field in view at a low window height, only its results scroll.

const language = (page: Page, lang: string) => page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lang)

/** What the element scrolls sideways, in px (0 when it does not). */
const sideScroll = (el: Locator) => el.evaluate((node) => node.scrollWidth - node.clientWidth)

for (const [width, height, lang] of [[1280, 720, 'en'], [390, 844, 'fr']] as const) {
  test(`Smart Import does not scroll sideways at ${width}x${height} in ${lang}`, async ({ page, api: _api }) => {
    await page.setViewportSize({ width, height })
    await language(page, lang)
    await page.goto('/certificates')
    await expect(page.locator('h1#main-title')).toBeVisible()
    if (width > 800) await page.locator('.page-head [data-action="import"]').click()
    else {
      await page.locator('.page-head [aria-haspopup=menu]').click()
      await page.locator('[data-testid=action-menu] [data-action="import"]').click()
    }
    const dialog = page.locator('dialog[open]:has(.drop-zone)')
    await expect(dialog).toBeVisible()
    expect(await sideScroll(dialog)).toBeLessThanOrEqual(0)
  })
}

test.describe('a phone at 360x640', () => {
  test.use({ viewport: { width: 360, height: 640 } })

  for (const lang of ['en', 'de']) {
    test(`the conformance lint keeps its profiles inside the dialog in ${lang}`, async ({ page, api }) => {
      await issueCert(api, (await createCA(api)).id)
      await language(page, lang)
      await page.goto('/certificates')
      await page.locator('.atl .page-content button[data-open]:visible').first().click()
      await page.locator('#inspector [data-cert-menu]').click()
      await page.locator('[data-testid=action-menu] [data-action="lint"]').click()
      const dialog = page.getByTestId('lint-dialog')
      await expect(dialog).toBeVisible()
      const group = dialog.locator('.segmented')
      await expect(group).toBeVisible()
      expect(await sideScroll(dialog)).toBeLessThanOrEqual(0)
      const inside = await group.evaluate((g) => {
        const d = g.closest('dialog')!.getBoundingClientRect()
        return [...g.querySelectorAll('button')].every((b) => b.getBoundingClientRect().right <= d.right + 0.5)
      })
      expect(inside).toBe(true)
    })
  }

  for (const lang of ['fr', 'de']) {
    // A CA already trusted carries a second pill: with the type, wider than the line beside the name
    test(`the trust store's managed CAs show their type whole in ${lang}`, async ({ page, api }) => {
      const ca = await createCA(api)
      await api.post(`/truststore/add-from-ca/${ca.refid}`, {})
      await language(page, lang)
      await page.goto('/truststore')
      await page.locator('.page-head .actions .btn.primary').click()
      const dialog = page.getByTestId('truststore-add-dialog')
      const list = dialog.locator('.columns-list')
      await expect(list.locator('.badge').first()).toBeVisible()
      expect(await sideScroll(dialog)).toBeLessThanOrEqual(0)
      expect(await sideScroll(list)).toBeLessThanOrEqual(0)
    })
  }
})

for (const [width, height] of [[1024, 600], [1280, 400]]) {
  test(`the search palette keeps its field in view at ${width}x${height}, its results scroll alone`, async ({ page, api: _api }) => {
    await page.setViewportSize({ width, height })
    await page.goto('/certificates')
    await expect(page.locator('h1#main-title')).toBeVisible()
    await page.locator('#shell-search').click()
    const dialog = page.getByTestId('command-palette')
    await expect(dialog.locator('.command-result').first()).toBeVisible()
    const fit = await dialog.evaluate((d) => {
      const field = d.querySelector('#command-search')!.getBoundingClientRect()
      return { scroll: d.scrollHeight - d.clientHeight, fieldTop: field.top, fieldBottom: field.bottom, view: window.innerHeight }
    })
    expect(fit.scroll).toBeLessThanOrEqual(0)
    expect(fit.fieldTop).toBeGreaterThanOrEqual(0)
    expect(fit.fieldBottom).toBeLessThanOrEqual(fit.view)
  })
}
