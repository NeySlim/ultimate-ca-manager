import { test, expect } from './support/fixtures'
import type { Page } from '@playwright/test'

// The save bar of the settings forms never covers the field that has the focus, walked by the keyboard from one end of
// the form to the other (#525): in the page head on a wide screen, under the last field on a phone.
const PAGES = ['/settings', '/settings?tab=security', '/acme?tab=config', '/acme-client?tab=config', '/scep-config?tab=config', '/est-config?tab=config',
  '/tsa-config?tab=config', '/windows', '/deployment?tab=renewal']

// The focused control when it is one of the form's: its name, and what of it the bar or the window's edge hides
const focused = (page: Page) => page.evaluate(() => {
  const el = document.activeElement as HTMLElement | null
  if (!el || !el.closest('#settings-form, .settings-form') || el.closest('.settings-savebar') || !el.matches('input, select, textarea, button')) return null
  const field = (el.matches('input[type=checkbox]') && el.closest('label')) || el
  const a = field.getBoundingClientRect(), b = document.querySelector('.settings-savebar')!.getBoundingClientRect()
  const over = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1 && Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1
  return { name: el.id || el.textContent, over, out: a.bottom > innerHeight + 1 || a.top < -1 }
})

for (const [width, height] of [[1440, 620], [390, 700]]) {
  test.describe(`at ${width}x${height}`, () => {
    test.use({ viewport: { width, height } })
    for (const path of PAGES) {
      test(`${path}: no field with the focus is under the bar`, async ({ page, api: _api }) => {
        await page.goto(path)
        const form = page.locator('.settings-form').first()
        const change = form.locator('input[type=checkbox]:enabled:visible, input[type=text]:enabled:visible, input:not([type]):enabled:visible, input[type=number]:enabled:visible').first()
        await expect(change).toBeVisible()
        await expect(page.locator('.settings-savebar')).toHaveCount(0)
        await change.focus()
        if (await change.getAttribute('type') === 'checkbox') await page.keyboard.press('Space')
        else { await page.keyboard.press('End'); await page.keyboard.type('1') }
        const bar = page.locator('.settings-savebar')
        await expect(bar).toBeVisible()
        await expect(page.locator('.page-head .settings-savebar')).toHaveCount(width > 800 ? 1 : 0)
        const seen: unknown[] = []
        for (const key of ['Tab', 'Shift+Tab']) {
          let left = false
          for (let i = 0; i < 80 && !left; i++) {
            await page.keyboard.press(key)
            const at = await focused(page)
            if (!at) { left = seen.length > 0 || i > 6; continue }
            seen.push(at.name)
            // The page scrolls smoothly to the field: judged once there
            await expect.poll(() => focused(page), { message: `${key} ${i} ${at.name}`, timeout: 2000 }).toMatchObject({ over: false, out: false })
          }
        }
        expect(seen.length).toBeGreaterThan(1)
        await bar.getByRole('button', { name: 'Undo changes' }).click()
        await expect(bar).toHaveCount(0)
        await expect(page.locator('#main-title, .settings-section h2').and(page.locator(':focus'))).toHaveCount(1)
      })
    }
  })
}
