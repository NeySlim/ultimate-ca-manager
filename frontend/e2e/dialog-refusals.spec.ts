import type { Locator, Page } from '@playwright/test'
import { test, expect, createCA, uid } from './support/fixtures'

// A refusal of the server is read without scrolling, whatever the dialog and however low the window: the ones
// drawn in the body of a dialog (above its sticky actions) as the ones drawn in its action bar.

const SIZES = [[1440, 900], [1280, 600], [390, 844], [390, 700]] as const
const WORDS = `E2E refusal: ${'the names of this request need separate approvals, '.repeat(3)}send one request per policy.`
const plain = (detail = WORDS) => ({ status: 409, contentType: 'application/problem+json', body: JSON.stringify({ status: 409, detail, message: detail }) })
const cabf = {
  status: 400, contentType: 'application/problem+json',
  body: JSON.stringify({ status: 400, type: 'urn:ucm:problem:cabf-refused', detail: 'E2E refusal', message: 'E2E refusal', details: { br_version: '2.3.2', violations: [
    { section: '6.3.2', code: 'cabf.e2e_validity', message: 'E2E refusal: the validity is above what the requirements allow' },
    { section: '7.1.2', code: 'cabf.e2e_name', message: 'E2E refusal: a public name is required' }] } }),
}

/** How much of `refusal` the window shows: its lines hit by the pointer where they are drawn, out of all of them. */
const read = (refusal: Locator) => refusal.evaluate((el) => {
  const range = document.createRange()
  range.selectNodeContents(el)
  const lines = [...range.getClientRects()].filter((r) => r.width > 1 && r.height > 1)
  const seen = lines.filter((r) => el.contains(document.elementFromPoint(r.x + Math.min(6, r.width / 2), r.y + r.height / 2)))
  return `${seen.length}/${lines.length}`
})
const whole = async (refusal: Locator, what: string) => {
  await expect(refusal).toBeVisible()
  await expect.poll(async () => { const [seen, all] = (await read(refusal)).split('/').map(Number); return all > 0 && seen === all }, { message: what }).toBe(true)
}

/** Refuses the write, sends from the top then from the end of the dialog, at every size. */
async function refusedAtEverySize(page: Page, dialog: Locator, refusal: Locator) {
  for (const [width, height] of SIZES) {
    await page.setViewportSize({ width, height })
    for (const from of ['the top', 'the end']) {
      await dialog.evaluate((d, top) => { d.scrollTop = top ? 0 : d.scrollHeight }, from === 'the top')
      const send = dialog.locator('.modal-actions .btn').last()
      await expect(send).toBeEnabled()
      const answered = page.waitForResponse((r) => r.request().method() !== 'GET' && [400, 409].includes(r.status()))
      await send.click()
      await answered
      await expect(send).toBeEnabled()
      await whole(refusal, `the refusal at ${width}x${height}, sent from ${from}`)
      // Its buttons stay in the window
      await expect(send).toBeInViewport({ ratio: 1 })
    }
  }
}

test('the name of an authority refused', async ({ page, api }) => {
  const ca = await createCA(api)
  await page.route(`**/api/v2/cas/${ca.id}`, (route) => (route.request().method() === 'GET' ? route.fallback() : route.fulfill(plain())))
  await page.goto(`/cas?authority=${ca.id}`)
  await page.locator('aside.ca-side').getByRole('button', { name: 'Edit', exact: true }).click()
  const dialog = page.locator('dialog[open]')
  await refusedAtEverySize(page, dialog, dialog.getByRole('alert'))
})

test('an authority refused by the CA/Browser Forum mode, at the end of the longest form', async ({ page, api: _api }) => {
  await page.route('**/api/v2/cas', (route) => (route.request().method() === 'POST' ? route.fulfill(cabf) : route.fallback()))
  await page.goto('/cas')
  await page.locator('[data-action=create-ca]').first().click()
  const dialog = page.getByTestId('create-ca-dialog')
  await dialog.locator('#ca-cn').fill(uid('refused'))
  await refusedAtEverySize(page, dialog, dialog.getByTestId('cabf-refusal'))
})

test('a refusal brought into view, then the field typed in: the scroll is the user\'s again', async ({ page, api }) => {
  const ca = await createCA(api)
  await page.route(`**/api/v2/cas/${ca.id}`, (route) => (route.request().method() === 'GET' ? route.fallback() : route.fulfill(plain())))
  await page.goto(`/cas?authority=${ca.id}`)
  await page.locator('aside.ca-side').getByRole('button', { name: 'Edit', exact: true }).click()
  const dialog = page.locator('dialog[open]')
  await page.setViewportSize({ width: 1280, height: 420 })
  await dialog.locator('.modal-actions .btn').last().click()
  await whole(dialog.getByRole('alert'), 'the refusal')
  await dialog.locator('[data-autofocus]').click()
  await dialog.evaluate((d) => { d.scrollTop = 0 })
  await page.keyboard.type('renamed')
  await page.setViewportSize({ width: 1270, height: 420 })
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null)))))
  expect(await dialog.evaluate((d) => d.scrollTop)).toBe(0)
})

test('a group refused, its long message in the action bar', async ({ page, api: _api }) => {
  await page.route('**/api/v2/groups', (route) => (route.request().method() === 'POST' ? route.fulfill(plain()) : route.fallback()))
  await page.goto('/users?tab=groups')
  await page.getByRole('main').getByRole('button', { name: 'Create Group' }).first().click()
  const dialog = page.locator('dialog[open]')
  await dialog.getByRole('textbox').first().fill(uid('refused'))
  await refusedAtEverySize(page, dialog, dialog.locator('.dialog-notice'))
})

test('a subtree that cannot be deleted: every reason is read', async ({ page, api }) => {
  const ca = await createCA(api)
  const summary = { name: 'Subtree', sub_cas: 2, certificates: 40, kept_revocations: 3, mtls_enrolments: 2, mtls_accounts: ['claire'], cabf_to_revoke: 4, blockers: [] }
  await page.route('**/delete-tree', (route) => (route.request().method() === 'GET'
    ? route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ data: summary }) }) : route.fulfill(plain())))
  await page.goto(`/cas?authority=${ca.id}`)
  await page.locator('aside.ca-side').getByRole('button', { name: 'Other actions' }).click()
  await page.getByRole('menuitem', { name: /Delete/ }).last().click()
  const dialog = page.getByTestId('ca-delete-tree-dialog')
  await dialog.locator('#ca-delete-tree-option').check()
  await dialog.locator('#ca-delete-tree-name').fill('Subtree')
  await refusedAtEverySize(page, dialog, dialog.getByRole('alert').first())
})

test('a message longer than the window keeps the buttons in it, and is read to its end', async ({ page, api: _api }) => {
  await page.setViewportSize({ width: 390, height: 700 })
  await page.route('**/api/v2/groups', (route) => (route.request().method() === 'POST' ? route.fulfill(plain(`${WORDS} `.repeat(12))) : route.fallback()))
  await page.goto('/users?tab=groups')
  await page.getByRole('main').getByRole('button', { name: 'Create Group' }).first().click()
  const dialog = page.locator('dialog[open]')
  await dialog.getByRole('textbox').first().fill(uid('refused'))
  await expect(dialog.locator('thead')).toBeAttached()
  await dialog.locator('.modal-actions .btn').last().click()
  const words = dialog.locator('.dialog-notice > span')
  // The permissions table has a sticky head: it stays under the foot, wherever the dialog is scrolled
  const over = await words.evaluate((el) => {
    const d = el.closest('dialog')!
    const hits = new Set<string>()
    for (let y = 0; y <= d.scrollHeight - d.clientHeight; y += 20) {
      d.scrollTop = y
      const box = el.getBoundingClientRect()
      for (let at = box.y + 4; at < box.bottom - 4; at += 8) {
        const hit = document.elementFromPoint(box.x + 20, at)
        if (!el.contains(hit)) hits.add(`${hit?.tagName} at ${y}`)
      }
    }
    return [...hits]
  })
  expect(over).toEqual([])
  await expect(words).toBeInViewport({ ratio: 1 })
  for (const button of await dialog.locator('.modal-actions .btn').all()) await expect(button).toBeInViewport({ ratio: 1 })
  expect(await words.evaluate((el) => { el.scrollTop = el.scrollHeight; return el.scrollTop > 0 && el.scrollTop + el.clientHeight >= el.scrollHeight - 1 })).toBe(true)
})

/** Two frames: what follows a change of layout has run. */
const settled = (page: Page) => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null)))))

test('a refusal in the action bar, sent with Enter: the dialog does not scroll, nor when the window changes', async ({ page, api: _api }) => {
  await page.route('**/api/v2/cas', (route) => (route.request().method() === 'POST' ? route.fulfill(plain('E2E refusal: this name is taken')) : route.fallback()))
  await page.goto('/cas')
  await page.locator('[data-action=create-ca]').first().click()
  const dialog = page.getByTestId('create-ca-dialog')
  await dialog.locator('#ca-cn').fill(uid('refused'))
  for (const [width, height] of [[1280, 600], [390, 700]]) {
    await page.setViewportSize({ width, height })
    await dialog.locator('#ca-cn').focus()
    await dialog.evaluate((d) => { d.scrollTop = 0 })
    const answered = page.waitForResponse((r) => r.request().method() === 'POST' && r.status() === 409)
    await page.keyboard.press('Enter')
    await answered
    await whole(dialog.locator('.dialog-notice'), `the refusal at ${width}x${height}`)
    await settled(page)
    expect(await dialog.evaluate((d) => d.scrollTop), `after the refusal at ${width}x${height}`).toBe(0)
    for (const by of [10, 20]) { await page.setViewportSize({ width: width - by, height: height - by }); await settled(page) }
    expect(await dialog.evaluate((d) => d.scrollTop), `after the window changed from ${width}x${height}`).toBe(0)
  }
})

test('policies answered while the name is typed do not move the dialog', async ({ page, api: _api }) => {
  let answer = () => {}
  const held = new Promise<void>((r) => { answer = r })
  await page.route('**/api/v2/policies/effective**', async (route) => {
    await held
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ data: { allowed_key_types: [], allowed_digests: [] } }) })
  })
  await page.setViewportSize({ width: 1280, height: 600 })
  await page.goto('/cas')
  await page.locator('[data-action=create-ca]').first().click()
  const dialog = page.getByTestId('create-ca-dialog')
  await dialog.locator('#ca-type').selectOption('root')
  await dialog.locator('#ca-cn').click()
  await page.keyboard.type('Atlan')
  await dialog.evaluate((d) => { d.scrollTop = 0 })
  await page.keyboard.type('tique')
  answer()
  await expect(dialog.getByRole('alert').first()).toBeAttached()
  await settled(page)
  expect(await dialog.evaluate((d) => d.scrollTop)).toBe(0)
})

test.describe('with reduced motion', () => {
  test.use({ contextOptions: { reducedMotion: 'reduce' } })

  test('the refusal is in view at once, without a scroll that moves', async ({ page, api }) => {
    const ca = await createCA(api)
    await page.route(`**/api/v2/cas/${ca.id}`, (route) => (route.request().method() === 'GET' ? route.fallback() : route.fulfill(plain())))
    await page.goto(`/cas?authority=${ca.id}`)
    expect(await page.evaluate(() => matchMedia('(prefers-reduced-motion: reduce)').matches)).toBe(true)
    await page.locator('aside.ca-side').getByRole('button', { name: 'Edit', exact: true }).click()
    const dialog = page.locator('dialog[open]')
    await page.setViewportSize({ width: 1280, height: 420 })
    await dialog.evaluate((d) => {
      const at: number[] = []
      ;(window as any).__scrolls = at
      d.addEventListener('scroll', () => at.push(d.scrollTop))
    })
    await dialog.locator('.modal-actions .btn').last().click()
    await whole(dialog.getByRole('alert'), 'the refusal')
    await settled(page)
    // A jump or two, where a smooth scroll takes a position per frame
    const positions = await page.evaluate(() => (window as any).__scrolls as number[])
    expect(positions.length).toBeGreaterThan(0)
    expect(positions.length).toBeLessThan(5)
  })
})

test('a question asked above the dialog, then its request refused: the refusal is read under it', async ({ page, api }) => {
  const ca = await createCA(api)
  const taken = { status: 409, detail: 'E2E: this subject is taken', message: 'E2E: this subject is taken', details: { override_field: 'override_unique_subject', subject: 'CN=e2e', serial_number: '0A' } }
  await page.route('**/api/v2/certificates', (route) => (route.request().method() !== 'POST' ? route.fallback()
    : route.fulfill(route.request().postDataJSON().override_unique_subject ? plain() : { ...plain(), body: JSON.stringify(taken) })))
  await page.setViewportSize({ width: 1280, height: 600 })
  await page.goto('/certificates')
  await page.getByRole('button', { name: 'Issue', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Issue a certificate' })
  await dialog.getByLabel('Authority').selectOption(String(ca.id))
  await dialog.getByLabel('Common name').fill('e2e.example.com')
  await dialog.getByRole('button', { name: 'Review the request' }).click()
  const review = page.getByRole('dialog', { name: 'Review the request' })
  await review.locator('h3').evaluate((title) => title.scrollIntoView())
  await review.getByRole('button', { name: 'Issue the certificate' }).click()
  await page.getByRole('dialog', { name: 'Subject already in use' }).getByRole('button', { name: 'Issue to the same entity' }).click()
  await whole(review.getByTestId('issue-error'), 'the refusal of the dialog under the question')
})
