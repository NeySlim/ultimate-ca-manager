import type { Page } from '@playwright/test'
import { test, expect, createCA, issueCert } from './support/fixtures'

// The dock never takes the list's place: at the bottom it leaves three rows under the page head, at
// the right the row of views scrolls inside the list's column instead of running under it.

/** The page alone reads `inspector` as the account's dock preference; a write is answered, never stored. */
async function dockPreference(page: Page, inspector: Record<string, unknown>) {
  const writes: string[] = []
  await page.route('**/api/v2/account/preferences', async (route) => {
    if (route.request().method() !== 'GET') {
      writes.push(route.request().postData() || '')
      return route.fulfill({ status: 200, contentType: 'application/json', body: '{"data":{}}' })
    }
    const response = await route.fetch()
    const body = await response.json()
    body.data = { ...(body.data || {}), inspector }
    return route.fulfill({ response, json: body })
  })
  await page.route('**/api/v2/auth/verify', async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    if (body?.data) body.data.preferences = { ...(body.data.preferences || {}), inspector }
    return route.fulfill({ response, json: body })
  })
  return writes
}

async function openFirstCertificate(page: Page) {
  await page.goto('/certificates')
  await expect(page.locator('h1#main-title')).toBeVisible()
  const row = page.locator('.atl .table-scroll tbody button[data-open]:visible').first()
  await expect(row).toBeVisible()
  await row.click()
  await expect(page.locator('#inspector .dock-body')).toBeVisible()
}

/** Rows of the list wholly shown between its sticky header and the dock. */
const shownRows = (page: Page) => page.evaluate(() => {
  const scroll = [...document.querySelectorAll('.atl .page-content .table-scroll')].find((el) => el.getClientRects().length > 0) as HTMLElement
  const head = scroll.querySelector('thead')!.getBoundingClientRect()
  const view = scroll.getBoundingClientRect()
  const dock = document.getElementById('inspector')!.getBoundingClientRect()
  const bottom = Math.min(view.bottom, dock.top)
  return [...scroll.querySelectorAll('tbody tr')].filter((tr) => {
    const r = tr.getBoundingClientRect()
    return r.height > 0 && r.top >= head.bottom - 1 && r.bottom <= bottom + 1
  }).length
})

for (const [width, height] of [[1280, 720], [1000, 700]]) {
  test.describe(`bottom dock at ${width}x${height}`, () => {
    test.use({ viewport: { width, height } })

    test('three rows of the list stay in view, at the default height and grown', async ({ page, api }) => {
      const ca = await createCA(api)
      for (let i = 0; i < 4; i++) await issueCert(api, ca.id)
      await dockPreference(page, { position: 'bottom', height: 278, width: 460 })
      await openFirstCertificate(page)
      await expect.poll(() => shownRows(page), { message: 'default height' }).toBeGreaterThanOrEqual(3)
      // The size button is off under one 20 px step between the floor and the ceiling the list leaves, else moves a step
      const size = page.locator('#inspector [data-action="dock-size"]')
      const grip = page.locator('#dock-resize')
      const bound = async (name: string) => Number(await grip.getAttribute(name))
      const play = (await bound('aria-valuemax')) - (await bound('aria-valuemin'))
      if (play < 20) await expect(size).toBeDisabled()
      else {
        await expect(size).toBeEnabled()
        const before = await bound('aria-valuenow')
        await size.click()
        await expect.poll(async () => Math.abs((await bound('aria-valuenow')) - before)).toBeGreaterThanOrEqual(20)
      }
      await expect.poll(() => shownRows(page), { message: 'grown' }).toBeGreaterThanOrEqual(3)
    })

    test('a remembered height too tall for the window is held back on screen, not rewritten', async ({ page, api }) => {
      const ca = await createCA(api)
      for (let i = 0; i < 4; i++) await issueCert(api, ca.id)
      const writes = await dockPreference(page, { position: 'bottom', height: 450, width: 460 })
      await openFirstCertificate(page)
      await expect.poll(() => shownRows(page)).toBeGreaterThanOrEqual(3)
      expect(writes.filter((w) => w.includes('"height"'))).toEqual([])
    })
  })
}

test.describe('bottom dock without room to grow, at 1280x720', () => {
  test.use({ viewport: { width: 1280, height: 720 } })

  test('End and the up arrow at the ceiling keep the saved height; a shrink is saved, Reduce goes to the floor or is off', async ({ page, api }) => {
    const ca = await createCA(api)
    for (let i = 0; i < 4; i++) await issueCert(api, ca.id)
    const writes = await dockPreference(page, { position: 'bottom', height: 278, width: 460 })
    await openFirstCertificate(page)
    const grip = page.locator('#dock-resize')
    // The list leaves the dock less than its saved 278 px
    await expect.poll(async () => Number(await grip.getAttribute('aria-valuemax'))).toBeLessThan(278)
    const heights = () => writes.map((w) => JSON.parse(w)?.inspector?.height ?? JSON.parse(w)?.preferences?.inspector?.height).filter((h) => h !== undefined)
    await grip.focus()
    await page.keyboard.press('End')
    await page.keyboard.press('ArrowUp')
    await page.waitForTimeout(600)
    expect(heights().filter((h) => h < 278)).toEqual([])
    await page.keyboard.press('ArrowDown')
    await expect.poll(() => heights().some((h) => h < 278), { message: 'a shrink is saved' }).toBe(true)
    // Back at the ceiling the dock cannot grow: the size button reduces it to its floor, or is off under one 20 px step of play
    await page.keyboard.press('End')
    const size = page.locator('#inspector [data-action="dock-size"]')
    await expect(size).toHaveAttribute('aria-label', 'Reduce the inspector')
    const ceiling = Number(await grip.getAttribute('aria-valuenow'))
    const floor = Number(await grip.getAttribute('aria-valuemin'))
    if (ceiling - floor < 20) {
      await expect(size).toBeDisabled()
      return
    }
    await size.click()
    await expect.poll(async () => Number(await grip.getAttribute('aria-valuenow'))).toBe(floor)
    await expect(size).toHaveAttribute('aria-label', 'Enlarge the inspector')
  })
})

// ACME draws its dock through the view's slot (a portal in .dock-slot): its list keeps its three rows as well
const ACCOUNTS = Array.from({ length: 12 }, (_, i) => ({
  id: i + 1, account_id: `acct-${i + 1}`, contact: [`mailto:ops-${i + 1}@example.com`], status: 'valid', orders_count: 0,
  key_type: 'EC-P256', created_at: new Date(Date.UTC(2026, 10, 1 - i)).toISOString(),
}))
for (const [width, height, stored] of [[1280, 720, 278], [1000, 700, 450]]) {
  test.describe(`ACME bottom dock at ${width}x${height}, ${stored} px remembered`, () => {
    test.use({ viewport: { width, height } })

    test('the accounts list keeps three rows in view', async ({ page, api: _api }) => {
      await dockPreference(page, { position: 'bottom', height: stored, width: 460 })
      await page.route((url) => url.pathname === '/api/v2/acme/accounts', (route) => route.fulfill({
        status: 200, contentType: 'application/json',
        body: JSON.stringify({ data: ACCOUNTS, meta: { total: ACCOUNTS.length, page: 1, per_page: 100 } }),
      }))
      await page.goto('/acme')
      await expect(page.locator('h1#main-title')).toBeVisible()
      const row = page.locator('.atl .table-scroll tbody button[data-open]:visible').first()
      await expect(row).toBeVisible()
      await row.click()
      await expect(page.locator('.dock-slot #inspector')).toBeVisible()
      await expect.poll(() => shownRows(page)).toBeGreaterThanOrEqual(3)
    })
  })
}

test.describe('right dock at 1280x720, 720 px wide', () => {
  test.use({ viewport: { width: 1280, height: 720 } })

  test('every view of the list is reachable and clear of the dock', async ({ page, api }) => {
    await issueCert(api, (await createCA(api)).id)
    await dockPreference(page, { position: 'right', height: 278, width: 720 })
    await openFirstCertificate(page)
    await expect(page.locator('.atl #app')).toHaveClass(/dock-right/)
    const views = page.locator('.atl .page-content .views .view-btn')
    const last = views.last()
    await last.scrollIntoViewIfNeeded()
    const clear = () => last.evaluate((el) => {
      const r = el.getBoundingClientRect()
      const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
      const column = el.closest('.page-content')!.getBoundingClientRect()
      return !!hit && el.contains(hit) && r.right <= column.right + 1
    })
    await expect.poll(clear).toBe(true)
    await last.click()
    await expect(last).toHaveAttribute('aria-pressed', 'true')
    // The row stays in its column: nothing of it is drawn under the dock
    const row = await page.locator('.atl .page-content .views').evaluate((el) => ({
      right: el.getBoundingClientRect().right, column: el.closest('.page-content')!.getBoundingClientRect().right,
    }))
    expect(row.right).toBeLessThanOrEqual(row.column + 1)
  })
})
