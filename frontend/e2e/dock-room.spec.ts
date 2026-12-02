import type { Page } from '@playwright/test'
import { test, expect, createCA, issueCert } from './support/fixtures'

// The dock never takes the list's place: at the bottom it leaves three rows under the page head.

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
  const scroll = document.querySelector('.atl .page-content .table-scroll') as HTMLElement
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
      await page.locator('#inspector [data-action="dock-size"]').click()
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
