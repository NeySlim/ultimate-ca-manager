import { test, expect, createCA, issueCert, createUser } from './support/fixtures'
import { panelOption } from './support/shell'

// Real geometry of the Certificates zone (the Atelier mockup's tableView() and inspector()) at
// 1600 px and on a phone: jsdom measures nothing
const EPS = 1
const W = 1600
const H = 1000
const GUTTER = 24
// The side menu
const MENU = 220
type Box = { x: number; y: number; width: number; height: number }
const box = async (locator): Promise<Box> => {
  const b = await locator.boundingBox()
  expect(b).not.toBeNull()
  return b as Box
}

// Other tests issue certificates at the same time: the list is searched down to this one
async function openListOn(page, name: string) {
  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(name)
  // The first page may already show it: a click waits for the search, which moves the rows
  await expect(page.getByRole('main').getByText('1 result', { exact: true })).toBeVisible()
  await expect(page.getByRole('main').getByRole('button', { name, exact: true }).first()).toBeVisible()
}

test.use({ viewport: { width: W, height: H } })

// The inspector's place and size are preferences of the account: tests that change them take their own, here under the list
async function ownSession(api, signIn) {
  const user = await createUser(api, 'viewer')
  const { page, api: own } = await signIn(user.username, user.password)
  await own.put('/account/preferences', { inspector: { position: 'bottom', height: 278, width: 460 } })
  return page
}

test('the list shows its seven columns on one line, and the inspector put at the bottom opens under it', async ({ api, signIn }) => {
  // Described: a column with nothing to show is not drawn
  const cert = await issueCert(api, (await createCA(api)).id, { description: 'Front door' })
  const page = await ownSession(api, signIn)
  await openListOn(page, cert.common_name)
  const main = page.getByRole('main')

  // Seven data columns, none pushing the table sideways
  const headers = main.locator('table.cert-table thead th').filter({ hasNotText: /^$/ }).filter({ hasNotText: 'Actions' })
  await expect(headers).toHaveCount(7)
  const scroller = main.locator('#cert-scroll')
  expect(await scroller.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)

  // The mockup's 36 px rows
  const heights = await main.locator('table.cert-table tbody tr').evaluateAll(rows => rows.map(r => Math.round(r.getBoundingClientRect().height)))
  expect(heights.length).toBeGreaterThan(0)
  expect(new Set(heights)).toEqual(new Set([36]))

  // Opened: the inspector follows the list inside the page margins, down to the window's edge
  await main.getByRole('button', { name: cert.common_name, exact: true }).click()
  const dock = page.locator('#inspector')
  await expect(dock).toBeVisible()
  await expect(dock.getByRole('heading', { name: cert.common_name })).toBeVisible()
  const d = await box(dock)
  const list = await box(main.locator('.table-container'))
  expect(Math.abs(d.x - MENU - GUTTER)).toBeLessThanOrEqual(EPS)
  expect(Math.abs(W - (d.x + d.width) - GUTTER)).toBeLessThanOrEqual(EPS)
  expect(Math.abs(d.y + d.height - H)).toBeLessThanOrEqual(EPS)
  expect(list.y + list.height).toBeLessThanOrEqual(d.y + EPS)
  expect(await dock.evaluate(el => getComputedStyle(el).position)).not.toBe('fixed')
  // The row of the open certificate is marked
  await expect(main.getByRole('row', { name: new RegExp(cert.common_name.replace(/\./g, '\\.')) })).toHaveClass(/opened/)

  // Folded to its tab strip (35 px), it gives the room back to the list
  await panelOption(dock, 'dock-collapse')
  expect(Math.round((await box(dock)).height)).toBe(35)
  await dock.getByRole('button', { name: 'Unfold the panel' }).click()
})

test('the inspector enlarges over the page and back to its band, and Escape closes it from the list', async ({ api, signIn }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  const page = await ownSession(api, signIn)
  await openListOn(page, cert.common_name)
  const main = page.getByRole('main')
  await main.getByRole('button', { name: cert.common_name, exact: true }).click()
  const dock = page.locator('#inspector')
  await expect(dock).toBeVisible()
  expect(Math.round((await box(dock)).height)).toBe(278)
  await dock.getByRole('button', { name: 'Enlarge the panel' }).click()
  expect((await box(dock)).height).toBeGreaterThan(H - 120)
  await dock.getByRole('button', { name: 'Reduce the panel' }).click()
  expect(Math.round((await box(dock)).height)).toBe(278)
  await main.getByRole('searchbox').focus()
  await page.keyboard.press('Escape')
  await expect(dock).toBeHidden()
})

test('the actions of a certificate open in a menu at their button, driven by the keyboard, dangers last', async ({ page, api }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  await openListOn(page, cert.common_name)
  await page.getByRole('main').getByRole('button', { name: cert.common_name, exact: true }).click()
  const dock = page.locator('#inspector')
  const button = dock.getByRole('button', { name: `Other actions for ${cert.common_name}` })
  const menu = page.getByTestId('action-menu')
  await button.focus()
  await page.keyboard.press('Enter')
  await expect(menu.getByRole('menuitem').first()).toBeFocused()
  // Under the button (above it short of room), its right edge on the button's, whole on the screen
  const b = await box(button)
  const m = await box(menu)
  expect(Math.min(Math.abs(m.y - (b.y + b.height + 4)), Math.abs(m.y + m.height + 4 - b.y))).toBeLessThanOrEqual(1)
  expect(Math.abs(m.x + m.width - b.x - b.width)).toBeLessThanOrEqual(1)
  expect(m.y + m.height).toBeLessThanOrEqual(page.viewportSize()!.height)
  await page.keyboard.press('End')
  await expect(menu.getByRole('menuitem', { name: 'Delete' })).toBeFocused()
  expect(await menu.getByRole('menuitem').evaluateAll((all) => all.map((x) => x.classList.contains('danger')).join())).toMatch(/^(false,)+true,true$/)
  await page.keyboard.press('Escape')
  await expect(menu).toBeHidden()
  await expect(button).toBeFocused()
  // A click elsewhere closes the menu and presses nothing under it
  await button.click()
  await page.mouse.click(5, 300)
  await expect(menu).toBeHidden()
  await expect(dock).toBeVisible()
})

test('on a phone the actions of a certificate are a sheet at the foot of the screen, headed by its name', async ({ page, api }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const cert = await issueCert(api, (await createCA(api)).id)
  await page.goto(`/certificates?item=${cert.id}`)
  await page.locator('#inspector [data-cert-menu]').click()
  const menu = page.getByTestId('action-menu')
  await expect(menu).toContainText(cert.common_name)
  const m = await box(menu)
  expect([Math.round(m.x), Math.round(m.width), Math.round(m.y + m.height)]).toEqual([0, 390, 844])
  expect(await menu.getByRole('menuitem').evaluateAll((all) => Math.min(...all.map((x) => x.getBoundingClientRect().height)))).toBeGreaterThanOrEqual(44)
})

// The page scrolls under a finger or a wheel until the pagination of the list is on screen
async function footerReachedByScrolling(page, api, height: number) {
  const ca = await createCA(api)
  for (let i = 0; i < 8; i++) await issueCert(api, ca.id)
  await page.goto('/certificates')
  const main = page.getByRole('main')
  const next = main.locator('.table-footer').getByRole('button', { name: 'Next page' })
  await expect(next).toBeAttached()
  await expect(main.locator('.sk-row, .sk-record')).toHaveCount(0)
  await page.mouse.move(195, height / 2)
  // The list is read again as other tests issue certificates: the wheel goes on until the pagination shows
  await expect.poll(async () => {
    await page.mouse.wheel(0, 1000)
    const b = await box(next)
    return b.y >= 0 && b.y + b.height <= height
  }).toBe(true)
}

for (const [w, h] of [[390, 844], [800, 1000]]) {
  test.describe(`the list at ${w} x ${h}`, () => {
    test.use({ viewport: { width: w, height: h } })
    test('scrolls down to its pagination, nothing sideways', async ({ page, api }) => {
      await footerReachedByScrolling(page, api, h)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    })
  })
}

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('each certificate is a record with its chevron on screen, and the inspector takes the screen', async ({ page, api }) => {
    const cert = await issueCert(api, (await createCA(api)).id)
    await openListOn(page, cert.common_name)
    const main = page.getByRole('main')
    await expect(main.getByRole('table')).toHaveCount(0)
    const record = main.locator('article.mobile-record').filter({ has: page.getByRole('button', { name: cert.common_name, exact: true }) })
    await expect(record).toBeVisible()
    const r = await box(record)
    expect(r.x).toBeGreaterThanOrEqual(16 - EPS)
    expect(r.x + r.width).toBeLessThanOrEqual(390 - 16 + EPS)
    const chevron = await box(record.locator('.row-top > .icon-btn'))
    expect(chevron.x + chevron.width).toBeLessThanOrEqual(390)
    expect(Math.round(chevron.width)).toBeGreaterThanOrEqual(44)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    await record.locator('.row-meta').click()
    const dock = page.locator('#inspector')
    await expect(dock).toBeVisible()
    const d = await box(dock)
    expect(Math.round(d.x)).toBe(0)
    expect(Math.round(d.width)).toBe(390)
    expect(Math.round(d.height)).toBe(844)
    await expect(dock.getByRole('button', { name: 'Close the panel' })).toBeFocused()
  })
})

test.describe('at 1000 px', () => {
  test.use({ viewport: { width: 1000, height: 1000 } })

  test('the overview takes two columns, the chain under the validity and the identity beside both', async ({ page, api }) => {
    const cert = await issueCert(api, (await createCA(api)).id)
    await openListOn(page, cert.common_name)
    await page.getByRole('main').getByRole('button', { name: cert.common_name, exact: true }).click()
    const overview = page.getByTestId('certificate-overview')
    await expect(overview).toBeVisible()
    expect(await overview.evaluate(el => getComputedStyle(el).gridTemplateColumns.split(' ').length)).toBe(2)
    const [validity, identity, chain] = await Promise.all([1, 2, 3].map(n => box(overview.locator(`:scope > section:nth-child(${n})`))))
    await expect(overview.locator('.overview-chain')).toBeVisible()
    expect(Math.abs(chain.x - validity.x)).toBeLessThanOrEqual(EPS)
    expect(chain.y).toBeGreaterThanOrEqual(validity.y + validity.height)
    expect(identity.x).toBeGreaterThanOrEqual(chain.x + chain.width)
    expect(Math.abs(identity.y - validity.y)).toBeLessThanOrEqual(EPS)
  })
})
