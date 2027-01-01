import { test, expect, createCA, issueCert, uid } from './support/fixtures'
import { hearOnly } from './support/live'
import type { Locator, Page } from '@playwright/test'

// The element the browser hits at the centre of `target`: inside it, the target is on top and not inert
async function hitInside(page: Page, target: Locator) {
  const box = await target.boundingBox()
  expect(box).toBeTruthy()
  return page.evaluate(([x, y, id]) => {
    const hit = document.elementFromPoint(x, y)
    return !!hit && !!hit.closest(`#${id}`)
  }, [box!.x + box!.width / 2, box!.y + box!.height / 2, await target.getAttribute('id')] as const)
}

test('the error of a form dialog shows in the dialog, above its buttons (#456)', async ({ page, api }) => {
  void api // signs the page in
  await hearOnly(page)
  await page.route('**/api/v2/templates', (route) => route.request().method() === 'POST'
    ? route.fulfill({ status: 409, contentType: 'application/problem+json',
      body: JSON.stringify({ status: 409, detail: 'E2E: a template of this name exists', message: 'E2E: a template of this name exists' }) })
    : route.fallback())
  await page.goto('/templates')
  await page.getByRole('main').getByRole('button', { name: 'Create Template', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Create Template' })
  await dialog.getByLabel('Template Name').fill(uid('tpl'))
  await dialog.getByRole('button', { name: 'Create', exact: true }).click()

  const alert = dialog.getByRole('alert')
  await expect(alert).toHaveText(/E2E: a template of this name exists/)
  await expect(dialog.locator('.modal-actions').last().getByRole('alert')).toBeVisible()
  await expect(page.locator('#toast')).not.toHaveClass(/visible/)
  // Readable where it is: nothing covers it
  await alert.evaluate((el) => { el.id = 'e2e-dialog-alert' })
  expect(await hitInside(page, alert)).toBe(true)
  // Its close button at the right edge of the message, however short the text
  const [bar, cross] = await Promise.all([alert.boundingBox(), alert.getByRole('button', { name: 'Close the message' }).boundingBox()])
  expect(bar!.x + bar!.width - (cross!.x + cross!.width)).toBeLessThanOrEqual(12)
  await alert.getByRole('button', { name: 'Close the message' }).click()
  await expect(alert).toHaveCount(0)
  await expect(dialog).toBeVisible()
})

test('a toast raised before a dialog opens stays above it and its button answers (#456)', async ({ page, api }) => {
  const ca = await createCA(api)
  await hearOnly(page)
  let publishes = 0
  await page.route(`**/api/v2/crl/${ca.id}/regenerate`, (route) => {
    publishes += 1
    return route.fulfill({ status: 500, contentType: 'application/problem+json',
      body: JSON.stringify({ status: 500, detail: 'E2E: publication failed', message: 'E2E: publication failed' }) })
  })
  // The queue shows six rows of the hundred it sends: this CA's row comes first, whatever the other tests left
  const row = { kind: 'crl_missing', tier: 'critical', id: ca.id, label: ca.common_name, due_at: new Date().toISOString(), href_hint: `/crl-ocsp?ca=${ca.id}` }
  await page.route((url) => url.pathname === '/api/v2/dashboard/queue' && !url.searchParams.has('kind'), async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    body.data.items = [row, ...body.data.items.filter((i) => i.label !== ca.common_name)]
    return route.fulfill({ response, json: body })
  })
  await page.goto('/')
  const queue = page.getByRole('region', { name: 'To handle' })
  const publish = queue.getByRole('button', { name: `Publish now ${ca.common_name}`, exact: true }).first()
  await expect(publish).toBeVisible()
  // A card loading above moves the others between press and release: every card has loaded first
  await expect(page.locator('.sk-card, .sk-metric')).toHaveCount(0)
  await publish.click()
  const toast = page.locator('#toast')
  await expect(toast).toHaveText(/E2E: publication failed/)
  await expect.poll(() => publishes).toBe(1)

  await page.getByRole('button', { name: 'Help', exact: true }).first().click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  // Drawn in the dialog, in the top layer above it
  await expect(dialog.locator('#toast')).toHaveCount(1)
  expect(await toast.evaluate((el) => el.matches(':popover-open'))).toBe(true)
  const retry = toast.locator('#toast-retry')
  expect(await hitInside(page, retry)).toBe(true)
  await retry.click()
  await expect.poll(() => publishes).toBe(2)
  await expect(dialog).toBeVisible()
  // Closed by its own button, the dialog stays
  await expect(toast).toHaveText(/E2E: publication failed/)
  const close = toast.locator('#toast-close')
  expect(await hitInside(page, close)).toBe(true)
  await close.click()
  // Another test's message may take the line at once
  await expect(toast).not.toContainText('E2E: publication failed')
  await expect(dialog).toBeVisible()
})

// A long form whose foot reaches the message's place, on a phone and on a wide window; a short dialog, whose foot stops above it
const DIALOGS = [
  { width: 390, height: 844, path: '/cas', opener: '[data-action=create-ca]', raised: true },
  { width: 1280, height: 800, path: '/cas', opener: '[data-action=create-ca]', raised: true },
  { width: 1800, height: 809, path: '/certificates', opener: 'button:has-text("Columns")', raised: false },
]
for (const { width, height, path, opener, raised } of DIALOGS) {
  test(`at ${width}x${height} a message leaves the buttons of a dialog of ${path} to the pointer`, async ({ page, api }) => {
    const told = uid('told-in-dialog')
    const live = await hearOnly(page, (event) => event.includes(told))
    await page.setViewportSize({ width, height })
    await page.goto(path)
    await live()
    await page.getByRole('main').locator(opener).first().click()
    const dialog = page.locator('dialog[open]').last()
    await expect(dialog).toBeVisible()
    // A long name: several lines on a phone
    await api.post('/groups', { name: raised ? `${told}-${'w'.repeat(40)}` : told, description: '' })
    const toast = dialog.locator('#toast.visible')
    await expect(toast).toContainText(told)
    const m = await dialog.evaluate((d) => {
      const t = d.querySelector('#toast')!.getBoundingClientRect()
      const buttons = [...[...d.querySelectorAll('.modal-actions')].filter((a) => (a as HTMLElement).offsetParent).pop()!.querySelectorAll('button')]
      const reach = (b: Element) => { const r = b.getBoundingClientRect(); return b.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)) }
      return {
        inWindow: t.top >= 0 && t.left >= 0 && t.right <= innerWidth && t.bottom <= innerHeight,
        covered: buttons.filter((b) => { const r = b.getBoundingClientRect(); return !reach(b) || (r.top < t.bottom && r.bottom > t.top && r.left < t.right && r.right > t.left) }).map((b) => b.textContent),
        buttons: buttons.length, foot: Math.round(innerHeight - t.bottom),
      }
    })
    expect(m).toMatchObject({ inWindow: true, covered: [] })
    expect(m.buttons).toBeGreaterThan(1)
    if (raised) expect(m.foot).toBeGreaterThan(40)
    else expect(m.foot).toBe(40)
  })
}

test('a message in a long dialog keeps clear of its foot when a refusal makes the foot taller', async ({ page, api }) => {
  const told = uid('told-in-dialog')
  const live = await hearOnly(page, (event) => event.includes(told))
  await page.route('**/api/v2/cas', (route) => route.request().method() === 'POST'
    ? route.fulfill({ status: 409, contentType: 'application/problem+json', body: JSON.stringify({ status: 409, detail: 'E2E: refused', message: 'E2E: refused' }) })
    : route.fallback())
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto('/cas')
  await live()
  await page.locator('[data-action=create-ca]').first().click()
  const dialog = page.locator('dialog[data-testid=create-ca-dialog]')
  await dialog.locator('#ca-cn').fill(uid('refused'))
  await api.post('/groups', { name: told, description: '' })
  const toast = dialog.locator('#toast.visible')
  await expect(toast).toContainText(told)
  await dialog.locator('.modal-actions').last().getByRole('button').last().click()
  await expect(dialog.locator('.dialog-notice')).toBeVisible()
  await expect(toast).toContainText(told)
  const gap = () => dialog.evaluate((d) => Math.round(d.querySelector('.dialog-notice')!.closest('.modal-actions')!.getBoundingClientRect().top - d.querySelector('#toast')!.getBoundingClientRect().bottom))
  await expect.poll(gap, { timeout: 2000 }).toBeGreaterThanOrEqual(8)
})

// The warning says what is left to do: neither the deletion's success nor the event of the revocation replaces it
test('a revocation not published says so for its whole time, though the certificate is deleted next', async ({ page, api }) => {
  const ca = await createCA(api)
  const cn = `${uid('kept')}.example.com`
  const cert = await issueCert(api, ca.id, { cn })
  await api.post(`/cas/${ca.id}/offline`, { password: 'E2e-offline-Pass-9z!', mode: 'password_protected' })
  await hearOnly(page, (event) => event.includes(cn))
  await page.goto(`/certificates?item=${cert.id}`)
  await page.locator('#inspector').getByRole('button', { name: /^Other actions/ }).click()
  await page.getByRole('menuitem', { name: 'Delete' }).click()
  const revoke = page.locator('dialog[data-testid=confirm-dialog]').getByRole('button', { name: /Revoke, then delete/i })
  await revoke.or(page.locator('[data-confirm-revoke]')).first().waitFor()
  if (await revoke.isVisible()) await revoke.click()
  await page.locator('[data-confirm-revoke]').click()
  const toast = page.locator('#toast.visible')
  await expect(toast).toContainText('The revocation is not published')
  await expect.poll(async () => (await api.get(`/certificates?search=${encodeURIComponent(cn)}`)).length ?? 0).toBe(0)
  await page.waitForTimeout(2000)
  await expect(toast).toContainText('The revocation is not published')
  // Then the deletion: in the page's own words, or in those of its live event when that one comes last
  await expect(toast).toContainText(/Successfully deleted|Certificate deleted/, { timeout: 8000 })
})
