import { test, expect, open, createCA, uid, type Api } from './support/fixtures'
import type { CDPSession, Locator, Page } from '@playwright/test'

// The browser's Back and Forward over a page with a change pending: the question asked, each answer obeyed, and the
// history left as it was. The phone's menu holds an entry of its own there, never one more press to go through.
const leave = (page: Page) => page.getByTestId('leave-form')
const answer = async (page: Page, name: string) => {
  await leave(page).getByRole('button', { name }).click()
  await expect(leave(page)).toHaveCount(0)
}
const side = (page: Page, id: string) => page.locator(`#side-menu a[data-module="${id}"]`).click()
const tab = (page: Page, view: string) => page.locator(`[role="tab"][data-view="${view}"]`).click()

// A box is its state, a text its value; changed, it is the other one of two
const read = async (field: Locator) => (await field.getAttribute('type') === 'checkbox' ? field.isChecked() : field.inputValue())
const change = async (field: Locator) => {
  const now = await read(field)
  if (typeof now === 'boolean') { await field.click(); return !now }
  const other = now.endsWith('.1') ? '1.2.3.4.2' : '1.2.3.4.1'
  await field.fill(other)
  return other
}

type Held = { name: string; reach: (page: Page, api: Api) => Promise<void>; box: string }
const PAGES: Held[] = [
  { name: 'the settings', box: '#set-show_time', reach: (page) => side(page, 'settings') },
  { name: 'the ACME server', box: '#set-dns_persist_enabled', reach: async (page) => { await side(page, 'acme'); await tab(page, 'config') } },
  { name: 'the ACME client', box: '#set-debug_logging', reach: async (page) => { await side(page, 'acme-client'); await tab(page, 'config') } },
  { name: 'SCEP', box: '#set-getcacert_chain', reach: async (page) => { await side(page, 'scep'); await tab(page, 'config') } },
  { name: 'EST', box: '#set-response_include_chain', reach: async (page, api) => {
    await api.patch('/est/config', { enabled: true, ca_id: (await createCA(api)).id })
    await side(page, 'est'); await tab(page, 'config')
  } },
  { name: 'time-stamping', box: '#set-policy_oid', reach: async (page) => { await side(page, 'tsa'); await tab(page, 'config') } },
  { name: 'a role', box: '.rbac-perms tbody input[type="checkbox"]:enabled >> nth=1', reach: async (page, api) => {
    const name = uid('history-role')
    await api.post('/rbac/roles', { name, description: '', permissions: [] })
    await side(page, 'users')
    await page.getByRole('main').getByRole('link', { name: 'Roles', exact: true }).click()
    await page.getByRole('button', { name, exact: true }).click()
    await page.getByRole('tab', { name: 'Permissions', exact: true }).click()
  } },
]

for (const { name, box, reach } of PAGES) {
  test(`${name}: Back and Forward ask, and each answer leaves the history right`, async ({ page, api }) => {
    await open(page, '/audit')
    await reach(page, api)
    const field = page.locator(box)
    await expect(field).toBeEnabled()
    const here = page.url()
    // An entry on each side of the page, in the same document
    await page.goBack()
    await expect(page).not.toHaveURL(here)
    const before = page.url()
    await page.goForward()
    await expect(page).toHaveURL(here)
    await side(page, 'cas')
    await expect(page).toHaveURL(/\/cas$/)
    await page.goBack()
    await expect(page).toHaveURL(here)
    await expect(field).toBeEnabled()
    const entries = await page.evaluate(() => history.length)

    for (const [go, back, there] of [['goBack', 'goForward', before], ['goForward', 'goBack', /\/cas$/]] as const) {
      const stored = await read(field)
      const typed = await change(field)
      // Kept: asked again at the next press, not at the one after
      for (let press = 0; press < 2; press++) {
        await page[go]()
        await expect(leave(page)).toBeVisible()
        await expect(page).toHaveURL(here)
        await answer(page, 'Keep editing')
        await expect(page).toHaveURL(here)
        expect(await read(field)).toBe(typed)
      }
      await page[go]()
      await answer(page, 'Discard changes')
      await expect(page).toHaveURL(there)
      // Left for good: the address changes before the page does
      await expect(field).toHaveCount(0)
      await page[back]()
      await expect(page).toHaveURL(here)
      await expect(field).toBeEnabled()
      await expect.poll(() => read(field)).toBe(stored)

      await change(field)
      await page[go]()
      await answer(page, 'Save and leave')
      await expect(page).toHaveURL(there)
      await expect(field).toHaveCount(0)
      await page[back]()
      await expect(page).toHaveURL(here)
      await expect(field).toBeEnabled()
      await expect.poll(() => read(field)).toBe(typed)
      expect(await page.evaluate(() => history.length)).toBe(entries)
    }
  })
}

// Playwright's own wait runs in the page, and would wait for a busy one
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

// Two presses before the page answers the first: it must end where it is drawn, the question asked once
for (const [press, back, next, beyond] of [['Back', true, 'certificates', 'cas'], ['Forward', false, 'templates', 'reports']] as const) {
  for (const busy of [250, 600]) {
    test(`two quick ${press} presses on a page busy for ${busy} ms: the address stays the page's, and Discard makes one step`, async ({ page, api: _api }) => {
      await open(page, '/audit')
      // Two pages on each side of the settings, in the same document
      for (const id of ['cas', 'certificates', 'settings', 'templates', 'reports']) {
        await side(page, id)
        await expect(page).toHaveURL(new RegExp(`/${id}`))
      }
      for (const id of ['templates', 'settings']) { await page.goBack(); await expect(page).toHaveURL(new RegExp(`/${id}`)) }
      const field = page.locator('#set-show_time')
      await expect(field).toBeEnabled()
      const here = page.url()
      await field.click()
      const cdp = await page.context().newCDPSession(page)
      const { currentIndex, entries } = await cdp.send('Page.getNavigationHistory')
      const go = (steps: number) => cdp.send('Page.navigateToHistoryEntry', { entryId: entries[currentIndex + (back ? -steps : steps)].id })
      const end = page.evaluate((ms) => new Promise<number>((resolve) => setTimeout(() => {
        const until = Date.now() + ms
        while (Date.now() < until);
        resolve(Date.now())
      })), busy)
      await sleep(30)
      const presses = [go(1)]
      await sleep(120)
      const second = Date.now()
      presses.push(go(2))
      expect(second, 'the page was still busy at the second press').toBeLessThan(await end)
      await Promise.all(presses)
      await expect(leave(page)).toBeVisible()
      await expect(page).toHaveURL(here)
      // Settled: nothing moves any more
      await sleep(600)
      await expect(page).toHaveURL(here)
      await expect(field).toBeVisible()
      await answer(page, 'Keep editing')
      await expect(page).toHaveURL(here)
      await page[back ? 'goBack' : 'goForward']()
      await expect(leave(page)).toBeVisible()
      await answer(page, 'Discard changes')
      await expect(page).toHaveURL(new RegExp(`/${next}`))
      await expect(field).toHaveCount(0)
      // The pages beyond are where they were
      await page[back ? 'goBack' : 'goForward']()
      await expect(page).toHaveURL(new RegExp(`/${beyond}`))
    })
  }
}

test.describe('phone', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })
  const drawer = (page: Page) => page.getByTestId('menu-drawer')
  const menu = async (page: Page) => {
    await page.locator('#menu-button').tap()
    await expect(drawer(page)).toBeVisible()
  }
  const pick = (page: Page, id: string) => drawer(page).locator(`a[data-module="${id}"]`).click()
  const started = async (page: Page) => {
    await open(page, '/audit')
    await menu(page)
    await pick(page, 'settings')
    await expect(page).toHaveURL(/\/settings/)
  }

  test('a change pending and the menu open: Back closes the menu, the next one asks', async ({ page, api: _api }) => {
    await started(page)
    await page.goto(page.url().replace(/\/settings.*/, '/settings?tab=general'))
    await menu(page)
    await pick(page, 'audit')
    await expect(page).toHaveURL(/\/audit$/)
    await page.goBack()
    const field = page.locator('#set-show_time')
    await expect(field).toBeEnabled()
    const here = page.url()
    const stored = await field.isChecked()
    await field.click()
    await menu(page)
    await page.goBack()
    await expect(drawer(page)).toHaveCount(0)
    await expect(leave(page)).toHaveCount(0)
    await expect(page).toHaveURL(here)
    await expect(field).toBeChecked({ checked: !stored })
    // From the menu: asked, kept, then left
    await menu(page)
    await pick(page, 'cas')
    await expect(drawer(page)).toHaveCount(0)
    await answer(page, 'Keep editing')
    await expect(page).toHaveURL(here)
    await expect(field).toBeChecked({ checked: !stored })
    await menu(page)
    await pick(page, 'cas')
    await answer(page, 'Discard changes')
    await expect(page).toHaveURL(/\/cas$/)
    await page.goBack()
    await expect(page).toHaveURL(here)
    await expect(field).toBeChecked({ checked: stored })
  })

  test('reloaded with the menu open: one Back leaves the page', async ({ page, api: _api }) => {
    await started(page)
    await menu(page)
    await page.reload()
    await expect(page.locator('#main-title')).toBeVisible()
    await expect(drawer(page)).toHaveCount(0)
    await expect.poll(() => page.evaluate(() => !!history.state?.menuDrawer)).toBe(false)
    await page.goBack()
    await expect(page).toHaveURL(/\/audit$/)
  })

  test('Forward after the menu was closed by Back leads nowhere, and costs no Back', async ({ page, api: _api }) => {
    await started(page)
    await menu(page)
    await page.goBack()
    await expect(drawer(page)).toHaveCount(0)
    await page.goForward()
    await expect.poll(() => page.evaluate(() => !!history.state?.menuDrawer)).toBe(false)
    await page.goBack()
    await expect(page).toHaveURL(/\/audit$/)
  })
  // A tap as the screen gives it: the browser's own, its click asked of the page as soon as it answers
  const tapAt = (cdp: CDPSession, { x, y }: { x: number; y: number }) => Promise.all([
    cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] }),
    cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }),
  ])
  for (const busy of [300, 600, 900]) {
    test(`the menu closed then a link tapped on a page busy for ${busy} ms: the page opened is the address's`, async ({ page, api: _api }) => {
      await started(page)
      const link = page.locator('.masthead a.brand')
      const { x, y, width, height } = (await link.boundingBox())!
      await menu(page)
      const cdp = await page.context().newCDPSession(page)
      const size = page.viewportSize()!
      // Both taps wait for the page: the second is answered before the step back out of the menu's entry
      const end = page.evaluate((ms) => new Promise<number>((resolve) => setTimeout(() => {
        const until = Date.now() + ms
        while (Date.now() < until);
        resolve(Date.now())
      })), busy)
      await sleep(30)
      const taps = [tapAt(cdp, { x: size.width - 4, y: size.height / 2 })]
      await sleep(120)
      const second = Date.now()
      taps.push(tapAt(cdp, { x: x + width / 2, y: y + height / 2 }))
      expect(second, 'the page was still busy at the second tap').toBeLessThan(await end)
      await Promise.all(taps)
      await expect(drawer(page)).toHaveCount(0)
      await expect(page.locator('#main-title')).toHaveText('Overview')
      await sleep(600)
      await expect(page).toHaveURL(/\/$/)
      await expect(page.locator('#main-title')).toHaveText('Overview')
      await page.goBack()
      await expect(page).toHaveURL(/\/settings/)
      await expect(page.locator('#set-show_time')).toBeVisible()
    })
  }

  test('two entries back at once with the menu open: the page follows the address', async ({ page, api: _api }) => {
    await started(page)
    await menu(page)
    await page.evaluate(() => history.go(-2))
    await expect(page).toHaveURL(/\/audit$/)
    await expect(drawer(page)).toHaveCount(0)
    await expect(page.locator('#main-title')).toHaveText('Activity')
    await expect(page.locator('#set-show_time')).toHaveCount(0)
  })
})
