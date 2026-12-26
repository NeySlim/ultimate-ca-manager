import { test, expect } from './support/fixtures'
import { freezeApi } from './support/frozen'

// The views of a protocol page are tabs under its head; short of room the row scrolls, the shown tab
// brought into sight, and the page never does; the settings table of contents scrolls on its own when taller than the page
const EPS = 1
type Box = { x: number; y: number; width: number; height: number }
const box = async (locator): Promise<Box> => {
  const b = await locator.boundingBox()
  expect(b).not.toBeNull()
  return b as Box
}
// The element a click at the centre of the locator would reach is the locator itself (nothing covers it)
const reachable = (locator) => locator.evaluate((el) => {
  const r = el.getBoundingClientRect()
  const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)
  return !!hit && (hit === el || el.contains(hit))
})

test.describe('the views of a protocol page', () => {
  test.use({ viewport: { width: 1860, height: 1000 } })

  test('public certificates: a view is reached by its tab and kept in the address; the arrows go on', async ({ page, api }) => {
    await page.goto('/acme-client')
    const tabs = page.getByRole('tablist', { name: 'View' })
    const dns = tabs.getByRole('tab', { name: /^DNS providers/ })
    await dns.click()
    await expect(page).toHaveURL(/\/acme-client\?tab=dns$/)
    await expect(dns).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', 'acme-client-view-tab-dns')
    await expect(page.getByRole('button', { name: 'Add Provider' }).first()).toBeVisible()
    await dns.press('ArrowRight')
    await expect(page).toHaveURL(/\/acme-client\?tab=domains$/)
    await expect(tabs.getByRole('tab', { name: /^Domains/ })).toBeFocused()
    await expect(tabs.getByRole('tab')).toHaveCount(7)
    // The settings close the row
    await expect(tabs.getByRole('tab').last()).toHaveText('Settings')
    await expect(page.getByRole('button', { name: 'More', exact: true })).toHaveCount(0)
  })

  test('a former address of the one ACME page leads to the page that holds the view now', async ({ page, api }) => {
    for (const [from, to] of [['/acme?tab=dns', /\/acme-client\?tab=dns$/], ['/acme?tab=upstream', /\/acme-client\?tab=accounts$/],
      ['/acme?tab=letsencryptorders', /\/acme-client$/], ['/acme?tab=eab', /\/acme\?tab=eab$/]] as const) {
      await page.goto(from)
      await expect(page).toHaveURL(to)
      await expect(page.locator('h1#main-title')).toBeVisible()
    }
  })

  test('SCEP: a view is reached by its tab and kept in the address', async ({ page, api }) => {
    await page.goto('/scep-config')
    const requests = page.getByRole('tablist', { name: 'View' }).getByRole('tab', { name: /^Requests/ })
    await requests.click()
    await expect(page).toHaveURL(/\/scep-config\?tab=requests$/)
    await expect(requests).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByRole('tabpanel').locator('.table-workspace')).toBeVisible()
  })
})

for (const [width, height] of [[1000, 800], [390, 844]]) {
  test.describe(`${width} px`, () => {
    test.use({ viewport: { width, height } })

    test('the ACME views stay in one row that scrolls on its own, the shown one in sight', async ({ page, api }) => {
      // The counters widen the tabs: read once, as other tests add accounts and orders
      await freezeApi(page)
      await page.goto('/acme')
      const tabs = page.getByRole('tablist', { name: 'View' })
      await expect(tabs.getByRole('tab').first().locator('.counter')).toBeVisible()
      await expect(tabs.getByRole('tab')).toHaveCount(7)
      const row = await box(page.locator('.page-views'))
      const head = await box(page.locator('.page-head'))
      expect(row.x).toBeGreaterThanOrEqual(head.x - EPS)
      expect(row.x + row.width).toBeLessThanOrEqual(head.x + head.width + EPS)
      const pageFits = () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)
      expect(await pageFits()).toBe(true)
      // The last view, reached from the keyboard, comes into sight whole
      await tabs.getByRole('tab', { name: /^Accounts/ }).focus()
      await page.keyboard.press('End')
      await expect(page).toHaveURL(/\/acme\?tab=config/)
      const last = tabs.getByRole('tab', { name: 'Settings' })
      await expect(last).toBeFocused()
      await expect.poll(async () => { const b = await box(last); return b.x >= row.x - EPS && b.x + b.width <= row.x + row.width + EPS }).toBe(true)
      expect(await reachable(last)).toBe(true)
      expect(await pageFits()).toBe(true)
      // The arrows go round: the first view is the page's own address
      await last.press('ArrowRight')
      await expect(page).toHaveURL(/\/acme$/)
      const first = tabs.getByRole('tab', { name: /^Accounts/ })
      await expect(first).toBeFocused()
      expect(await reachable(first)).toBe(true)
    })
  })
}

for (const [width, height] of [[1000, 520], [1600, 560]]) {
  test.describe(`settings at ${width} × ${height}`, () => {
    test.use({ viewport: { width, height } })

    test('the table of contents scrolls on its own: its last entry shows and opens its section', async ({ page, api }) => {
      await page.goto('/settings')
      const nav = page.getByRole('navigation', { name: 'Settings sections', exact: true })
      await expect(nav).toBeVisible()
      const view = await box(page.locator('#view-scroll'))
      // Never taller than the scroll area it sticks in
      const n = await box(nav)
      expect(n.y + n.height).toBeLessThanOrEqual(view.y + view.height + EPS)
      expect(await nav.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true)
      // The wheel over the contents scrolls them, not the page
      await nav.hover()
      await page.mouse.wheel(0, 3000)
      const last = nav.getByRole('link').last()
      await expect.poll(async () => {
        const l = await box(last)
        return l.y >= n.y - EPS && l.y + l.height <= n.y + n.height + EPS
      }).toBe(true)
      expect(await reachable(last)).toBe(true)
      const target = await last.getAttribute('data-jump')
      await last.click()
      await expect(page).toHaveURL(new RegExp(`[?&]tab=${target}`))
      await expect(page.locator(`#set-title-${target}`)).toBeFocused()
      // The entry shown is still in view inside the contents
      const l = await box(last)
      const after = await box(nav)
      expect(l.y + l.height).toBeLessThanOrEqual(after.y + after.height + EPS)
    })

    test('a link to the last section shows its entry in the contents', async ({ page, api }) => {
      await page.goto('/settings')
      const nav = page.getByRole('navigation', { name: 'Settings sections', exact: true })
      const target = await nav.getByRole('link').last().getAttribute('data-jump')
      await page.goto(`/settings?tab=${target}`)
      const current = nav.locator('a[aria-current="true"]')
      await expect(current).toHaveAttribute('data-jump', target as string)
      // Inside the contents and inside the scroll area the page shows
      const view = await box(page.locator('#view-scroll'))
      await expect.poll(async () => {
        const c = await box(current)
        const n = await box(nav)
        return c.y >= Math.max(n.y, view.y) - EPS && c.y + c.height <= Math.min(n.y + n.height, view.y + view.height) + EPS
      }).toBe(true)
      expect(await reachable(current)).toBe(true)
    })
  })
}
