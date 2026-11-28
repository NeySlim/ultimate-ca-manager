import { test, expect, createCA, issueCert, type Page } from './support/fixtures'

// The list's answers are held back this long on the way back: what shows meanwhile is the tab's memory
const HELD_MS = 2500

const table = (page: Page) => page.getByRole('region', { name: 'Certificates table' })
const rowOf = (page: Page, cn: string) => table(page).getByRole('row', { name: new RegExp(cn.replace(/\./g, '\\.')) })

async function listSearched(page: Page, cn: string) {
  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(cn)
  // The search is in the address once sent: the list then shows this certificate alone
  await expect(page).toHaveURL(url => url.searchParams.get('q') === cn)
  await expect(table(page).getByRole('row')).toHaveCount(2)
  await expect(rowOf(page, cn)).toContainText('Valid')
}

// Another module through the menu, then the browser's Back: both stay inside the page
async function awayAndBack(page: Page) {
  await page.getByRole('navigation', { name: 'Main navigation' }).locator('a[href="/audit"]').click()
  await expect(page).toHaveURL(url => url.pathname === '/audit')
  // The list really left: a Back taken before the next page shows would keep it mounted
  await expect(table(page)).toBeHidden()
  await page.goBack()
  await expect(page).toHaveURL(url => url.pathname === '/certificates')
}

// Holds back the list's answers while `held.on`: a single route, so no answer is ever handled twice
async function holdListReads(page: Page) {
  // `released`: the reads let through, the held ones once their delay is over
  const held = { on: false, reads: 0, released: 0 }
  await page.route(/\/api\/v2\/certificates\?/, async route => {
    held.reads += 1
    if (held.on) await new Promise(resolve => setTimeout(resolve, HELD_MS))
    held.released += 1
    await route.continue()
  })
  return held
}

// While the list is read again, the row never shows `stale`
async function neverShows(page: Page, cn: string, stale: string) {
  const until = Date.now() + HELD_MS - 300
  while (Date.now() < until) {
    const text = await rowOf(page, cn).textContent({ timeout: 100 }).catch(() => '')
    expect(text).not.toContain(stale)
    await page.waitForTimeout(100)
  }
}

test('a revocation, another module, then back: the list shows the new state without the socket', async ({ page, api }) => {
  // The socket of this tab delivers no event: neither the revocation nor what tests beside do,
  // which would forget the memory this test shows
  await page.routeWebSocket(/socket\.io/, ws => {
    const server = ws.connectToServer()
    ws.onMessage(message => server.send(message))
    server.onMessage(message => { if (!String(message).startsWith('42["event"')) ws.send(message) })
  })
  const cert = await issueCert(api, (await createCA(api)).id)
  const cn = cert.common_name
  const held = await holdListReads(page)
  await listSearched(page, cn)

  await table(page).getByRole('button', { name: cn, exact: true }).click()
  const panel = page.locator('#inspector')
  await panel.getByRole('button', { name: `Other actions for ${cn}` }).click()
  await page.getByRole('dialog', { name: 'Certificate actions' }).getByRole('button', { name: 'Revoke the certificate…', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Revoke this certificate?' })
  await dialog.getByRole('button', { name: 'Revoke', exact: true }).click()
  await expect(dialog).toBeHidden()
  await expect.poll(async () => (await api.get(`/certificates/${cert.id}`)).revoked).toBe(true)
  // The list read after the revocation is the one the tab keeps
  await expect(rowOf(page, cn)).toContainText('Revoked')

  held.on = true
  const before = held.reads
  const released = held.released
  await awayAndBack(page)
  // Shown at once from the tab's memory, while the list's new answer is still held back
  await expect(rowOf(page, cn)).toContainText('Revoked', { timeout: HELD_MS - 1000 })
  expect(held.released).toBe(released)
  await neverShows(page, cn, 'Valid')
  await expect(rowOf(page, cn)).toContainText('Revoked')
  // The list was asked again on the way back: memory never stands in for the request
  expect(held.reads).toBeGreaterThan(before)
})

test('a second tab of the account hears of the revocation by its socket', async ({ page, api }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  const cn = cert.common_name
  await listSearched(page, cn)
  const other = await page.context().newPage()
  try {
    const held = await holdListReads(other)
    await listSearched(other, cn)
    // Made elsewhere than in `other`: only its socket can tell it
    await api.post(`/certificates/${cert.id}/revoke`, { reason: 'unspecified' })
    await expect(rowOf(other, cn)).toContainText('Revoked')
    held.on = true
    const before = held.reads
    await awayAndBack(other)
    await neverShows(other, cn, 'Valid')
    await expect(rowOf(other, cn)).toContainText('Revoked')
    expect(held.reads).toBeGreaterThan(before)
  } finally {
    await other.close()
  }
})
