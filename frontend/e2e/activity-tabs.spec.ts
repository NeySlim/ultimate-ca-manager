import { test, expect, open, createUser } from './support/fixtures'

// Activity: the audit journal and the system logs are two tabs, each at its own address with its own guard
const tabs = (page) => page.getByRole('main').getByRole('navigation', { name: 'Activity' })
const bar = (page) => page.getByRole('navigation', { name: 'Main navigation' })

test('an administrator goes from one tab to the other, Activity lit on both, the addresses kept', async ({ page, api: _api }) => {
  await open(page, '/audit')
  await expect(tabs(page).getByRole('link')).toHaveText(['Audit', 'System logs'])
  await expect(tabs(page).getByRole('link', { name: 'Audit' })).toHaveAttribute('aria-current', 'page')
  const at = (await tabs(page).boundingBox())!
  await tabs(page).getByRole('link', { name: 'System logs' }).click()
  await expect(page).toHaveURL((url) => url.pathname === '/logs')
  await expect(page.locator('#logs-scroll')).toBeVisible()
  await expect(page).toHaveTitle('System Logs · UCM')
  await expect(tabs(page).getByRole('link', { name: 'System logs' })).toHaveAttribute('aria-current', 'page')
  await expect(bar(page).getByRole('link', { name: 'Activity', exact: true })).toHaveClass(/active/)
  // The row of tabs holds its place from one page to the other
  const then = (await tabs(page).boundingBox())!
  expect(Math.abs(then.y - at.y)).toBeLessThanOrEqual(1)
  expect(Math.abs(then.x - at.x)).toBeLessThanOrEqual(1)
  // The search opens it by its name, the sort of its address kept
  await page.goto('/')
  await page.keyboard.press('Control+k')
  await page.getByRole('dialog').getByRole('combobox').or(page.getByRole('dialog').getByRole('searchbox')).or(page.getByRole('dialog').getByRole('textbox')).first().fill('System Logs')
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL((url) => url.pathname === '/logs')
  await page.goto('/logs?sort=time&order=asc')
  await expect(page.locator('#logs-scroll th[aria-sort]')).toHaveAttribute('aria-sort', 'ascending')
})

test('a pin of the system logs made before keeps opening the tab, and can be removed', async ({ api, signIn }) => {
  const user = await createUser(api, 'admin')
  const { page, api: own } = await signIn(user.username, user.password)
  await own.put('/account/preferences', { pins: ['logs'] })
  await page.goto('/')
  await bar(page).getByRole('link', { name: 'System Logs' }).click()
  await expect(page).toHaveURL((url) => url.pathname === '/logs')
  await expect(bar(page).getByRole('link', { name: 'Activity', exact: true })).toHaveClass(/active/)
  await page.locator('#modules-button').click()
  await page.locator('#pin-logs').click()
  await expect(bar(page).getByRole('link', { name: 'System Logs' })).toHaveCount(0)
  await page.keyboard.press('Escape')
  await page.locator('#modules-button').click()
  await expect(page.locator('#modules-menu a[data-module="logs"]')).toHaveCount(0)
})

test('a reader of the audit log without the system logs sees no row of tabs', async ({ api, signIn }) => {
  const user = await createUser(api, 'auditor')
  const { page } = await signIn(user.username, user.password)
  await open(page, '/audit')
  await expect(page.getByTestId('audit-page')).toBeVisible()
  await expect(page.locator('#audit-records, #audit-scroll').first()).toBeVisible()
  await expect(tabs(page)).toHaveCount(0)
  await page.goto('/logs')
  await expect(page.getByTestId('forbidden-page')).toBeVisible()
})
