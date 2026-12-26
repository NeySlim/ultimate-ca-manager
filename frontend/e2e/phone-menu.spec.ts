import type { Page } from '@playwright/test'
import { test, expect, open } from './support/fixtures'

// The side menu under a finger, on a phone held both ways and on a small one
const drawer = (page: Page) => page.getByTestId('menu-drawer')
const opener = async (page: Page) => page.locator((await page.locator('#menu-button').isVisible()) ? '#menu-button' : '#side-toggle')
const openMenu = async (page: Page) => {
  await (await opener(page)).tap()
  await expect(drawer(page)).toBeVisible()
}
const wider = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
const list = (page: Page) => drawer(page).locator('.side-scroll').evaluate((e) => ({ top: Math.round(e.scrollTop), end: e.scrollHeight - e.clientHeight }))
// Where the page behind stands: the document on a phone, the page's own regions in a wider window
const behind = (page: Page) => page.evaluate(() => [scrollY, ...[...document.querySelectorAll('.shell-main *')].filter((e) => e.scrollTop > 0).map((e) => e.scrollTop)])

// A finger drawn up the list: touches, which the browser itself turns into a scroll
async function swipeUp(page: Page, x: number, from: number, to: number) {
  const cdp = await page.context().newCDPSession(page)
  const touch = (type: string, y?: number) => cdp.send('Input.dispatchTouchEvent', { type: type as 'touchStart', touchPoints: y === undefined ? [] : [{ x, y }] })
  await touch('touchStart', from)
  for (let y = from; y >= to; y -= 20) await touch('touchMove', y)
  await touch('touchEnd')
  await cdp.detach()
}

for (const [width, height] of [[390, 844], [320, 568], [844, 390]]) {
  test.describe(`at ${width} by ${height}`, () => {
    test.use({ viewport: { width, height }, isMobile: true, hasTouch: true })

    test('each entry is touched and opens its page', async ({ page, api: _api }) => {
      test.setTimeout(180_000)
      await open(page, '/')
      const button = (await (await opener(page)).boundingBox())!
      expect(Math.min(button.width, button.height)).toBeGreaterThanOrEqual(40)
      await openMenu(page)
      const ids = await drawer(page).locator('a[data-module]').evaluateAll((els) => els.map((e) => e.getAttribute('data-module')!))
      expect(ids.length).toBeGreaterThan(20)
      for (const id of ids) {
        if (!(await drawer(page).count())) await openMenu(page)
        const link = drawer(page).locator(`a[data-module="${id}"]`)
        await link.scrollIntoViewIfNeeded()
        expect((await link.boundingBox())!.height, id).toBeGreaterThanOrEqual(40)
        const href = await link.getAttribute('href')
        await link.tap()
        await expect(drawer(page)).toHaveCount(0)
        await expect(page).toHaveURL((url) => url.pathname + url.search === href || url.pathname === href)
        await expect(page.locator('h1#main-title')).toBeVisible()
        await expect(page.getByTestId('forbidden-page')).toHaveCount(0)
        expect(await wider(page), id).toBeLessThanOrEqual(0)
      }
    })

    test('the finger scrolls the list to its last entry, the page behind still', async ({ page, api: _api }) => {
      await open(page, '/settings')
      await openMenu(page)
      const before = await behind(page)
      const { end } = await list(page)
      const area = (await drawer(page).locator('.side-scroll').boundingBox())!
      if (end > 1) {
        const last = drawer(page).locator('a[data-module]').last()
        for (let i = 0; i < 12 && (await list(page)).top < end - 1; i++) {
          await swipeUp(page, area.x + 100, area.y + area.height - 20, area.y + 20)
          await page.waitForTimeout(150)
        }
        expect((await list(page)).top).toBeGreaterThanOrEqual(end - 1)
        await expect(last).toBeInViewport({ ratio: 1 })
      }
      // Drawn further at the end, the list passes nothing on to the page
      await swipeUp(page, area.x + 100, area.y + area.height - 20, area.y + 20)
      expect(await behind(page)).toEqual(before)
      expect(await wider(page)).toBeLessThanOrEqual(0)
    })

    test('a touch beside it, Back and a turn of the phone', async ({ page, api: _api }) => {
      await open(page, '/certificates')
      await page.goto('/audit')
      await expect(page.locator('h1#main-title')).toBeVisible()

      await openMenu(page)
      await page.touchscreen.tap(width - 8, height / 2)
      await expect(drawer(page)).toHaveCount(0)
      await expect(page).toHaveURL(/\/audit$/)

      // Back closes the menu and stays; the next one leaves the page
      await openMenu(page)
      await page.goBack()
      await expect(drawer(page)).toHaveCount(0)
      await expect(page).toHaveURL(/\/audit$/)

      // Turned with the menu open: still whole, still closing
      await openMenu(page)
      await page.setViewportSize({ width: height, height: width })
      await expect(drawer(page)).toBeVisible()
      const box = (await drawer(page).boundingBox())!
      expect(box.x).toBeGreaterThanOrEqual(0)
      expect(box.x + box.width).toBeLessThanOrEqual(height)
      expect(Math.abs(box.height - width)).toBeLessThanOrEqual(1)
      expect(await wider(page)).toBeLessThanOrEqual(0)
      await drawer(page).locator('a[data-module="cas"]').tap()
      await expect(page).toHaveURL(/\/cas$/)
      await expect(drawer(page)).toHaveCount(0)

      // The menu leaves nothing of its own in the history: one Back a page
      await page.goBack()
      await expect(page).toHaveURL(/\/audit$/)
      await page.goBack()
      await expect(page).toHaveURL(/\/certificates$/)
    })
  })
}
