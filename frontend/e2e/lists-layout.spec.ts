import { test, expect, createCA, createUser, seedOnce } from './support/fixtures'

// The lists beyond Certificats: one density for every list (M:1108) and the sort and page footer of
// the module lists, measured where jsdom cannot: row heights, the footer's place and the phone width
// Polled: a row measured while the list re-renders reads 0
const rowHeights = (page) => page.locator('.atl tbody tr').evaluateAll((rows) => rows.map((r) => Math.round(r.getBoundingClientRect().height)))

test.describe('desktop', () => {
  test.use({ viewport: { width: 1600, height: 1000 } })

  test('the density chosen on Certificates gives every list its rows, after a reload too', async ({ page, api }) => {
    // Signed in, with a CA for the CRL / OCSP list to have rows
    await createCA(api)
    await page.goto('/users')
    await expect(page.locator('.atl tbody tr').first()).toBeVisible()
    await expect.poll(async () => [...new Set(await rowHeights(page))]).toEqual([36])
    await page.goto('/certificates')
    const toggle = page.getByRole('button', { name: 'Comfortable density' })
    await toggle.click()
    await expect(toggle).toHaveAttribute('aria-pressed', 'true')
    await expect(page.locator('.atl #app')).toHaveClass(/comfortable/)
    await page.goto('/users')
    await expect(page.locator('.atl tbody tr').first()).toBeVisible()
    await expect.poll(async () => [...new Set(await rowHeights(page))]).toEqual([44])
    await page.reload()
    await expect(page.locator('.atl tbody tr').first()).toBeVisible()
    await expect.poll(async () => [...new Set(await rowHeights(page))]).toEqual([44])
    await page.goto('/certificates')
    await page.getByRole('button', { name: 'Comfortable density' }).click()
    await page.goto('/crl-ocsp')
    await expect(page.locator('.atl tbody tr').first()).toBeVisible()
    await expect.poll(async () => [...new Set(await rowHeights(page))]).toEqual([36])
  })

  test('a long CRL / OCSP list sorts from its headers and pages under the table', async ({ page, api }) => {
    for (let i = 0; i < 11; i += 1) await createCA(api)
    await page.goto('/crl-ocsp')
    const zone = page.locator('.atl')
    await expect(zone.locator('tbody tr').first()).toBeVisible()
    // Pages of 10 to show the controls with the CAs of any run: the footer closes the table frame
    const footer = zone.locator('footer.table-footer')
    await footer.getByRole('combobox', { name: 'Rows per page' }).selectOption('10')
    await expect(zone.locator('tbody tr')).toHaveCount(10)
    const frame = await zone.locator('.table-container').boundingBox()
    const foot = await footer.boundingBox()
    expect(frame && foot).toBeTruthy()
    // One line of controls under its rule
    expect(Math.round(foot!.height)).toBe(40)
    expect(Math.abs(foot!.y + foot!.height - (frame!.y + frame!.height))).toBeLessThanOrEqual(1)
    await footer.getByRole('button', { name: 'Next page' }).click()
    await expect(footer).toContainText('2 /')
    const header = zone.getByRole('columnheader', { name: 'CRL', exact: true })
    await header.getByRole('button').click()
    await expect(header).toHaveAttribute('aria-sort', 'ascending')
    await expect(footer).toContainText('1 /')
    await header.getByRole('button').click()
    await expect(header).toHaveAttribute('aria-sort', 'descending')
  })

  test('the Authorities list view pages under its table', async ({ page, api }) => {
    for (let i = 0; i < 11; i += 1) await createCA(api)
    await page.goto('/cas')
    await page.getByRole('button', { name: 'List', exact: true }).click()
    const footer = page.locator('.atl footer.table-footer')
    await expect(footer).toBeVisible()
    await footer.getByRole('combobox', { name: 'Rows per page' }).selectOption('10')
    await expect(page.locator('.atl tbody tr')).toHaveCount(10)
    await expect(footer.getByRole('button', { name: 'Next page' })).toBeEnabled()
  })
})

test.describe('phone', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('a paged module list keeps its footer within the screen', async ({ page, api }) => {
    for (let i = 0; i < 11; i += 1) await createUser(api, 'viewer')
    await page.goto('/users')
    const footer = page.locator('.atl footer.table-footer')
    await expect(footer).toBeVisible()
    const foot = await footer.boundingBox()
    expect(foot!.x).toBeGreaterThanOrEqual(0)
    expect(foot!.x + foot!.width).toBeLessThanOrEqual(390)
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  })

  // `api` signs the page in
  test('a toolbar of a search field and one icon button keeps them on one line, or the button beside the state pills', async ({ page, api }) => {
    await feedAcme(page)
    await seedOnce('lists-layout-crl', () => createCA(api))
    for (const path of ['/acme', '/crl-ocsp']) {
      await page.goto(path)
      const toolbar = page.locator('.atl .page-content .toolbar').first()
      await expect(toolbar.locator('.search')).toBeVisible()
      // Read at once, the list there: the pills take the line under the search, and the button ends theirs
      await page.waitForLoadState('networkidle')
      const { field, button } = await toolbar.evaluate((el) => {
        const box = (e: Element) => { const { x, y, width, height } = e.getBoundingClientRect(); return { x, y, width, height } }
        return { field: box(el.querySelector('.state-chips') || el.querySelector('.search')!), button: box(el.querySelector(':scope > .icon-btn')!) }
      })
      expect(button.y, path).toBeLessThan(field.y + field.height)
      expect(button.x + button.width, path).toBeLessThanOrEqual(390)
    }
  })
})

/** One ACME account and one certificate, fed to the page alone: an empty ACME list shows no toolbar. */
const feedAcme = async (page) => {
  const listed = (path: string, row: object) => page.route((url) => url.pathname === path, (route) => route.request().method() !== 'GET' ? route.continue()
    : route.fulfill({ json: { data: [{ id: 1, created_at: new Date().toISOString(), ...row }], meta: { total: 1, page: 1, per_page: 100, cas: [] } } }))
  await listed('/api/v2/acme/accounts', { account_id: 'e2e-account', contact: ['mailto:ops@example.com'], status: 'valid', orders_count: 0, key_type: 'EC-P256' })
  await listed('/api/v2/acme/history', { common_name: 'www.example.com', source: 'acme', issuer: 'E2E CA', valid_to: new Date(Date.now() + 864e5 * 60).toISOString(), order: {} })
}

// Wide windows: a list's search field stops at 540 px, its filters follow it, its tools sit at the right edge
const SEARCH_MAX = 540
const LISTS = ['/certificates', '/csrs', '/cas', '/templates', '/users', '/rbac', '/truststore', '/policies', '/hsm', '/acme',
  '/crl-ocsp', '/ssh/cas', '/ssh/certificates', '/user-certificates', '/audit', '/logs', '/acme?tab=history']
for (const width of [1280, 1600, 1920, 2560]) {
  test(`at ${width}px the search of a list stops at 540 px, filters after it, tools at the right`, async ({ page, api }) => {
    test.setTimeout(120_000)
    // A CA name that widens the CA filter to its cap, whatever the other files left
    await seedOnce('lists-layout-long-ca', () => createCA(api, { commonName: 'A certification authority named at length for the filter' }))
    await feedAcme(page)
    await page.setViewportSize({ width, height: 1000 })
    let tooled = 0
    for (const path of LISTS) {
      await page.goto(path)
      const toolbar = page.locator('.atl .page-content .toolbar:has(> .search)').first()
      await expect(toolbar.locator('> .search'), path).toBeVisible()
      const m = await toolbar.evaluate((el) => {
        const r = (e: Element) => { const b = e.getBoundingClientRect(); return { x: b.x, right: b.right, width: b.width } }
        const kids = [...el.children].filter((k) => k.getBoundingClientRect().width > 0)
        const search = el.querySelector(':scope > .search')!
        const after = kids[kids.indexOf(search) + 1]
        const tools = kids.filter((k) => k.matches('.tools-divider, .btn, .icon-btn'))
        const c = getComputedStyle(el)
        return {
          left: r(el).x + parseFloat(c.paddingLeft), right: r(el).right - parseFloat(c.paddingRight),
          search: r(search), after: after ? { ...r(after), tool: after.matches('.tools-divider, .btn, .icon-btn') } : null,
          firstTool: tools.length ? r(tools[0]) : null, last: r(kids[kids.length - 1]), lastIsTool: tools.includes(kids[kids.length - 1]),
          beforeTools: tools.length ? r(kids[kids.indexOf(tools[0]) - 1]) : null,
          overflow: el.scrollWidth > el.clientWidth + 1, floor: parseFloat(getComputedStyle(search).minWidth) || 0,
        }
      })
      expect(Math.abs(m.search.x - m.left), `${path}: field at the left`).toBeLessThanOrEqual(1)
      expect(m.overflow, `${path}: nothing past the toolbar`).toBe(false)
      // Short of room (Certificates at 1280 px: three filters and four tools), the field gives up only the room
      // missing, above its floor: the tools then follow the filters at one gap and the divider's margin
      const full = Math.abs(m.search.width - SEARCH_MAX) <= 1
      if (!full) {
        expect(m.search.width, `${path}: field of ${m.search.width} px`).toBeLessThan(SEARCH_MAX)
        expect(m.search.width, `${path}: field of ${m.search.width} px`).toBeGreaterThanOrEqual(m.floor)
        // A toolbar without tools is filled to its right edge
        expect(m.firstTool && m.beforeTools ? m.firstTool.x - m.beforeTools.right : m.right - m.last.right,
          `${path}: field of ${m.search.width} px with room left before the tools`).toBeLessThanOrEqual(8 + 3 + 1)
      }
      // what follows the field that is not a tool (a filter, a switch of view) starts a gap after it, two past an empty status
      if (m.after && !m.after.tool) {
        expect(m.after.x - m.search.right, `${path}: filters after the field`).toBeGreaterThanOrEqual(8 - 1)
        expect(m.after.x - m.search.right, `${path}: filters after the field`).toBeLessThanOrEqual(16 + 1)
      }
      if (m.lastIsTool) {
        tooled += 1
        expect(Math.abs(m.last.right - m.right), `${path}: tools at the right edge`).toBeLessThanOrEqual(1)
        if (full) expect(m.firstTool!.x, `${path}: room between the filters and the tools`).toBeGreaterThan(m.search.right + 100)
      }
    }
    expect(tooled).toBeGreaterThanOrEqual(5)
  })
}

// At 876 px (the menu folded) the field takes the room the toolbar leaves, between its 170 px floor and the 540 px cap. That room
// follows the data: the source filter is as wide as its longest option (« Approval workflow » once another file
// approved an issuance), so each case pins the sources and the tags the server lists, the long CA name loaded
const SEARCH_FLOOR = 170
for (const [name, sources, roomy, tag] of [
  ['the sources of an empty list', [], true, null],
  ['the sources an approved issuance adds', ['approval', 'import', 'manual', 'upload'], false, null],
  // A CA with a tag adds a fourth filter (#499)
  ['the filter by CA tag', [], false, 'Production'],
] as const) {
  test(`at 876px the search of a list keeps the room its toolbar leaves, under 540 px, with ${name}`, async ({ page, api }) => {
    await seedOnce('lists-layout-long-ca', () => createCA(api, { commonName: 'A certification authority named at length for the filter' }))
    await page.route((url) => url.pathname === '/api/v2/certificates/stats', async (route) => {
      const response = await route.fetch()
      const body = await response.json()
      body.data = { ...(body.data || {}), sources }
      return route.fulfill({ response, json: body })
    })
    // The tags too: another file may be tagging a CA
    await page.route((url) => url.pathname === '/api/v2/cas', async (route) => {
      const response = await route.fetch()
      const body = await response.json()
      body.data = body.data.map((ca, i) => ({ ...ca, effective_tag: i ? null : tag }))
      return route.fulfill({ response, json: body })
    })
    await page.setViewportSize({ width: 876, height: 1000 })
    const stats = page.waitForResponse((r) => new URL(r.url()).pathname === '/api/v2/certificates/stats')
    await page.goto('/certificates')
    await stats  // « All sources » is there before the stats: wait for them, not for the option count alone
    const toolbar = page.locator('.atl .page-content .toolbar:has(> .search)').first()
    // Measured once the filters hold their options: an empty select is narrower than a loaded one
    await expect(toolbar.locator('#source-filter option')).toHaveCount(1 + sources.length)
    await expect(toolbar.locator('#ca-filter option', { hasText: 'named at length' })).toHaveCount(1)
    await expect(toolbar.locator('#ca-tag-filter')).toHaveCount(tag ? 1 : 0)
    await expect.poll(() => toolbar.evaluate((el, cap) => {
      const kids = [...el.children].filter((k) => k.getBoundingClientRect().width > 0)
      const field = el.querySelector(':scope > .search')!.getBoundingClientRect().width
      const tools = kids.filter((k) => k.matches('.tools-divider, .btn, .icon-btn'))
      // The divider's auto margin pins the tools right: room left shows between them and the filters
      const room = tools.length ? tools[0].getBoundingClientRect().x - kids[kids.indexOf(tools[0]) - 1].getBoundingClientRect().right : 0
      // under its cap the field leaves no room before the tools, and nothing passes the toolbar
      return (field >= cap - 1 || room <= 8 + 3 + 1) && el.scrollWidth <= el.clientWidth
    }, SEARCH_MAX)).toBe(true)
    const field = (await toolbar.locator('> .search').boundingBox())!
    expect(field.width).toBeGreaterThanOrEqual(SEARCH_FLOOR)
    expect(field.width).toBeLessThanOrEqual(SEARCH_MAX + 1)
    // Short filters leave the field more than its floor
    if (roomy) expect(field.width).toBeGreaterThan(SEARCH_FLOOR)
  })
}
