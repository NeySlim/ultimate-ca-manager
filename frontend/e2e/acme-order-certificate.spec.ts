import { readFileSync } from 'node:fs'
import { test, expect, createCA, createUser, issueCert, pemBody, uid, type Api } from './support/fixtures'
import { CAN_SEED_ORDERS, seedOrder } from './support/acme-orders'
import { hearOnly } from './support/live'
import { csrDer } from './support/pki'

// #534: the certificate of an ACME client order on its page, and its key copied without being shown.
test.skip(!CAN_SEED_ORDERS, 'orders are placed straight in the database of a managed instance (UCM_E2E_DB)')

const pem = (label: string, der: Buffer) => `-----BEGIN ${label}-----\n${der.toString('base64').match(/.{1,64}/g)!.join('\n')}\n-----END ${label}-----\n`

async function issuedOrder(api: Api) {
  const cert = await issueCert(api, (await createCA(api)).id)
  const csrPem = pem('CERTIFICATE REQUEST', csrDer(cert.common_name))
  return { cert, order: seedOrder(cert.common_name, null, 'issued', { certificateId: cert.id, csrPem }) }
}
const KEY_BUTTONS = ['Copy Key', 'Download with key']
const address = (order: number) => `/acme?tab=letsencryptorders&order=${order}`
/** What the browser pastes: read as a user does, no permission asked, whatever the browser. */
async function pasted(page) {
  const other = await page.context().newPage()
  await other.setContent('<textarea></textarea>')
  await other.locator('textarea').focus()
  await other.keyboard.press('ControlOrMeta+V')
  const text = await other.locator('textarea').inputValue()
  await other.close()
  return text
}
const exportsOf = async (api: Api, id: number) => {
  const entries = await api.get(`/audit/logs?action=private_key_exported&resource_type=certificate&per_page=100`)
  return entries.filter((e) => e.resource_id === String(id))
}

test('the key is copied from the click to the clipboard, audited, and nowhere on the page', async ({ page, api, browserName }) => {
  // A headless Chromium grants a click nothing by itself, as a windowed one does
  if (browserName === 'chromium') await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
  const { cert, order } = await issuedOrder(api)
  await page.goto(address(order))
  const dock = page.locator('#inspector')
  const shown = dock.getByTestId('order-certificate')
  await expect(shown).toContainText('BEGIN CERTIFICATE')
  expect((await shown.textContent())!.match(/BEGIN CERTIFICATE/g)).toHaveLength(1)
  await dock.getByRole('button', { name: 'Copy PEM' }).first().click()
  await expect(dock.getByRole('button', { name: 'Copied!' })).toBeVisible()
  expect(await pasted(page)).toBe(await shown.textContent())
  // The mark of this copy is gone before the next one is awaited
  await expect(dock.getByRole('button', { name: 'Copied!' })).toHaveCount(0)

  // Every text the page holds from the click on, its fields included
  await page.evaluate(() => {
    const seen: string[] = ((window as any).__seen = [])
    const keep = () => seen.push(document.documentElement.outerHTML + [...document.querySelectorAll('input, textarea')].map((f: any) => f.value).join())
    new MutationObserver(keep).observe(document, { subtree: true, childList: true, characterData: true, attributes: true })
  })
  expect(await exportsOf(api, cert.id)).toHaveLength(0)
  await dock.getByRole('button', { name: 'Copy Key' }).click()
  await expect(dock.getByRole('button', { name: 'Copied!' })).toBeVisible()
  const copied = await pasted(page)
  const entries = await exportsOf(api, cert.id)
  expect(entries).toHaveLength(1)
  expect(entries[0].details).toBe('Private key exported as KEY (unencrypted)')

  const key = (await api.bytes('POST', `/certificates/${cert.id}/export`, { format: 'key' })).toString()
  expect(key).toContain('PRIVATE KEY')
  expect(copied).toBe(key)
  const line = pemBody(key).toString('base64').slice(0, 40)
  const seen: string[] = await page.evaluate(() => (window as any).__seen)
  expect(seen.length).toBeGreaterThan(0)
  expect(seen.some((text) => text.includes(line) || text.includes('PRIVATE KEY'))).toBe(false)
  const stored = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]))
  expect(stored).not.toContain(line)
})

test('the last key copied is the one on the clipboard, however late an earlier one comes', async ({ page, api, browserName }) => {
  if (browserName === 'chromium') await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
  const [a, b] = [await issuedOrder(api), await issuedOrder(api)]
  const key = async ({ cert }) => (await api.bytes('POST', `/certificates/${cert.id}/export`, { format: 'key' })).toString()
  const keyOfB = await key(b)
  // Both answers wait for their turn: the older one comes last
  const answer: Record<string, () => void> = {}
  const answered: Record<string, Promise<unknown>> = {}
  for (const [name, { cert }] of Object.entries({ a, b })) {
    const turn = new Promise<void>((done) => { answer[name] = done })
    await page.route(`**/api/v2/certificates/${cert.id}/export`, async (route) => { await turn; await route.continue() })
    answered[name] = page.waitForResponse((r) => r.url().endsWith(`/certificates/${cert.id}/export`)).then((r) => r.finished())
  }
  const dock = page.locator('#inspector')
  const copyKey = dock.getByRole('button', { name: 'Copy Key' })
  const show = async ({ cert, order }) => {
    await page.locator(`.page-content [data-open="${order}"]:visible`).first().click()
    await expect(dock.getByRole('heading', { name: cert.common_name })).toBeVisible()
    await expect(copyKey).toBeEnabled()
  }
  await page.goto('/acme?tab=letsencryptorders')
  await show(a)
  await copyKey.click()
  await show(b)
  await copyKey.click()
  answer.b()
  await expect(dock.getByRole('button', { name: 'Copied!' })).toBeVisible()
  await expect(dock.getByRole('button', { name: 'Copied!' })).toHaveCount(0)
  answer.a()
  await answered.a
  await page.waitForTimeout(500) // time for a copy that should not come
  await expect(dock.getByRole('button', { name: 'Copied!' })).toHaveCount(0)
  await expect(page.getByText('the key was not copied')).toHaveCount(0)
  expect(await pasted(page)).toBe(keyOfB)
})

test('the name copied from a detached certificate is not replaced by a key that comes later', async ({ page, api, browserName }) => {
  if (browserName === 'chromium') await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
  const { cert, order } = await issuedOrder(api)
  const other = await issueCert(api, (await createCA(api)).id)
  await hearOnly(page)
  const key = `certificate:${other.id}`
  await page.goto('/acme?tab=letsencryptorders')
  // The window stands over the list, clear of the order's panel
  await page.evaluate(([k, id]) => sessionStorage.setItem('ucm-detached', JSON.stringify({
    windows: [{ key: k, uid: 'w-copy', kind: 'certificate', ids: [id], title: '', z: 1 }], rects: { [k]: { x: 250, y: 200, w: 480, h: 420 } }, maxed: {},
  })), [key, String(other.id)] as const)
  let answer = () => {}
  const turn = new Promise<void>((done) => { answer = done })
  await page.route(`**/api/v2/certificates/${cert.id}/export`, async (route) => { await turn; await route.continue() })
  await page.goto(address(order))
  const win = page.locator(`[data-detached="${key}"]`)
  await expect(win.locator('.dock-heading h2')).toHaveText(other.common_name)
  const dock = page.locator('#inspector')
  const answered = page.waitForResponse((r) => r.url().endsWith(`/certificates/${cert.id}/export`)).then((r) => r.finished())
  await dock.getByRole('button', { name: 'Copy Key' }).click()
  await win.locator('.dock-heading [aria-haspopup="menu"]').click()
  await page.getByRole('menuitem', { name: 'Copy the common name' }).click()
  await expect(page.getByText('Common name copied').first()).toBeVisible()
  answer()
  await answered
  await page.waitForTimeout(500) // time for a copy that should not come
  await expect(dock.getByRole('button', { name: 'Copied!' })).toHaveCount(0)
  expect(await pasted(page)).toBe(other.common_name)
})

test('a page in place of the key is said, and not copied', async ({ page, api, browserName }) => {
  if (browserName === 'chromium') await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
  const { cert, order } = await issuedOrder(api)
  await hearOnly(page)
  await page.route(`**/api/v2/certificates/${cert.id}/export`, (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<html><body>Sign in to the proxy</body></html>' }))
  await page.goto(address(order))
  const dock = page.locator('#inspector')
  await dock.locator('.order-certificate').getByRole('button', { name: 'Copy PEM' }).click()
  await expect(dock.getByRole('button', { name: 'Copied!' })).toHaveCount(1)
  await expect(dock.getByRole('button', { name: 'Copied!' })).toHaveCount(0)
  await dock.getByRole('button', { name: 'Copy Key' }).click()
  await expect(page.getByText('The server did not answer with a private key: nothing was copied.').first()).toBeVisible()
  await expect(dock.getByRole('button', { name: 'Copied!' })).toHaveCount(0)
  expect(await pasted(page)).toBe(await dock.getByTestId('order-certificate').textContent())
})

test('a PEM that scrolls is read from the keyboard, in the focus loop of the panel', async ({ page, api }) => {
  const { order } = await issuedOrder(api)
  await page.goto(address(order))
  const dock = page.locator('#inspector')
  const frame = dock.getByRole('region', { name: 'Certificate request (CSR)' })
  await expect(dock.getByTestId('order-csr')).toBeVisible()
  await expect(frame).toHaveCount(0) // whole beside the list: no stop
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(frame).toHaveAttribute('tabindex', '0')
  await expect(dock.getByRole('region', { name: 'PEM Certificate' })).toHaveAttribute('tabindex', '0')
  // The frame ends the panel: back from the first control, and on from it to that control
  const first = dock.locator('button:visible, a[href]:visible, [tabindex="0"]:visible').first()
  await first.focus()
  await page.keyboard.press('Shift+Tab')
  await expect(frame).toBeFocused()
  await page.keyboard.press('ArrowRight')
  await expect.poll(() => frame.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0)
  await page.keyboard.press('Tab')
  await expect(first).toBeFocused()
})

test('an account without the right sees both key buttons off, and why', async ({ api, signIn }) => {
  const { order } = await issuedOrder(api)
  const user = await createUser(api, 'operator')
  const { page } = await signIn(user.username, user.password)
  await page.goto(address(order))
  const dock = page.locator('#inspector')
  await expect(dock.getByTestId('order-certificate')).toContainText('BEGIN CERTIFICATE')
  for (const name of KEY_BUTTONS) {
    await expect(dock.getByRole('button', { name })).toBeDisabled()
    await expect(dock.getByRole('button', { name })).toHaveAttribute('title', 'Private key export requires elevated permissions')
  }
})

test('the key is saved with the certificate, and not offered when UCM does not hold it', async ({ page, api }) => {
  const { cert, order } = await issuedOrder(api)
  await page.goto(address(order))
  const dock = page.locator('#inspector')
  const saved = page.waitForEvent('download')
  await dock.getByRole('button', { name: 'Download with key' }).click()
  const file = await saved
  expect(file.suggestedFilename()).toBe(`${cert.common_name}-with-key.pem`)
  expect(readFileSync(await file.path(), 'utf8')).toContain('PRIVATE KEY')

  // Signed from a CSR made elsewhere: no key in UCM
  const csrPem = pem('CERTIFICATE REQUEST', csrDer(`${uid('no-key')}.example.com`))
  const stored = await api.post('/csrs/upload', { name: uid('no-key'), pem: csrPem })
  const signed = await api.post(`/csrs/${stored.id}/sign`, { ca_id: (await createCA(api)).id, validity_days: 90 })
  const bare = await api.get(`/certificates/${signed.id}`)
  expect(bare.has_private_key).toBe(false)
  await page.goto(address(seedOrder(bare.common_name, null, 'issued', { certificateId: bare.id, csrPem })))
  await expect(dock.getByTestId('order-certificate')).toContainText('BEGIN CERTIFICATE')
  await expect(dock.getByRole('button', { name: 'Download Cert' })).toBeEnabled()
  for (const name of KEY_BUTTONS) await expect(dock.getByRole('button', { name })).toHaveCount(0)
})

/** Per PEM frame: whether its first full line is on one line, and how far the text runs past the frame. */
const frames = (page) => page.locator('#inspector .pem-frame pre').evaluateAll((list) => list.map((pre) => {
  const text = pre.firstChild!
  const from = text.textContent!.indexOf('\n') + 1
  const range = document.createRange()
  range.setStart(text, from)
  range.setEnd(text, from + 64)
  return { chars: range.toString().trim().length, lines: range.getClientRects().length, hidden: pre.scrollWidth - pre.clientWidth, font: parseFloat(getComputedStyle(pre).fontSize) }
}))

/** Whether each side of a PEM frame is darker than its middle, read in the blank line above its text. */
async function shades(page, frame) {
  const box = (await frame.boundingBox())!
  const shot = await page.screenshot({ clip: { x: box.x + 2, y: box.y + 5, width: box.width - 4, height: 4 } })
  return page.evaluate(async (data) => {
    const image = await createImageBitmap(new Blob([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))]))
    const canvas = new OffscreenCanvas(image.width, image.height).getContext('2d')!
    canvas.drawImage(image, 0, 0)
    const light = (x: number) => canvas.getImageData(x, 1, 1, 1).data.slice(0, 3).reduce((a, b) => a + b)
    const middle = light(image.width >> 1)
    return { left: middle - light(0) > 60, right: middle - light(image.width - 1) > 60 }
  }, shot.toString('base64'))
}

test('a PEM line of 64 characters is whole, beside the list and enlarged; a phone scrolls it', async ({ page, api }) => {
  const { cert, order } = await issuedOrder(api)
  await page.goto(address(order))
  const dock = page.locator('#inspector')
  await expect(dock.getByTestId('order-certificate')).toBeVisible()
  await expect(dock.getByTestId('order-csr')).toBeVisible()
  // What can be done of it is on screen without a scroll
  for (const name of ['Copy Key', 'Download with key']) await expect(dock.getByRole('button', { name })).toBeInViewport({ ratio: 1 })
  for (const width of [1440, 1600, 1920]) {
    await page.setViewportSize({ width, height: 900 })
    await expect.poll(() => frames(page), `${width}`).toEqual(Array(2).fill({ chars: 64, lines: 1, hidden: 0, font: 13 }))
    // The list keeps its columns beside it
    expect((await page.locator('.page-content').boundingBox())!.width).toBeGreaterThanOrEqual(560)
    await dock.locator('[data-action="dock-size"]').click()
    await expect.poll(() => frames(page), `${width} enlarged`).toEqual(Array(2).fill({ chars: 64, lines: 1, hidden: 0, font: 13 }))
    await dock.locator('[data-action="dock-size"]').click()
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await expect.poll(async () => (await frames(page)).map((f) => f.lines === 1 && f.hidden > 0)).toEqual([true, true])
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  // The side where text is left is shaded, the other is not
  const text = dock.getByTestId('order-certificate')
  await text.scrollIntoViewIfNeeded()
  expect(await shades(page, text)).toEqual({ left: false, right: true })
  await text.evaluate((pre) => { pre.scrollLeft = pre.scrollWidth })
  expect(await shades(page, text)).toEqual({ left: true, right: false })

  // The same frame on the page of the certificate
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/certificates/${cert.id}`)
  await page.locator('#inspector').getByRole('tab', { name: 'PEM' }).click()
  await expect.poll(async () => (await frames(page)).map((f) => [f.chars, f.lines, f.hidden])).toEqual([[64, 1, 0]])
})
