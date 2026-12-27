import { test, expect, createCA, issueCert, uid } from './support/fixtures'
import type { Page } from '@playwright/test'

// The overview's widgets in a browser: a compliance rule opens its gaps, a chart reads from the
// keyboard with one tooltip, each chart has its table view, and the page never scrolls sideways.

// Shows the default layout in this page only: another spec may save a preset that hides a card,
// and the shared administrator's preference is never written here.
async function defaultLayout(page: Page) {
  for (const path of ['**/api/v2/auth/verify', '**/api/v2/account/preferences']) {
    await page.route(path, async (route) => {
      if (route.request().method() !== 'GET') return route.continue()
      const response = await route.fetch()
      const body = await response.json()
      const drop = (node: unknown): void => {
        if (Array.isArray(node)) { node.forEach(drop); return }
        if (node && typeof node === 'object') {
          delete (node as Record<string, unknown>).dashboard
          Object.values(node).forEach(drop)
        }
      }
      drop(body)
      // Every card open, whatever the account folded
      const prefs = path.endsWith('verify') ? body?.data && (body.data.preferences ??= {}) : body?.data
      if (prefs) prefs.dashboard = { folded: [] }
      await route.fulfill({ response, json: body })
    })
  }
}

test('a compliance rule opens the certificate list filtered on its gap', async ({ page, api }) => {
  const ca = await createCA(api)
  await issueCert(api, ca.id)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await defaultLayout(page)
  await page.goto('/')
  const card = page.getByRole('region', { name: 'Compliance' })
  // The test's RSA 2048 certificate is a gap of the 3072-bit rule
  const rule = card.locator('a.meter[data-check="rsa_below_3072"]')
  await expect(rule).toBeVisible()
  // A card loading above moves the others between press and release: every card has loaded first
  await expect(page.locator('.sk-card, .sk-metric')).toHaveCount(0)
  await expect(rule.locator('.track')).toHaveAttribute('role', 'img')
  const href = new URL(await rule.getAttribute('href') as string, 'https://ucm.test')
  const filter = { live: 'true', key_algo_prefix: 'RSA', key_bits_below: '3072' }
  expect(href.pathname).toBe('/certificates')
  expect(Object.fromEntries(href.searchParams)).toEqual(filter)
  await rule.click()
  await expect(page).toHaveURL(/\/certificates\?/)
  expect(Object.fromEntries(new URL(page.url()).searchParams)).toEqual(filter)
  await expect(page.getByRole('heading', { level: 1, name: 'Certificates' })).toBeVisible()
})

test('a chart reads day by day from the keyboard, its tooltip following, Escape closing it', async ({ page, api: _api }) => {
  await page.setViewportSize({ width: 1600, height: 1000 })
  await defaultLayout(page)
  await page.goto('/')
  const card = page.getByRole('region', { name: 'Automation health' })
  const chart = card.locator('[data-protocol="acme"] .mirror')
  await expect(chart).toBeAttached()
  // A protocol nobody used yet waits among the services with nothing to report
  if (!await chart.isVisible()) await card.locator('#health-quiet-toggle').click()
  // A card loading above moves the chart and its tooltip: every card has loaded first
  await expect(page.locator('.sk-card, .sk-metric')).toHaveCount(0)
  await chart.focus()
  const tip = page.getByTestId('chart-tip')
  await expect(tip).toBeVisible()
  await expect(chart).toHaveAttribute('aria-describedby', await tip.getAttribute('id') as string)
  const today = await tip.locator('h4').textContent()
  await page.keyboard.press('ArrowLeft')
  await expect(tip.locator('h4')).not.toHaveText(today as string)
  await expect(tip.locator('.row')).toHaveCount(2)
  // The tooltip stays inside the window
  const box = await tip.boundingBox()
  expect(box!.x).toBeGreaterThanOrEqual(0)
  expect(box!.x + box!.width).toBeLessThanOrEqual(1600)
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('chart-tip')).toHaveCount(0)
  await expect(chart).toBeFocused()
})

test('a card shows its figures as a table from its menu, and back', async ({ page, api: _api }) => {
  await page.setViewportSize({ width: 1600, height: 1000 })
  await defaultLayout(page)
  await page.goto('/')
  const card = page.getByRole('region', { name: 'Automation health' })
  const options = card.getByRole('button', { name: 'Options of the Automation health card' })
  await expect(options).toBeVisible()
  // A card loading above moves the button between press and release, and the click never comes
  await expect(page.locator('.sk-card, .sk-metric')).toHaveCount(0)
  await options.click()
  await expect(options).toHaveAttribute('aria-expanded', 'true')
  await card.getByRole('menuitem', { name: 'Table view' }).click()
  const table = card.getByRole('table')
  await expect(table).toBeVisible()
  await expect(table.locator('tbody tr')).toHaveCount(30)
  await expect(card.getByRole('button', { name: 'Download as CSV' })).toBeVisible()
  await card.getByRole('button', { name: 'Options of the Automation health card' }).click()
  await card.getByRole('menuitem', { name: 'Chart view' }).click()
  await expect(card.getByRole('table')).toHaveCount(0)
  await expect(card.locator('.mirror').first()).toBeAttached()
})

for (const [name, width, height] of [['1000 px', 1000, 900], ['a phone', 390, 844]] as const) {
  test(`the overview never scrolls sideways at ${name}`, async ({ page, api: _api }) => {
    await page.setViewportSize({ width, height })
    await defaultLayout(page)
    await page.goto('/')
    for (const region of ['Automation health', 'Compliance', 'Latest operations', 'Expiry horizon', 'Issuances by source', 'Authorities and HSM', 'Revocation coverage']) {
      await expect(page.getByRole('region', { name: region })).toBeVisible()
      await expect(page.getByRole('region', { name: region }).locator('.sk-body')).toHaveCount(0)
    }
    // Every card keeps its « … » at the top right, beside its title
    for (const card of await page.locator('.dash-card').filter({ has: page.locator('.card-tools > [aria-haspopup="menu"]') }).all()) {
      const [title, menu, box] = await Promise.all([card.locator('h2').first(), card.locator('.card-tools > [aria-haspopup="menu"]'), card].map((l) => l.boundingBox()))
      expect(menu!.y, await card.getAttribute('data-card') || '').toBeLessThan(title!.y + title!.height)
      expect(box!.x + box!.width - (menu!.x + menu!.width)).toBeLessThanOrEqual(24)
    }
    const overflow = await page.evaluate(() => {
      const root = document.documentElement
      const scroller = document.getElementById('view-scroll')
      return {
        page: root.scrollWidth - root.clientWidth,
        // The deepest elements that pass the window's right edge, to name the culprit
        past: [...document.querySelectorAll('body *')]
          .filter(el => el.getBoundingClientRect().right > root.clientWidth + 1 && el.getBoundingClientRect().width > 0
            && ![...el.children].some(c => c.getBoundingClientRect().right > root.clientWidth + 1))
          .slice(0, 8).map(el => `${el.tagName.toLowerCase()}.${String(el.className).split(' ').join('.')} in ${el.closest('[data-card], .metric-strip, header, nav')?.className ?? 'page'}`),
        view: scroller ? scroller.scrollWidth - scroller.clientWidth : 0,
        // No widget wider than its card
        wide: [...document.querySelectorAll('.metric-strip .metric, .dash-card .mirror, .dash-card .meter, .dash-card .tl-row, .dash-card .cal, .dash-card .flow, .dash-card .atile, .dash-card .cover')]
          .filter(el => { const card = el.closest('.dash-card, .metric-strip')!.getBoundingClientRect(); const r = el.getBoundingClientRect(); return r.right > card.right + 1 })
          .map(el => el.className),
      }
    })
    expect(overflow.page, overflow.past.join('\n')).toBeLessThanOrEqual(0)
    expect(overflow.view).toBeLessThanOrEqual(0)
    expect(overflow.wide).toEqual([])
  })
}

test('a day of the expiry horizon opens the list of exactly its certificates, and reads from the keyboard', async ({ page, api }) => {
  const ca = await createCA(api)
  const cert = await issueCert(api, ca.id, { validity_days: 20 })
  const day = new Date(cert.valid_to).toISOString().slice(0, 10)
  const week = new Date(Date.parse(`${day}T00:00:00Z`) + 7 * 86400000).toISOString().slice(0, 10)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await defaultLayout(page)
  await page.goto('/')
  const card = page.getByRole('region', { name: 'Expiry horizon' })
  const cell = card.locator(`button.day[data-date="${day}"]`)
  await expect(cell).toBeVisible()

  // The keyboard: the tooltip of the day on focus, a week further with the right arrow, Escape closing it
  await cell.focus()
  await expect(page.getByTestId('chart-tip')).toBeVisible()
  await page.keyboard.press('ArrowRight')
  await expect(card.locator(`button.day[data-date="${week}"]`)).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('chart-tip')).toHaveCount(0)

  await cell.click()
  await expect(cell).toHaveAttribute('aria-pressed', 'true')
  const side = card.getByTestId('horizon-side')
  await expect(side.locator('.side-list a').first()).toBeVisible()
  const count = Number((await side.locator('.fig').textContent())?.trim())
  expect(count).toBeGreaterThanOrEqual(1)
  const listed = page.waitForResponse(r => r.request().method() === 'GET' && /\/api\/v2\/certificates\?/.test(r.url())
    && r.url().includes(`expires_from=${day}`) && !r.url().includes('per_page=5'))
  await side.getByRole('link', { name: /in Certificates$/ }).click()
  await expect(page).toHaveURL(new RegExp(`/certificates\\?.*expires_from=${day}`))
  const body = await (await listed).json()
  expect(body.meta.total).toBe(count)
  // One chip for the interval, its x removing both bounds
  const chip = page.locator('#clear-interval-expires')
  await expect(chip).toBeVisible()
  await chip.click()
  await expect(page).not.toHaveURL(/expires_(from|to)=/)
})

for (const lang of ['en', 'fr', 'de', 'ru']) {
  test(`the button of a queue row holds its words inside its border, in ${lang}`, async ({ page, api }) => {
    await createCA(api)
    await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lang)
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/')
    const button = page.locator('.queue-row[data-kind="crl_missing"] .queue-action .btn').first()
    await expect(button).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    // Its natural width: the words, the icon and the padding on both sides
    expect(await button.evaluate((b) => { const w = b.getBoundingClientRect().width; (b as HTMLElement).style.width = 'max-content'; return b.getBoundingClientRect().width - w })).toBeLessThanOrEqual(0)
  })
}

// What a figure's line breaks of a line of text: a character off the baseline of the one before, or further than a space
const linesOf = (page: Page) => page.locator('.metric-strip small').evaluateAll((els) => els.flatMap((el) => {
  const size = parseFloat(getComputedStyle(el).fontSize)
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
  const found: string[] = []
  let prev: DOMRect | null = null
  for (let n = walker.nextNode() as Text | null; n; n = walker.nextNode() as Text | null) {
    for (let i = 0; i < n.data.length; i++) {
      if (/\s/.test(n.data[i])) continue
      const r = document.createRange()
      r.setStart(n, i)
      r.setEnd(n, i + 1)
      const rect = r.getBoundingClientRect()
      const sameLine = prev && rect.left >= prev.left && Math.abs(rect.top - prev.top) < prev.height / 2
      if (sameLine && Math.abs(rect.bottom - prev!.bottom) > 0.6) found.push(`baseline: ${el.textContent}`)
      if (sameLine && rect.left - prev!.right > size * 0.45) found.push(`gap: ${el.textContent}`)
      prev = rect
    }
  }
  return [...new Set(found)]
}))

for (const width of [1440, 390]) {
  test(`what situates a figure is one line of text, in every language at ${width} px`, async ({ page, api }) => {
    // Ten openings of the overview, slower as the shared instance fills
    test.slow()
    const ca = await createCA(api)
    await issueCert(api, ca.id)
    await page.setViewportSize({ width, height: 900 })
    await defaultLayout(page)
    for (const lang of ['en', 'fr', 'de', 'es', 'it', 'pt', 'uk', 'ru', 'zh', 'ja']) {
      await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lang)
      await page.goto('/')
      await expect(page.locator('.sk-card, .sk-metric')).toHaveCount(0)
      await expect(page.locator('html')).toHaveAttribute('lang', lang)
      await expect(page.locator('.metric-strip [data-metric="certificates"] .delta.good')).toBeVisible()
      await expect(page.locator('.metric-strip [data-metric="failures"] .delta')).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      expect(await linesOf(page), lang).toEqual([])
    }
  })
}

test('the horizon says its day on one line, counted as the queue and the list count it', async ({ page, api }) => {
  const ca = await createCA(api)
  const cn = `${uid('horizon')}.example.com`
  const cert = await issueCert(api, ca.id, { cn, validity_days: 9 })
  const day = String(cert.valid_to).slice(0, 10)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await defaultLayout(page)
  // The missing CRL of the test's CA comes first: a queue cut after it stands for the hundreds of a large instance
  await page.route(/\/dashboard\/queue\?limit=100$/, (route) => route.continue({ url: route.request().url().replace('limit=100', 'limit=1') }))
  await page.goto('/')
  await expect(page.locator('.sk-card, .sk-metric')).toHaveCount(0)
  await page.locator(`#card-horizon button.day[data-date="${day}"]`).click()
  const title = page.locator('#card-horizon .side-head p').first()
  await expect(title).toContainText('in 9 days')
  const lines = await title.evaluate((p) => { const r = document.createRange(); r.selectNodeContents(p); return new Set([...r.getClientRects()].map((x) => Math.round(x.top / 6))).size })
  expect(lines).toBe(1)
  // The queue shows its most urgent rows: the type chosen brings its own, whatever comes before them
  await page.locator('#queue-chip-renew').click()
  await expect(page.locator('#queue-list .queue-row').first()).toBeVisible()
  if (await page.locator('#queue-more').isVisible()) await page.locator('#queue-more').click()
  await expect(page.locator('.queue-row').filter({ hasText: cn }).locator('.queue-due')).toContainText('in 9 d')
})

test('the date of a queue row keeps off its button, in every theme', async ({ page, api: _api }) => {
  // The widest date there is: two figures everywhere
  const due_at = `${new Date().getUTCFullYear() + 1}-12-26T12:58:00Z`
  await page.route('**/api/v2/dashboard/queue**', (route) => route.fulfill({ json: { data: {
    total: 1, counts: { manual_renewal_due: 1 }, items: [{ kind: 'manual_renewal_due', tier: 'warning', id: 1, label: 'www.example.com', due_at, href_hint: '/certificates/1' }] } } }))
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/')
  const due = page.locator('.queue-row .queue-due').first()
  await expect(due).toBeVisible()
  const families = await page.evaluate(() => [...new Set([...document.styleSheets].flatMap((sheet) => { try { return [...sheet.cssRules].map((r) => r.cssText) } catch { return [] } })
    .flatMap((css) => [...css.matchAll(/data-theme="([a-z]+)"/g)].map((m) => m[1])))])
  expect(families).toContain('phosphore')
  const short: Record<string, number> = {}
  for (const family of families) {
    await page.evaluate((f) => { document.documentElement.dataset.theme = f }, family)
    await page.evaluate(() => document.fonts.ready)
    const gaps = await page.locator('.queue-row').evaluateAll((rows) => rows.filter((r) => r.querySelector('.queue-due small, .queue-due strong') && r.querySelector('.queue-action')).map((row) => {
      const right = Math.max(...[...row.querySelectorAll('.queue-due small, .queue-due strong')].map((el) => { const r = document.createRange(); r.selectNodeContents(el); return r.getBoundingClientRect().right }))
      return Math.round(row.querySelector('.queue-action')!.getBoundingClientRect().left - right)
    }))
    if (Math.min(...gaps) < 12) short[family] = Math.min(...gaps)
  }
  expect(short).toEqual({})
})
