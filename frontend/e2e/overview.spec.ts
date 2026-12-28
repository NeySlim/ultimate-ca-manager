import { test, expect, createCA, issueCert, type Api } from './support/fixtures'
import type { Page } from '@playwright/test'
import { PALETTES, usePalette, expectPalette, boxes } from './support/themes'
import { freezeApi, type Frozen } from './support/frozen'

const CARDS = [
  'To handle', 'Automation health', 'Issuances by source', 'Expiry horizon', 'Compliance', 'Revocation coverage',
  'Hierarchy', 'Latest operations', 'Authorities and HSM', 'Revocations per day',
]

test('a queue entry opens the object it names', async ({ page, api }) => {
  // A CA that expires within a year is an item to handle
  const ca = await createCA(api, { validityDays: 100 })
  await page.goto('/')
  const queue = page.getByRole('region', { name: 'To handle' })
  await expect(queue.getByRole('heading', { name: /^To handle/ })).toBeVisible()
  await expect(queue.locator('.sk-body')).toHaveCount(0)
  // Every card loaded: a skeleton replaced by its card would move the toggle under the pointer
  await expect(page.locator('.sk-card, .sk-metric')).toHaveCount(0)
  // A CA still far from expiry is only to watch: those rows are folded apart from the interventions,
  // where the same CA may also stand for its missing CRL
  await queue.locator('#queue-watch-toggle').click()
  const entry = queue.locator(`#queue-watch [data-ca-link="${ca.id}"]`)
  await expect(entry).toBeVisible()
  await entry.click()

  // The CA opens in the Authorities page, in the panel beside its hierarchy: its own, not another one's
  await expect(page).toHaveURL(new RegExp(`/cas\\?(.*&)?authority=${ca.id}(&|$)`))
  await expect(page.getByRole('complementary', { name: ca.common_name })).toBeVisible()
})

const DEFAULT_ORDER = ['queue', 'health', 'issuance', 'horizon', 'compliance', 'revocation', 'hierarchy', 'activity', 'authorities', 'revocations']
const shownOrder = (page: Page) => page.locator('.dash-cards > .dash-card').evaluateAll(cards => cards.map(c => c.getAttribute('data-card')))

/** Runs `body` on the cards in `order`, all open (null: as an account that never arranged them), then puts the administrator's own preference back. */
async function withLayout(api: Api, order: string[] | null, body: () => Promise<void>) {
  const before = (await api.get('/account/preferences')) || {}
  const { dashboard: _saved, ...others } = before
  await api.put('/account/preferences', order ? { ...others, dashboard: { order, hidden: [], folded: [], queueShowAll: false } } : others)
  try {
    await body()
  } finally {
    const { dashboard: _moved, ...rest } = (await api.get('/account/preferences')) || {}
    await api.put('/account/preferences', 'dashboard' in before ? { ...rest, dashboard: before.dashboard } : rest)
  }
  expect(((await api.get('/account/preferences')) || {}).dashboard).toEqual(before.dashboard)
}
const withDefaultLayout = (api: Api, body: () => Promise<void>) => withLayout(api, DEFAULT_ORDER, body)

test('the overview cards load their data', async ({ page, api }) => {
  const ca = await createCA(api)
  await withDefaultLayout(api, async () => {
    await page.goto('/')
    await expect(page.getByRole('heading', { level: 1, name: 'Overview' })).toBeVisible()
    for (const name of CARDS) {
      const card = page.getByRole('region', { name })
      await expect(card.getByRole('heading', { name })).toBeVisible()
      await expect(card.locator('.sk-body')).toHaveCount(0)
    }
    // The activity card reports what the test just did
    await expect(page.getByRole('region', { name: 'Latest operations' }).getByText(ca.common_name).first()).toBeVisible()
  })
})

test('the page opens on what waits, the statistics folded; a card folds, unfolds and stays as left', async ({ page, api }) => {
  await withLayout(api, null, async () => {
    await page.goto('/')
    await expect(page.locator('.dash-cards > .dash-card')).toHaveCount(4)
    expect(await shownOrder(page)).toEqual(['queue', 'health', 'horizon', 'compliance'])
    // The queue comes before the figures
    const [queue, strip] = await Promise.all(['#card-queue', '.metric-strip'].map((s) => page.locator(s).boundingBox()))
    expect(queue!.y).toBeLessThan(strip!.y)
    await expect(page.locator('.sk-card, .sk-metric')).toHaveCount(0)
    const saved = () => page.waitForResponse(r => r.url().endsWith('/account/preferences') && r.request().method() === 'PUT' && r.ok())
    let put = saved()
    await page.getByRole('button', { name: 'Revocation coverage', exact: true }).click()
    await put
    await expect(page.locator('#card-revocation-title')).toBeFocused()
    put = saved()
    await page.getByRole('button', { name: 'Fold the Compliance card' }).click()
    await put
    await expect(page.locator('#card-unfold-compliance')).toBeFocused()
    await page.reload()
    await expect.poll(() => shownOrder(page)).toEqual(['queue', 'health', 'horizon', 'revocation'])
  })
})

/** Each card's box in the grid, and the grid's width */
const cardBoxes = (page: Page) => page.evaluate(() => {
  const grid = document.querySelector('.atl .dash-cards')!.getBoundingClientRect()
  return {
    width: grid.width,
    cards: Object.fromEntries([...document.querySelectorAll('.atl .dash-cards > .dash-card')].map(c => {
      const r = c.getBoundingClientRect()
      return [c.getAttribute('data-card'), { x: r.left - grid.left, y: r.top, w: r.width }]
    })) as Record<string, { x: number, y: number, w: number }>,
  }
})

test('the cards follow the mockup widths: the queue on its own line, then pairs of unequal width', async ({ page, api }) => {
  await page.setViewportSize({ width: 1600, height: 1000 })
  await withDefaultLayout(api, async () => {
    await page.goto('/')
    await expect(page.locator('.dash-cards > .dash-card')).toHaveCount(DEFAULT_ORDER.length)
    for (const name of CARDS) await expect(page.getByRole('region', { name }).locator('.sk-body')).toHaveCount(0)
    const { cards, width } = await cardBoxes(page)
    expect(Math.abs(cards.queue.w - width)).toBeLessThanOrEqual(1)
    // Pairs of unequal width, the horizon and the tiles on their own line; reading order is the saved order
    for (const [a, b] of [['health', 'issuance'], ['compliance', 'revocation'], ['hierarchy', 'activity']]) {
      expect(cards[a].y, `${a} beside ${b}`).toBe(cards[b].y)
      expect(cards[a].w + cards[b].w).toBeGreaterThan(width - 30)
    }
    expect(cards.health.w).toBeLessThan(cards.issuance.w)
    expect(cards.revocation.w).toBeLessThan(cards.compliance.w)
    for (const id of ['horizon', 'authorities']) expect(cards[id].w, id).toBeGreaterThan(width - 1)
    expect(await shownOrder(page)).toEqual(DEFAULT_ORDER)
  })
})

test('the authorities first, then compliance before another card than revocation, share a line at 62 and 38 %', async ({ page, api }) => {
  await page.setViewportSize({ width: 1600, height: 1000 })
  const order = ['authorities', 'compliance', 'health', 'issuance', 'horizon', 'revocation', 'hierarchy', 'activity', 'queue', 'revocations']
  await withLayout(api, order, async () => {
    await page.goto('/')
    await expect(page.locator('.dash-cards > .dash-card')).toHaveCount(order.length)
    for (const name of CARDS) await expect(page.getByRole('region', { name }).locator('.sk-body')).toHaveCount(0)
    expect(await shownOrder(page)).toEqual(order)
    const { cards, width } = await cardBoxes(page)
    expect(cards.compliance.y, 'compliance beside the authorities').toBe(cards.authorities.y)
    expect(cards.authorities.w + cards.compliance.w).toBeGreaterThan(width - 30)
    expect(cards.authorities.w / cards.compliance.w).toBeGreaterThan(1.5)
  })
})

test('the compliance gauges line their tracks up, one per rule', async ({ page, api }) => {
  const ca = await createCA(api)
  await issueCert(api, ca.id)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto('/')
  const card = page.getByRole('region', { name: 'Compliance' })
  // The region may not be drawn yet when the skeleton check passes: wait for the gauges themselves
  await expect(card.locator('.meter .track')).toHaveCount(5)
  const tracks = await card.locator('.meter .track').evaluateAll(els => els.map(t => { const r = t.getBoundingClientRect(); return [r.left, r.width] }))
  expect(tracks).toHaveLength(5)
  for (const [left, width] of tracks) {
    expect(Math.abs(left - tracks[0][0])).toBeLessThanOrEqual(1)
    expect(Math.abs(width - tracks[0][1])).toBeLessThanOrEqual(1)
  }
})

test('a card moves in the Cards dialog, keeps the focus, and the order survives a reload', async ({ page, api }) => {
  await withDefaultLayout(api, async () => {
    await page.goto('/')
    await expect(page.locator('.dash-cards > .dash-card')).toHaveCount(DEFAULT_ORDER.length)
    expect(await shownOrder(page)).toEqual(DEFAULT_ORDER)
    const saved = () => page.waitForResponse(r => r.url().endsWith('/account/preferences') && r.request().method() === 'PUT' && r.ok())

    await page.getByRole('button', { name: 'Cards: show, hide, reorder' }).click()
    const dialog = page.getByRole('dialog', { name: 'Overview cards' })
    await expect(dialog).toBeVisible()
    const put = saved()
    await dialog.getByRole('button', { name: 'Move Automation health down' }).click()
    const after = ['queue', 'issuance', 'health', 'horizon', 'compliance', 'revocation', 'hierarchy', 'activity', 'authorities', 'revocations']
    await expect.poll(() => shownOrder(page)).toEqual(after)
    await expect(dialog.getByRole('button', { name: 'Move Automation health down' })).toBeFocused()
    await put
    await page.keyboard.press('Escape')
    await expect(dialog).toBeHidden()
    await expect(page.locator('#dash-cards-button')).toBeFocused()

    await page.reload()
    await expect(page.locator('.dash-cards > .dash-card')).toHaveCount(DEFAULT_ORDER.length)
    await expect.poll(() => shownOrder(page)).toEqual(after)
    expect((await api.get('/account/preferences')).dashboard.order).toEqual(after)
  })
})

test('a preset of the Cards dialog shows its cards and reads as pressed', async ({ page, api }) => {
  await withDefaultLayout(api, async () => {
    await page.goto('/')
    await page.locator('#dash-cards-button').click()
    const manager = page.locator('#preset-manager')
    await expect(manager).toHaveAttribute('aria-pressed', 'false')
    // The preset is saved: wait for it, or the save lands after the restore below
    const put = page.waitForResponse(r => r.url().endsWith('/account/preferences') && r.request().method() === 'PUT' && r.ok())
    await manager.click()
    await put
    await expect.poll(() => shownOrder(page)).toEqual(['compliance', 'horizon', 'hierarchy', 'activity'])
    await expect(manager).toHaveAttribute('aria-pressed', 'true')
  })
})

// Aurore set apart from Atelier by its accents only (e2e/theme-geometry.spec.ts): the overview's boxes do not move
const OVERVIEW_BOXES = ['.masthead', '.metric', '.dash-card', '.panel-heading', '.meter', '.ring-wrap', '.badge', '.chip', '.counter', '.queue-row', '.health-row', '.mirror']

test('a change of theme moves nothing on the overview', async ({ page, api }) => {
  await page.setViewportSize({ width: 1600, height: 1000 })
  await withDefaultLayout(api, async () => {
    const measured: Record<string, Record<string, number[][]>> = {}
    // The scheduler writes beside this project too: every palette reads the first one's answers
    const kept: Frozen = new Map()
    for (const [family, mode] of PALETTES) {
      await page.unrouteAll({ behavior: 'ignoreErrors' })
      await freezeApi(page, kept)
      await usePalette(page, family, mode)
      await page.goto('/')
      await expectPalette(page, family, mode)
      await expect(page.locator('.dash-cards > .dash-card')).toHaveCount(DEFAULT_ORDER.length)
      for (const name of CARDS) await expect(page.getByRole('region', { name }).locator('.sk-body')).toHaveCount(0)
      measured[`${family}-${mode}`] = await boxes(page, OVERVIEW_BOXES)
    }
    const reference = measured['atelier-dark']
    for (const s of ['.metric', '.dash-card', '.meter', '.mirror', '.counter']) expect(reference[s].length, s).toBeGreaterThan(0)
    for (const [key, got] of Object.entries(measured)) expect(got, key).toEqual(reference)
  })
})

test('an exposed key leaves the renewal of a queue row for its revocation, in place', async ({ page, api }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  await page.route('**/api/v2/dashboard/queue**', (route) => route.fulfill({ json: { data: { total: 1, counts: { manual_renewal_due: 1 }, items: [
    { kind: 'manual_renewal_due', tier: 'warning', id: cert.id, label: cert.common_name, due_at: cert.valid_to, href_hint: `/certificates?item=${cert.id}` }] } } }))
  await page.goto('/')
  await page.getByRole('button', { name: `Renew ${cert.common_name}`, exact: true }).click()
  await page.getByRole('button', { name: 'Revoke it instead' }).click()
  await expect(page.getByTestId('revoke-dialog').getByTestId('revoke-reason')).toHaveValue('keyCompromise')
  if (process.env.UCM_E2E_SHOTS) await page.screenshot({ path: `${process.env.UCM_E2E_SHOTS}/overview-revoke-instead-1440.png`, scale: 'css' })
  await page.getByTestId('revoke-dialog').locator('[data-confirm-revoke]').click()
  await expect(page.getByTestId('revoke-dialog')).toBeHidden()
  await expect.poll(async () => (await api.get(`/certificates/${cert.id}`)).revoke_reason).toBe('keyCompromise')
  await expect(page).toHaveURL((url) => url.pathname === '/')
})
