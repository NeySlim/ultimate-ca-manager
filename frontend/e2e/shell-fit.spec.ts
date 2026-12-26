import type { Page } from '@playwright/test'
import { test, expect, createCA } from './support/fixtures'

// The page head in German, the longest language: nothing runs under a neighbour (the side menu: side-nav.spec.ts).

const german = (page: Page) => page.addInitScript(() => { try { localStorage.setItem('i18nextLng', 'de') } catch { /* noop */ } })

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
})
