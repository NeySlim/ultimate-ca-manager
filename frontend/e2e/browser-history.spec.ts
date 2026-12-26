import { test, expect, open, createCA, uid, type Api } from './support/fixtures'
import type { Locator, Page } from '@playwright/test'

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
})
