import { test, expect, createCA, issueCert } from './support/fixtures'

// Base components at the Atelier geometry: 32 px buttons with a 4 px radius (6 px in Aurore), 36 px fields,
// 16 px check boxes, the 760 px dialog and the 220 px theme menu (eight family items, three modes)
const EPS = 1
type Box = { x: number; y: number; width: number; height: number }
const box = async (locator): Promise<Box> => {
  const b = await locator.boundingBox()
  expect(b).not.toBeNull()
  return b as Box
}
const near = (value: number, target: number) => expect(Math.abs(value - target)).toBeLessThanOrEqual(EPS)

test.use({ viewport: { width: 1600, height: 1000 } })

test('settings fields, buttons and check lines follow the mockup', async ({ page, api }) => {
  await page.goto('/settings?tab=security')
  const frame = page.locator('#set-title-security')
  await expect(frame).toBeVisible()
  const radius = (await page.evaluate(() => document.documentElement.dataset.theme || '')).startsWith('aurore') ? '6px' : '4px'

  const field = page.locator('#set-sec-security .field input:not([type="checkbox"]):visible').first()
  near((await box(field)).height, 36)
  expect(await field.evaluate((el) => getComputedStyle(el).borderTopLeftRadius)).toBe(radius)

  const check = page.locator('#set-sec-security .checkbox-line input[type="checkbox"]:visible').first()
  const c = await box(check)
  near(c.width, 16)
  near(c.height, 16)

  const button = page.locator('#set-sec-security .btn:visible').first()
  const b = await box(button)
  near(b.height, 32)
  expect(await button.evaluate((el) => getComputedStyle(el).borderTopLeftRadius)).toBe(radius)
  expect(await button.evaluate((el) => getComputedStyle(el).fontSize)).toBe('14px')
  expect(await page.evaluate(() => getComputedStyle(document.body).fontSize)).toBe('14px')
})

test('the export dialog is the 760 px dialog with translated actions', async ({ page, api }) => {
  // Its own certificate, searched: the list may be empty, or changed by tests running beside
  const cert = await issueCert(api, (await createCA(api)).id)
  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(cert.common_name)
  const row = page.locator('tbody tr').filter({ hasText: cert.common_name })
  await expect(row).toBeVisible()
  await row.locator('button.entity-name').click()
  await page.locator('#inspector .dock-heading').getByRole('button', { name: 'Export', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  near((await box(dialog)).width, 760)
  await expect(dialog.getByRole('button', { name: 'Close' })).toBeVisible()
})

// The family group: the instance's default first, then the seven families; the mode group: three modes
const FAMILY_ITEMS = ['Instance theme', 'Atelier', 'Aurore', 'Sunset', 'Métal', 'Verre', 'Encre', 'Phosphore']
const MODE_ITEMS = ['System', 'Dark', 'Light']

// The sign-in page's; in the console the choice is in the account menu (side-nav.spec.ts)
test('the theme menu is 220 px: the instance theme and seven families, then the three modes', async ({ page }) => {
  await page.goto('/login')
  await page.getByRole('button', { name: /^Theme: / }).click()
  const menu = page.getByRole('menu', { name: 'Theme' })
  await expect(menu).toBeVisible()
  await page.evaluate(() => document.fonts.ready.then(() => undefined))
  near((await box(menu)).width, 220)
  await expect(menu.getByRole('group')).toHaveCount(2)
  const families = menu.getByRole('group', { name: 'Theme' }).getByRole('menuitemradio')
  await expect(families).toHaveCount(FAMILY_ITEMS.length)
  for (const [i, name] of FAMILY_ITEMS.entries()) await expect(families.nth(i).locator('.pop-label')).toHaveText(new RegExp(`^${name}`))
  const modes = menu.getByRole('group', { name: 'Mode' }).getByRole('menuitemradio')
  await expect(modes).toHaveCount(MODE_ITEMS.length)
  for (const [i, name] of MODE_ITEMS.entries()) await expect(modes.nth(i).locator('.pop-label')).toHaveText(new RegExp(`^${name}`))
  await expect(menu.getByRole('menuitemradio')).toHaveCount(FAMILY_ITEMS.length + MODE_ITEMS.length)
  const item = await box(menu.getByRole('menuitemradio', { name: 'Dark', exact: true }))
  near(item.height, 36)
})

for (const lng of ['en', 'fr', 'de', 'ru']) {
  test(`the theme menu keeps 220 px in ${lng}: every label and its note on one line, nothing cut`, async ({ page }) => {
    await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lng)
    await page.goto('/login')
    await expect(page.locator('html')).toHaveAttribute('lang', lng)
    await page.locator('#theme-button').click()
    const menu = page.locator('#theme-menu')
    await expect(menu).toBeVisible()
    await page.evaluate(() => document.fonts.ready.then(() => undefined))
    near((await box(menu)).width, 220)
    await expect(menu.getByRole('menuitemradio')).toHaveCount(FAMILY_ITEMS.length + MODE_ITEMS.length)
    // A wrapped text node has two client rects; a cut one overflows its button
    const faults = await menu.evaluate((el) => [...el.querySelectorAll('[role="menuitemradio"]')].flatMap((b) => {
      const out: string[] = []
      if (b.scrollWidth > b.clientWidth) out.push(`${b.textContent}: overflows`)
      const walker = document.createTreeWalker(b, NodeFilter.SHOW_TEXT)
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        if (!n.textContent?.trim()) continue
        const range = document.createRange()
        range.selectNodeContents(n)
        if (range.getClientRects().length > 1) out.push(`${n.textContent}: wraps`)
      }
      return out
    }))
    expect(faults).toEqual([])
  })
}
