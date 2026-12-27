import { test, expect, uid } from './support/fixtures'
import type { Page } from '@playwright/test'

// The save bar of the settings forms never covers the field that has the focus, walked by the keyboard from one end of
// the form to the other (#525): in the page head on a wide screen, under the last field on a phone.
const PAGES: [string, object[]?][] = [['/settings'], ['/settings?tab=security'], ['/acme?tab=config'], ['/scep-config?tab=config'], ['/est-config?tab=config'],
  ['/tsa-config?tab=config'], ['/windows'], ['/deployment?tab=renewal'],
  // With an account the page has a state line, which moves the fields: a scroll of just what a box needs then cuts its row
  ['/acme-client?tab=config', []],
  ['/acme-client?tab=config', [{ id: 1, label: 'Upstream', directory_url: 'https://acme.example.test/directory', email: 'pki@example.com', is_default: true, is_registered: true }]]]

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
    for (const [path, accounts] of PAGES) {
      test(`${path}${accounts ? `, ${accounts.length} account` : ''}: no field with the focus is under the bar`, async ({ page, api: _api }) => {
        if (accounts) {
          await page.route('**/api/v2/acme/client/accounts', (route) => (route.request().method() === 'GET' ? route.fulfill({ json: { data: accounts } }) : route.fallback()))
        }
        await page.goto(path)
        if (accounts) await expect(page.locator('.protocol-status')).toHaveCount(accounts.length)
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

test.describe('phone', () => {
  test.use({ viewport: { width: 390, height: 700 }, hasTouch: true, isMobile: true })
  // Whole, each button answers at its middle and just inside its edges
  const reachable = (page: Page, id: string) => page.locator(id).evaluate((el) => {
    const b = el.getBoundingClientRect()
    return [[b.x + b.width / 2, b.y + b.height / 2], [b.x + 4, b.y + 4], [b.right - 4, b.bottom - 4]].every(([x, y]) => el.contains(document.elementFromPoint(x, y)))
  })
  for (const path of ['/settings', '/acme-client?tab=config', '/deployment?tab=renewal']) {
    test(`${path}: a message leaves Save and Undo changes to the finger, at the foot of the page and above it`, async ({ page, api }) => {
      // The events of the tests beside would take the message line: this page hears the server, of its events only the group's
      let heard = uid('told-group')
      await page.routeWebSocket(/socket\.io/, (ws) => {
        const server = ws.connectToServer()
        ws.onMessage((m) => server.send(m))
        server.onMessage((m) => { if (!String(m).startsWith('42["event"') || String(m).includes(heard)) ws.send(m) })
      })
      await page.goto(path)
      const change = page.locator('.settings-form input[type=checkbox]:enabled:visible').first()
      await change.tap()
      const bar = page.locator('.settings-savebar.dirty'), toast = page.locator('#toast.visible')
      await expect(bar).toBeVisible()
      for (const foot of [true, false]) {
        await page.evaluate((down) => scrollTo({ top: down ? document.documentElement.scrollHeight : 0, behavior: 'instant' }), foot)
        // Another session's work, told here as it happens
        const name = heard = uid('told-group')
        await api.post('/groups', { name, description: '' })
        await expect(toast).toContainText(name)
        expect(await toast.evaluate((el) => { const b = el.getBoundingClientRect(); return b.top >= 0 && b.left >= 0 && b.right <= innerWidth })).toBe(true)
        for (const id of ['#settings-save', '#settings-reset']) expect(await reachable(page, id), `${id}, ${foot ? 'foot' : 'top'}`).toBe(true)
      }
      await page.locator('#settings-reset').tap()
      await expect(bar).toHaveCount(0)
    })
  }
})
