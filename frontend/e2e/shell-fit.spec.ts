import type { Page } from '@playwright/test'
import { test, expect, createCA } from './support/fixtures'

// The bar and the page head in German, the longest language: nothing runs under a neighbour.

const german = (page: Page) => page.addInitScript(() => { try { localStorage.setItem('i18nextLng', 'de') } catch { /* noop */ } })

test.describe('loaded straight at 1024x600 in German', () => {
  test.use({ viewport: { width: 1024, height: 600 } })

  test('the Modules button and the links of the bar stay left of the search', async ({ page, api: _api }) => {
    await german(page)
    // The bar is drawn before the session's rights arrive: the links they add come after its first measure
    await page.route('**/api/v2/auth/verify', async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 800))
      await route.continue()
    })
    for (const path of ['/certificates', '/settings']) {
      await page.goto(path)
      await expect(page.locator('h1#main-title')).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      // No resize after the load: the bar measures again when its links change
      const overlap = () => page.evaluate(() => {
        const search = document.querySelector('#shell-search')!.getBoundingClientRect()
        const items = [...document.querySelectorAll('.main-nav > :is(a,button)')].filter((el) => el.getBoundingClientRect().width > 0)
        return Math.max(...items.map((el) => el.getBoundingClientRect().right - search.left))
      })
      await expect.poll(overlap, { message: path }).toBeLessThanOrEqual(0)
    }
  })
})

for (const width of [1001, 1009, 1017]) {
  test.describe(`loaded at ${width}x700 in German`, () => {
    test.use({ viewport: { width, height: 700 } })

    test('the links of the bar fit left of the search, their icons dropped last', async ({ page, api: _api }) => {
      await german(page)
      await page.goto('/certificates')
      await expect(page.locator('h1#main-title')).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      const overlap = () => page.evaluate(() => {
        const search = document.querySelector('#shell-search')!.getBoundingClientRect()
        const items = [...document.querySelectorAll('.main-nav > :is(a,button)')].filter((el) => el.getBoundingClientRect().width > 0)
        return Math.max(...items.map((el) => el.getBoundingClientRect().right - search.left))
      })
      await expect.poll(overlap).toBeLessThanOrEqual(0)
    })
  })
}

test.describe('above phone width in German', () => {
  test('a long page title keeps one line, unbroken, while it has the room', async ({ page, api }) => {
    await createCA(api)
    await german(page)
    await page.setViewportSize({ width: 900, height: 800 })
    await page.goto('/cas')
    const title = page.locator('h1#main-title')
    await expect(title).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    for (const width of [810, 850, 900, 950, 990]) {
      await page.setViewportSize({ width, height: 800 })
      const lines = await title.evaluate((h1) => {
        const range = document.createRange()
        range.selectNodeContents(h1)
        return new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size
      })
      expect(lines, `${width} px`).toBe(1)
    }
  })
})

test.describe('a phone at 390 px in German', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('a long page title folds beside the page actions instead of running under them', async ({ page, api: _api }) => {
    await german(page)
    for (const path of ['/csrs', '/cas', '/truststore']) {
      await page.goto(path)
      const title = page.locator('h1#main-title')
      await expect(title).toBeVisible()
      const fit = await title.evaluate((h1) => {
        const r = h1.getBoundingClientRect()
        const actions = [...(h1.closest('.page-head')!.querySelectorAll('.actions > *'))]
          .map((el) => el.getBoundingClientRect()).filter((b) => b.width > 0)
        return { lang: h1.closest('html')!.lang, overflow: h1.scrollWidth - h1.clientWidth, right: r.right, actions: Math.min(...actions.map((b) => b.left)) }
      })
      expect(fit.lang, path).toBe('de')
      expect(fit.overflow, path).toBeLessThanOrEqual(0)
      expect(fit.right, path).toBeLessThanOrEqual(fit.actions + 1)
    }
  })

  test('the module picker ends a label too long for it with an ellipsis and names it whole', async ({ page, api: _api }) => {
    await german(page)
    await page.goto('/csrs')
    const picker = page.locator('select.mobile-nav')
    await expect(picker).toBeVisible()
    const shown = await picker.evaluate((s: HTMLSelectElement) => ({
      ellipsis: getComputedStyle(s).textOverflow, title: s.title, text: s.options[s.selectedIndex].text,
    }))
    expect(shown.ellipsis).toBe('ellipsis')
    expect(shown.title).toBe(shown.text)
  })
})
