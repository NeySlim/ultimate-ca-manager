import { test, expect, createUser } from './support/fixtures'

// Geometry of the Atelier shell: the bar and the notification panel (the side menu: side-nav.spec.ts), measured in the browser
const EPS = 1
type Box = { x: number; y: number; width: number; height: number }
const box = async (locator): Promise<Box> => {
  // The first paint of the bar comes before the rights: a measure waits for its element
  await expect(locator).toBeVisible()
  const b = await locator.boundingBox()
  expect(b).not.toBeNull()
  return b as Box
}

test('the top bar is 52 px high over the page, the service in the foot of the menu', async ({ page, api: _api }) => {
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto('/certificates')
  const top = await box(page.locator('.masthead'))
  expect(top.y).toBeLessThanOrEqual(EPS)
  expect(Math.abs(top.height - 52)).toBeLessThanOrEqual(EPS)
  const service = page.locator('#side-menu .side-service')
  // One line: the dot and the version, the state of a good service said without being written
  await expect(service.getByRole('status')).toHaveText('Service running')
  await expect(service).toHaveAttribute('title', /^Service running · UCM /)
  const s = await box(service)
  expect(s.y + s.height).toBeLessThanOrEqual(1000)
  expect(s.height).toBeLessThanOrEqual(24 + EPS)
  // The live connection says something only when it is lost
  await expect(page.locator('#ws-button')).toHaveCount(0)
})

for (const width of [1600, 390]) {
  test(`the notification panel holds its place at ${width}px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/certificates')
    await page.getByRole('button', { name: /^Notifications/ }).click()
    const panel = page.getByRole('complementary', { name: 'Notifications' })
    await expect(panel).toBeVisible()
    const p = await box(panel)
    const top = await box(page.locator('.masthead'))
    expect(Math.abs(p.x + p.width - width)).toBeLessThanOrEqual(EPS)
    expect(Math.abs(p.width - Math.min(420, width))).toBeLessThanOrEqual(EPS)
    if (width > 700) {
      expect(Math.abs(p.y - (top.y + top.height))).toBeLessThanOrEqual(EPS)
      expect(Math.abs(p.y + p.height - 900)).toBeLessThanOrEqual(EPS)
    } else {
      // On a phone the panel covers the screen, bars included
      expect(p.y).toBeLessThanOrEqual(EPS)
      expect(Math.abs(p.height - 900)).toBeLessThanOrEqual(EPS)
    }
    await page.keyboard.press('Escape')
    await expect(panel).toBeHidden()
  })
}

for (const width of [1250, 1100, 1000, 900, 801]) {
  test(`the bar keeps its five parts apart at ${width}px`, async ({ page, api: _api }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/certificates')
    const parts = []
    for (const sel of ['#shell-search', '#notif-button', '.help-button', '#user-button']) parts.push(await box(page.locator(sel)))
    for (let i = 1; i < parts.length; i++) expect(parts[i].x).toBeGreaterThanOrEqual(parts[i - 1].x + parts[i - 1].width - EPS)
    expect(parts[3].x + parts[3].width).toBeLessThanOrEqual(width)
  })
}

test('the search field and its key keep their sizes', async ({ page, api: _api }) => {
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto('/certificates')
  const search = await box(page.locator('.search-command'))
  expect(search.width).toBeLessThanOrEqual(420 + EPS)
  expect(Math.abs(search.height - 35)).toBeLessThanOrEqual(EPS)
  expect(Math.abs((await box(page.locator('.search-command kbd'))).height - 21)).toBeLessThanOrEqual(EPS)
})

test('a phone keeps the menu button before the brand, the targets and scrolls the whole document', async ({ page, api: _api }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/certificates')
  const menu = await box(page.locator('#menu-button'))
  const brand = await box(page.locator('.masthead .brand'))
  const tools = await box(page.locator('.global-tools'))
  expect(menu.x + menu.width).toBeLessThanOrEqual(brand.x + EPS)
  expect(brand.x + brand.width).toBeLessThanOrEqual(tools.x)
  for (const target of await page.locator('#menu-button, #shell-search, .global-tools > *:visible, .global-tools .pop-wrap > button').all()) {
    if (!(await target.isVisible())) continue
    // Above the 24 px of WCAG 2.5.8
    expect((await box(target)).height).toBeGreaterThanOrEqual(32 - EPS)
  }
  // The document scrolls under the bar, which sticks
  await expect(page.locator('.mobile-record').first()).toBeVisible()
  await page.evaluate(() => { document.querySelector<HTMLElement>('.shell-main')!.style.minHeight = '2000px'; window.scrollTo({ top: 400, behavior: 'instant' }) })
  expect(await page.evaluate(() => window.scrollY)).toBe(400)
  expect(Math.abs((await box(page.locator('.masthead'))).y)).toBeLessThanOrEqual(EPS)
})

test('offline, the banner says so and the write buttons wait for the network', async ({ page, context, api }) => {
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto('/certificates')
  const issue = page.locator('.atl .page-head .btn.primary')
  await expect(issue).toBeEnabled()
  await context.setOffline(true)
  try {
    await expect(page.locator('#offline-banner')).toBeVisible()
    await expect(issue).toBeDisabled()
    await expect(issue).toHaveAttribute('aria-describedby', 'offline-note')
  } finally {
    await context.setOffline(false)
  }
  await expect(page.locator('#offline-banner')).toHaveCount(0)
  await expect(issue).toBeEnabled()
  // The message of the return is a pill: 44 px high, 40 px above the window's edge, inverted colours.
  // Its own text: another test's live event can show another message on the line
  const toast = page.locator('#toast.visible').filter({ hasText: 'Connection restored: actions are available again.' })
  const t = await box(toast)
  expect(Math.abs(t.height - 44)).toBeLessThanOrEqual(EPS)
  expect(Math.abs(1000 - (t.y + t.height) - 40)).toBeLessThanOrEqual(EPS)
  const colours = await toast.evaluate(el => {
    const c = getComputedStyle(el), body = getComputedStyle(document.body)
    return { bg: c.backgroundColor, fg: c.color, text: body.color, radius: c.borderTopLeftRadius }
  })
  expect(colours.bg).toBe(colours.text)
  expect(colours.radius).toBe('5px')
  await expect(toast.locator('button')).toHaveCount(0)
})

// The product's deviation from the mockup: from 320 to 800 px nothing covers the brand
for (const width of [320, 360, 390, 480, 600, 700, 800]) {
  test(`nothing covers the brand at ${width}px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 800 })
    await page.goto('/certificates')
    const brand = await box(page.locator('.masthead .brand'))
    expect(brand.x).toBeGreaterThanOrEqual(0)
    const others = page.locator('.masthead > :not(.brand):visible, .masthead .global-tools > :visible')
    for (const other of await others.all()) {
      const b = await other.boundingBox()
      if (!b || b.width === 0) continue
      const overlap = Math.min(brand.x + brand.width, b.x + b.width) - Math.max(brand.x, b.x)
      const vertical = Math.min(brand.y + brand.height, b.y + b.height) - Math.max(brand.y, b.y)
      expect(overlap > EPS && vertical > EPS, await other.evaluate(el => el.className || el.tagName)).toBe(false)
    }
    // Nothing runs out of the window either
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
  })
}

test('a dialog opens over the mockup veil, on its first field', async ({ page, api }) => {
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.goto('/users')
  await page.getByRole('button', { name: 'Create User' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  // The mockup's veil is the native dialog's backdrop: #070e19a8
  const veil = await dialog.evaluate(el => getComputedStyle(el, '::backdrop').backgroundColor)
  expect(veil.replace(/\s/g, '')).toMatch(/^(rgba\(7,14,25,0\.66\)|color\(srgb0\.027\d*0\.054\d*0\.098\d*\/0\.66\))$/)
  await expect(dialog.locator('.modal-body input:not([type="checkbox"]), .modal-body select').first()).toBeFocused()
})
