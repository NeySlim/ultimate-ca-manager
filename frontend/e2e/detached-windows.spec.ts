import { test, expect, createCA, issueCert, uid } from './support/fixtures'

// The detached windows and the comparison of certificates, and the activity of the status bar

async function openInInspector(page, cn: string) {
  await page.getByRole('main').getByRole('searchbox').fill(cn)
  await page.getByRole('main').getByRole('button', { name: cn, exact: true }).click()
  await expect(page.locator('#inspector').getByRole('heading', { name: cn })).toBeVisible()
}

const box = async (locator) => (await locator.boundingBox())!

test('two certificates detached into windows move, come in front and close', async ({ page, api }) => {
  const ca = await createCA(api)
  const tag = uid('float')
  const a = await issueCert(api, ca.id, { cn: `${tag}-a.example.com` })
  const b = await issueCert(api, ca.id, { cn: `${tag}-b.example.com` })
  await page.goto('/certificates')

  await openInInspector(page, a.common_name)
  await page.locator('#inspector').getByRole('button', { name: 'Detach into a window' }).click()
  const winA = page.getByRole('dialog', { name: a.common_name })
  await expect(winA).toBeVisible()
  await expect(winA).toHaveAttribute('aria-modal', 'false')
  // The window shows the inspector's sections: its Extensions tab reads the certificate
  await winA.getByRole('tab', { name: 'Extensions', exact: true }).click()
  await expect(winA).toContainText(new RegExp(`DNS:\\s*${a.common_name.replace(/\./g, '\\.')}`))

  // Dragged by its title bar, the window moves by as much as the pointer (here off the list)
  const ra = await box(winA)
  const title = winA.locator('.float-title h2')
  const t = await box(title)
  await page.mouse.move(t.x + 10, t.y + t.height / 2)
  await page.mouse.down()
  await page.mouse.move(t.x + 610, t.y + t.height / 2 + 120, { steps: 8 })
  await page.mouse.up()
  const moved = await box(winA)
  expect(Math.round(moved.x - ra.x)).toBe(600)
  expect(Math.round(moved.y - ra.y)).toBe(120)

  await openInInspector(page, b.common_name)
  await page.locator('#inspector').getByRole('button', { name: 'Detach into a window' }).click()
  const winB = page.getByRole('dialog', { name: b.common_name })
  await expect(winB).toBeVisible()
  // Cascaded: the second opens down and right of where the first opened, in front of it
  const rb = await box(winB)
  expect(rb.x).toBeGreaterThan(ra.x)
  expect(rb.y).toBeGreaterThan(ra.y)
  const z = async (w) => Number(await w.evaluate((el) => el.style.zIndex))
  expect(await z(winB)).toBeGreaterThan(await z(winA))
  // Touched, the first comes in front of the second
  // A press on its title bar, clear of the second window and of the tools
  await winA.locator('.float-head').click({ position: { x: (await box(winA)).width - 140, y: 12 } })
  expect(await z(winA)).toBeGreaterThan(await z(winB))

  // The keyboard of its handle: an arrow moves it, Shift and an arrow resize it
  const handle = winA.getByRole('button', { name: 'Move or resize the window' })
  await handle.focus()
  await page.keyboard.press('ArrowRight')
  expect(Math.round((await box(winA)).x - moved.x)).toBe(20)
  await page.keyboard.press('Shift+ArrowDown')
  expect(Math.round((await box(winA)).height - moved.height)).toBe(20)

  // Inside the visible area, the status bar left free
  const view = page.viewportSize()!
  for (const w of [winA, winB]) {
    const r = await box(w)
    expect(r.x).toBeGreaterThanOrEqual(0)
    expect(r.x + r.width).toBeLessThanOrEqual(view.width)
    expect(r.y + r.height).toBeLessThanOrEqual(view.height)
  }

  // The status bar lists both and brings one back in front
  const bar = page.locator('footer.statusbar')
  // By the keyboard (a message of another test may sit over the bar): the front window first
  await bar.getByRole('button', { name: '2 windows' }).focus()
  await page.keyboard.press('Enter')
  await expect(bar.getByRole('menuitem', { name: a.common_name })).toBeFocused()
  await page.keyboard.press('ArrowDown')
  await expect(bar.getByRole('menuitem', { name: b.common_name })).toBeFocused()
  await page.keyboard.press('Enter')
  expect(await z(winB)).toBeGreaterThan(await z(winA))
  await expect(winB.getByRole('button', { name: 'Move or resize the window' })).toBeFocused()

  // The cross of the window behind closes it at the first press
  await winA.getByRole('button', { name: `Close the window ${a.common_name}` }).click()
  await expect(winA).toHaveCount(0)
  // Escape closes the window that has the focus
  await winB.getByRole('button', { name: 'Move or resize the window' }).focus()
  await page.keyboard.press('Escape')
  await expect(page.locator('[data-detached]')).toHaveCount(0)
})

test('a detached window stays when the page changes and keeps its place after a reload', async ({ page, api }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  await page.goto('/certificates')
  await openInInspector(page, cert.common_name)
  await page.locator('#inspector').getByRole('button', { name: 'Detach into a window' }).click()
  const win = page.getByRole('dialog', { name: cert.common_name })
  await win.getByRole('button', { name: 'Move or resize the window' }).focus()
  await page.keyboard.press('ArrowDown')
  const placed = await box(win)
  await page.goto('/cas')
  await expect(win).toBeVisible()
  await page.reload()
  await expect(win).toBeVisible()
  expect(Math.round((await box(win)).y)).toBe(Math.round(placed.y))
})

// Maximized: the work area under the masthead and over the status bar, inside the stage's margins (24 px here)
async function expectMaximized(page, win) {
  const view = page.viewportSize()!
  const main = await box(page.locator('.shell-main'))
  const bar = await box(page.locator('footer.statusbar'))
  const r = await box(win)
  expect(Math.round(r.x)).toBe(24)
  expect(Math.round(r.y)).toBe(Math.round(main.y) + 24)
  expect(Math.round(r.x + r.width)).toBe(view.width - 24)
  expect(Math.round(r.y + r.height)).toBe(Math.round(bar.y) - 24)
}

for (const size of [{ width: 1440, height: 900 }, { width: 1024, height: 700 }]) {
  test(`at ${size.width} x ${size.height} a window maximizes into the work area and restores to the pixel`, async ({ page, api }) => {
    await page.setViewportSize(size)
    const cert = await issueCert(api, (await createCA(api)).id)
    await page.goto('/certificates')
    await openInInspector(page, cert.common_name)
    await page.locator('#inspector').getByRole('button', { name: 'Detach into a window' }).click()
    const win = page.getByRole('dialog', { name: cert.common_name })
    await expect(win).toBeVisible()

    // The move handle, apart from the maximize button: the keyboard and the mouse move the window
    const handle = win.getByRole('button', { name: 'Move or resize the window' })
    const opened = await box(win)
    await handle.focus()
    await page.keyboard.press('ArrowRight')
    expect(Math.round((await box(win)).x - opened.x)).toBe(20)
    const h = await box(handle)
    await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2)
    await page.mouse.down()
    await page.mouse.move(h.x + h.width / 2 + 40, h.y + h.height / 2 + 30, { steps: 5 })
    await page.mouse.up()
    const placed = await box(win)
    expect(Math.round(placed.x - opened.x)).toBe(60)
    expect(Math.round(placed.y - opened.y)).toBe(30)

    await win.getByRole('button', { name: 'Maximize the window' }).click()
    await expectMaximized(page, win)
    await win.getByRole('button', { name: 'Restore the window' }).click()
    expect(await box(win)).toEqual(placed)

    // A double-click on the title bar does the same, and a drag of a maximized window moves nothing
    await win.locator('.float-title h2').dblclick()
    await expectMaximized(page, win)
    const t = await box(win.locator('.float-title h2'))
    await page.mouse.move(t.x + 5, t.y + 5)
    await page.mouse.down()
    await page.mouse.move(t.x + 105, t.y + 85, { steps: 5 })
    await page.mouse.up()
    await expectMaximized(page, win)
    await win.locator('.float-title h2').dblclick()
    expect(await box(win)).toEqual(placed)
  })
}

test('an authority and a request detach from their pages into windows of their own', async ({ page, api }) => {
  const ca = await createCA(api)
  await page.goto(`/cas/${ca.id}`)
  await page.getByTestId('ca-side').getByRole('button', { name: 'Detach into a window' }).click()
  const caWin = page.getByRole('dialog', { name: ca.common_name })
  await expect(caWin.getByRole('heading', { name: ca.common_name, level: 2 }).last()).toBeVisible()
  await expect(caWin.getByTestId('ca-side')).toContainText('Self-signed')

  const cn = `${uid('csr')}.example.com`
  const csr = await api.post('/csrs', { cn, key_type: 'RSA 2048' })
  await page.goto('/csrs')
  await page.getByRole('main').getByRole('row').filter({ hasText: cn }).locator('.entity-name').click()
  await expect(page.locator('#inspector').getByText(cn).first()).toBeVisible()
  await page.locator('#inspector').getByRole('button', { name: 'Detach into a window' }).click()
  // The request leaves the dock for its window, which shows the same sections
  await expect(page.locator('#inspector')).toHaveCount(0)
  const csrWin = page.locator(`[data-detached="csr:${csr.id}"]`)
  await expect(csrWin.getByRole('tab', { name: 'Details' })).toBeVisible()
  await expect(csrWin).toContainText(cn)
  // Both stay open together
  await expect(page.locator('[data-detached]')).toHaveCount(2)
})

test('three certificates compared side by side, then only their differences', async ({ page, api }) => {
  const ca = await createCA(api)
  const tag = uid('cmp')
  const certs = []
  for (const s of ['a', 'b', 'c']) certs.push(await issueCert(api, ca.id, { cn: `${tag}-${s}.example.com` }))
  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(tag)
  for (const c of certs) {
    await page.getByRole('row', { name: new RegExp(c.common_name.replace(/\./g, '\\.')) }).getByRole('checkbox').check()
  }
  await page.locator('.batchbar').getByRole('button', { name: 'Compare' }).click()
  const win = page.getByRole('dialog', { name: 'Compare 3 certificates' })
  await expect(win).toBeVisible()
  const table = win.locator('table.compare-table')
  await expect(table.locator('thead th')).toHaveText(['Property', ...certs.map((c) => c.common_name)])
  // One issuer for the three: the same line; their subjects differ
  await expect(table.locator('tr[data-row="issuer"]')).not.toHaveClass(/different/)
  await expect(table.locator('tr[data-row="subject"]')).toHaveClass(/different/)
  await expect(table.locator('tr[data-row="key"]')).toBeVisible()
  await win.getByRole('checkbox', { name: 'Show only the differences' }).check()
  await expect(table.locator('tr[data-row="issuer"]')).toHaveCount(0)
  await expect(table.locator('tr[data-row="subject"]')).toBeVisible()
  await expect(table.locator('tbody tr:not(.different)')).toHaveCount(0)
  // The comparison maximizes as the other windows do
  const placed = await box(win)
  await win.getByRole('button', { name: 'Maximize the window' }).click()
  await expectMaximized(page, win)
  await win.getByRole('button', { name: 'Restore the window' }).click()
  expect(await box(win)).toEqual(placed)
})

test('two certificates compared: an identical line merged, the name one has alone marked, then only the differences', async ({ page, api }) => {
  const ca = await createCA(api)
  const tag = uid('cmp2')
  const shared = `${tag}-shared.example.com`
  const extra = `${tag}-extra.example.com`
  const a = await issueCert(api, ca.id, { cn: `${tag}-a.example.com`, san_dns: [`${tag}-a.example.com`, shared, extra] })
  const b = await issueCert(api, ca.id, { cn: `${tag}-b.example.com`, san_dns: [`${tag}-b.example.com`, shared] })
  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(tag)
  for (const c of [a, b]) await page.getByRole('checkbox', { name: `Select ${c.common_name}`, exact: true }).check()
  await page.locator('.batchbar').getByRole('button', { name: 'Compare' }).click()
  const win = page.getByRole('dialog', { name: 'Compare 2 certificates' })
  const table = win.locator('table.compare-table')
  await expect(table).toBeVisible()
  // One issuer: a single cell across both certificates, marked identical
  const issuer = table.locator('tr[data-row="issuer"]')
  await expect(issuer.locator('td')).toHaveCount(1)
  await expect(issuer.locator('td')).toHaveAttribute('colspan', '2')
  await expect(issuer).toContainText('Identical')
  // Each one's own names marked, the first one's extra name among them; the shared name plain on both sides
  const san = table.locator('tr[data-row="san"]')
  await expect(san).toHaveClass(/different/)
  const [first, second] = [san.locator('td').nth(0), san.locator('td').nth(1)]
  await expect(first.locator('li.only')).toHaveText([`DNS: ${a.common_name} (not in every certificate)`, `DNS: ${extra} (not in every certificate)`])
  await expect(second.locator('li.only')).toHaveText([`DNS: ${b.common_name} (not in every certificate)`])
  for (const cell of [first, second]) await expect(cell.locator('li.common')).toHaveText([`DNS: ${shared}`])
  // No full selection ground: a differing line is drawn by the stroke on its label
  const ground = await table.locator('tr[data-row="san"]').evaluate((tr) => getComputedStyle(tr).backgroundColor)
  expect(ground).toBe('rgba(0, 0, 0, 0)')
  const differing = await table.locator('tbody tr.different').count()
  const total = await table.locator('tbody tr').count()
  await expect(win.locator('.compare-sum')).toContainText(`${differing} differences among ${total} properties`)
  await win.getByRole('checkbox', { name: 'Show only the differences' }).check()
  await expect(table.locator('tbody tr')).toHaveCount(differing)
  await expect(table.locator('tbody td[colspan]')).toHaveCount(0)
  await expect(table.locator('tr[data-row="san"] li.only')).toHaveCount(3)
})

test('four certificates compared on a phone: the dialog scrolls the columns under their labels', async ({ page, api }) => {
  const ca = await createCA(api)
  const tag = uid('cmp4')
  const certs = []
  for (const s of ['a', 'b', 'c', 'd']) certs.push(await issueCert(api, ca.id, { cn: `${tag}-${s}.example.com`, san_dns: [`${tag}-${s}.example.com`, `${tag}-common.example.com`] }))
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(tag)
  for (const c of certs) await page.getByRole('checkbox', { name: `Select ${c.common_name}`, exact: true }).check()
  await page.locator('.batchbar').getByRole('button', { name: 'Compare' }).click()
  const dialog = page.getByTestId('compare-dialog')
  const table = dialog.locator('table.compare-table')
  await expect(table).toBeVisible()
  await expect(table.locator('thead th')).toHaveText(['Property', ...certs.map((c) => c.common_name)])
  // The issuer across the four, once
  await expect(table.locator('tr[data-row="issuer"] td')).toHaveAttribute('colspan', '4')
  // Each certificate's own name marked, the name common to the four plain
  const san = table.locator('tr[data-row="san"]')
  await expect(san.locator('li.only')).toHaveCount(4)
  await expect(san.locator('li.common')).toHaveCount(4)
  // The columns keep a readable width and scroll; the labels stay in view
  const scroll = dialog.locator('.compare-scroll')
  const widths = await table.locator('thead th').evaluateAll((ths) => ths.map((th) => th.getBoundingClientRect().width))
  for (const w of widths.slice(1)) expect(w).toBeGreaterThanOrEqual(149)
  await scroll.evaluate((el) => { el.scrollLeft = el.scrollWidth })
  const label = await box(table.locator('tr[data-row="san"] th'))
  const frame = await box(scroll)
  expect(Math.round(label.x)).toBe(Math.round(frame.x))
  await dialog.getByRole('checkbox', { name: 'Show only the differences' }).check()
  await expect(table.locator('tr[data-row="issuer"]')).toHaveCount(0)
  await expect(table.locator('tbody tr:not(.different)')).toHaveCount(0)
})

test('the status bar sums up a pending approval and an entry of the queue, each a way to its page', async ({ page, api }) => {
  void api
  // The shared instance keeps its approvals empty for the other tests: the two reads answer here
  await page.route('**/api/v2/approvals/stats', (route) => route.fulfill({ json: { data: { pending: 1 } } }))
  await page.route('**/api/v2/dashboard/queue*', async (route) => {
    let response, body
    try {
      response = await route.fetch()
      body = await response.json()
    } catch {
      return // the page closed while the read was answered: nobody is left to show it
    }
    body.data = {
      ...body.data,
      items: [{ kind: 'approval_pending', tier: 'warning', id: 1, label: 'web', due_at: null, href_hint: '/approvals' }],
      counts: { ...(body.data?.counts || {}), approval_pending: 1, crl_missing: 0, ca_expiring: 0, truststore_expiring: 0, client_renewal_overdue: 0 },
      total: 1,
    }
    return route.fulfill({ response, json: body }).catch(() => {})
  })
  await page.goto('/certificates')
  const activity = page.locator('footer.statusbar').getByRole('group', { name: 'Activity' })
  await expect(activity.getByRole('link', { name: '1 approval pending' })).toBeVisible()
  await expect(activity.getByRole('link', { name: '1 to act on' })).toBeVisible()
  await expect(activity.getByText('Nothing pending')).toHaveCount(0)
  await activity.getByRole('link', { name: '1 approval pending' }).click()
  await expect(page).toHaveURL((url) => url.pathname === '/approvals')
  await activity.getByRole('link', { name: '1 to act on' }).click()
  await expect(page).toHaveURL((url) => url.pathname === '/')
  // The overview reads the queue again: no handler may still run once the context closes
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test('no Detach button and no window at phone width', async ({ page, api }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(cert.common_name)
  await page.getByRole('main').getByRole('button', { name: cert.common_name, exact: true }).first().click()
  await expect(page.locator('#inspector').getByRole('heading', { name: cert.common_name })).toBeVisible()
  await expect(page.locator('#inspector').getByRole('button', { name: 'Detach into a window' })).toHaveCount(0)
})

// The window inside the work area: under the masthead, above the status bar, within the browser's width;
// awaited, since a reload draws the window once before the shell around it is laid out
async function expectInWorkArea(page, win) {
  const view = page.viewportSize()!
  await expect(async () => {
    const main = await box(page.locator('.shell-main'))
    const bar = await box(page.locator('footer.statusbar'))
    const r = await box(win)
    expect(r.x).toBeGreaterThanOrEqual(0)
    expect(r.x + r.width).toBeLessThanOrEqual(view.width)
    expect(r.y).toBeGreaterThanOrEqual(main.y)
    expect(r.y + r.height).toBeLessThanOrEqual(bar.y)
  }).toPass({ timeout: 5000 })
}

test('a window keeps the place chosen across a smaller browser, a reload and a phone width, never over the masthead', async ({ page, api }) => {
  await page.setViewportSize({ width: 1600, height: 1000 })
  const cert = await issueCert(api, (await createCA(api)).id)
  await page.goto('/certificates')
  await openInInspector(page, cert.common_name)
  await page.locator('#inspector').getByRole('button', { name: 'Detach into a window' }).click()
  const win = page.getByRole('dialog', { name: cert.common_name })
  await win.getByRole('button', { name: 'Move or resize the window' }).focus()
  for (let i = 0; i < 20; i++) await page.keyboard.press('ArrowRight')
  for (let i = 0; i < 10; i++) await page.keyboard.press('Shift+ArrowDown')
  const placed = await box(win)

  // Smaller, then read back from the session at that size: drawn inside the work area
  await page.setViewportSize({ width: 1280, height: 720 })
  await expectInWorkArea(page, win)
  await page.setViewportSize({ width: 1000, height: 700 })
  await page.reload()
  await expect(win).toBeVisible()
  await expectInWorkArea(page, win)
  // A phone shows no window; the browser grown again gives the place back to the pixel
  await page.setViewportSize({ width: 800, height: 600 })
  await expect(page.locator('[data-detached]')).toHaveCount(0)
  await page.setViewportSize({ width: 1600, height: 1000 })
  await expect(win).toBeVisible()
  expect(await box(win)).toEqual(placed)
})

// Certificates open in windows for the session, at the places given, the last in front
async function seedWindows(page, certs, places) {
  const windows = certs.map((c, i) => ({ key: `certificate:${c.id}`, uid: `w-${i}`, kind: 'certificate', ids: [c.id], title: '', z: i + 1 }))
  const rects = Object.fromEntries(windows.map((w, i) => [w.key, places[i]]))
  await page.addInitScript((s) => { try { sessionStorage.setItem('ucm-detached', s) } catch { /* noop */ } }, JSON.stringify({ windows, rects, maxed: {} }))
}

// The messages of the other tests (a certificate issued) pass over the bottom of the page: kept out of the probes
const quietMessages = (page) => page.addStyleTag({ content: '#toast { display: none !important }' })

// Every probed point of the layer shows the layer itself: nothing is drawn over it there
const onTop = (page, sel: string) => page.locator(sel).evaluate((el) => {
  const b = el.getBoundingClientRect()
  return [0.15, 0.5, 0.85].every((f) => el.contains(document.elementFromPoint(b.x + b.width / 2, b.y + b.height * f)))
})

test('with a window maximized, the list of the windows, the notifications, the account and the modules open in front', async ({ page, api }) => {
  await page.setViewportSize({ width: 1489, height: 900 })
  const ca = await createCA(api)
  const tag = uid('layers')
  const a = await issueCert(api, ca.id, { cn: `${tag}-a.example.com` })
  const b = await issueCert(api, ca.id, { cn: `${tag}-b.example.com` })
  await seedWindows(page, [a, b], [{ x: 400, y: 140, w: 620, h: 560 }, { x: 460, y: 200, w: 620, h: 560 }])
  await page.goto('/certificates')
  await quietMessages(page)
  const winB = page.getByRole('dialog', { name: b.common_name })
  await winB.getByRole('button', { name: 'Maximize the window' }).click()
  await expectMaximized(page, winB)

  await page.locator('#detached-button').click()
  expect(await onTop(page, '#detached-menu')).toBe(true)
  // A click, not the keyboard: the entry takes the pointer and brings its window in front
  await page.locator('#detached-menu').getByRole('menuitem', { name: a.common_name }).click()
  await expect(page.getByRole('dialog', { name: a.common_name }).getByRole('button', { name: 'Move or resize the window' })).toBeFocused()
  await winB.locator('.float-head').click({ position: { x: 300, y: 12 } })

  await page.locator('#notif-button').click()
  await expect(page.locator('#notif-panel')).toBeVisible()
  expect(await onTop(page, '#notif-panel')).toBe(true)
  await page.locator('#notif-close').click({ trial: true })
  await page.locator('#notif-close').click()

  await page.locator('#user-button').click()
  await expect(page.locator('#user-menu')).toBeVisible()
  expect(await onTop(page, '#user-menu')).toBe(true)
  await page.locator('#user-account').click({ trial: true })

  await page.locator('#modules-button').click()
  await expect(page.locator('#modules-menu')).toBeVisible()
  expect(await onTop(page, '#modules-menu')).toBe(true)
  await page.locator('#modules-menu a').last().click({ trial: true })
})

test('the status bar keeps one line from 801 to 1000 px in French beside the dock, the list of the windows within reach', async ({ page, api }) => {
  await page.addInitScript(() => { try { localStorage.setItem('i18nextLng', 'fr') } catch { /* noop */ } })
  await page.route('**/api/v2/approvals/stats', (route) => route.fulfill({ json: { data: { pending: 1 } } }))
  const ca = await createCA(api)
  const tag = uid('bar')
  const certs = []
  for (const s of ['a', 'b', 'c', 'd']) certs.push(await issueCert(api, ca.id, { cn: `${tag}-${s}.example.com` }))
  // Three windows open in the session, low on the right, clear of the list; the fourth certificate in the dock
  await seedWindows(page, certs.slice(0, 3), [0, 1, 2].map((i) => ({ x: 540 + 28 * i, y: 400 + 10 * i, w: 380, h: 230 })))
  await page.setViewportSize({ width: 1000, height: 700 })
  await page.goto('/certificates')
  await openInInspector(page, certs[3].common_name)
  await expect(page.locator('#detached-button')).toBeVisible()

  for (const width of [801, 809, 820, 900, 1000]) {
    await page.setViewportSize({ width, height: 700 })
    const m = await page.locator('footer.statusbar').evaluate((bar) => ({
      bar: bar.getBoundingClientRect().height,
      parts: [...bar.children].map((k) => Math.round(k.getBoundingClientRect().height)),
      button: document.querySelector('#detached-button')!.getBoundingClientRect().bottom,
    }))
    expect(m.bar, `${width} px`).toBeLessThanOrEqual(26)
    for (const h of m.parts) expect(h, `${width} px`).toBeLessThanOrEqual(m.bar)
    expect(m.button, `${width} px`).toBeLessThanOrEqual(700)
    await page.locator('#detached-button').click({ trial: true })
  }
})

for (const lang of ['de', 'fr']) {
  test(`a loaded status bar from 801 px in ${lang} keeps the live connection and the list of the windows in view`, async ({ page, api }) => {
    await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lang)
    await page.route('**/api/v2/approvals/stats', (route) => route.fulfill({ json: { data: { pending: 3 } } }))
    await page.route('**/api/v2/dashboard/queue*', (route) => route.fulfill({ json: { data: { total: 25, counts: { manual_renewal_due: 25 }, items: [] } } }))
    await page.route('**/api/v2/system/jobs*', (route) => (route.request().method() === 'GET'
      ? route.fulfill({ json: { data: [{ id: 1, kind: 'backup' }, { id: 2, kind: 'discovery_dns' }] } }) : route.fallback()))
    const cert = await issueCert(api, (await createCA(api)).id)
    await seedWindows(page, [cert], [{ x: 400, y: 200, w: 380, h: 260 }])
    await page.setViewportSize({ width: 1000, height: 700 })
    await page.goto('/certificates')
    await quietMessages(page)
    await expect(page.locator('#detached-button')).toBeVisible()
    await expect(page.locator('footer.statusbar [data-job]')).toHaveCount(2)
    await expect(page.locator('footer.statusbar [data-dashboard-link="queue"]')).toBeVisible()
    // Drawn whole and on top at its centre, inside the browser
    const shown = (sel: string) => page.locator(sel).evaluate((el) => {
      const r = el.getBoundingClientRect()
      return r.width > 0 && r.right <= innerWidth && el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))
    })
    for (const width of [801, 820, 900, 1000]) {
      await page.setViewportSize({ width, height: 700 })
      for (const sel of ['#ws-button', 'footer.statusbar .live .dot', '#detached-button']) expect(await shown(sel), `${sel} at ${width} px`).toBe(true)
      const bar = await page.locator('footer.statusbar').evaluate((el) => [el.getBoundingClientRect().height, el.scrollWidth - el.clientWidth])
      expect(bar[0], `${width} px`).toBeLessThanOrEqual(26)
      expect(bar[1], `${width} px`).toBeLessThanOrEqual(0)
    }
  })
}

// In HA with a long node name, the node gives way to an ellipsis: the activity keeps its icons, no part covers another
test('a loaded status bar in HA with a long node name keeps the activity\'s icons and no part over another', async ({ page, api }) => {
  await page.addInitScript(() => { try { localStorage.setItem('i18nextLng', 'de') } catch { /* noop */ } })
  await page.route('**/api/v2/health', async (route) => {
    const real = await (await route.fetch()).json()
    await route.fulfill({ json: { ...real, ha: true, node_id: 'ucm-production-node-01.pki.example.internal', leader: true,
      cluster: { nodes: 3, stale: 0, leader_node_id: 'ucm-production-node-01.pki.example.internal' } } })
  })
  await page.route('**/api/v2/approvals/stats', (route) => route.fulfill({ json: { data: { pending: 3 } } }))
  await page.route('**/api/v2/dashboard/queue*', (route) => route.fulfill({ json: { data: { total: 25, counts: { manual_renewal_due: 25 }, items: [] } } }))
  await page.route('**/api/v2/system/jobs*', (route) => (route.request().method() === 'GET'
    ? route.fulfill({ json: { data: ['backup', 'restore', 'audit_verify', 'discovery_dns'].map((kind, id) => ({ id, kind })) } }) : route.fallback()))
  const cert = await issueCert(api, (await createCA(api)).id)
  await seedWindows(page, [cert], [{ x: 400, y: 200, w: 380, h: 260 }])
  await page.setViewportSize({ width: 1000, height: 700 })
  await page.goto('/certificates')
  await quietMessages(page)
  await expect(page.locator('#ha-button')).toBeVisible()
  await expect(page.locator('footer.statusbar .ha-node')).toBeAttached()
  await expect(page.locator('footer.statusbar [data-job]')).toHaveCount(4)
  for (const width of [801, 820, 900, 1000, 1280]) {
    await page.setViewportSize({ width, height: 700 })
    const m = await page.locator('footer.statusbar').evaluate((bar) => {
      const box = (el: Element) => el.getBoundingClientRect()
      const links = [...bar.querySelectorAll('.status-activity > :not(.detached-wrap), #detached-button')]
      const parts = [...bar.querySelectorAll('.live, .status-activity > *, #ha-button, .shortcut')]
        .map(box).filter((r) => r.width > 0).sort((a, b) => a.left - b.left)
      return {
        height: box(bar).height,
        scroll: bar.scrollWidth - bar.clientWidth,
        icons: links.map((a) => { const l = box(a); const i = box(a.querySelector('.icon')!); return i.width > 0 && i.left >= l.left && i.right <= l.right + 0.5 }),
        overlaps: parts.slice(1).map((r, i) => parts[i].right - r.left).filter((d) => d > 0.5),
        ws: box(document.querySelector('#ws-button')!).right <= innerWidth,
      }
    })
    expect(m.height, `${width} px`).toBeLessThanOrEqual(26)
    expect(m.scroll, `${width} px`).toBeLessThanOrEqual(0)
    expect(m.icons, `${width} px`).not.toContain(false)
    expect(m.overlaps, `${width} px`).toEqual([])
    expect(m.ws, `${width} px`).toBe(true)
  }
})

// The support card shown: the account reads as not having seen this version; nothing is written to it
async function showSupportCard(page) {
  const unseen = (prefs) => ({ ...(prefs || {}), kofi_seen_version: '0' })
  await page.route('**/api/v2/account/preferences', async (route) => {
    if (route.request().method() !== 'GET') return route.fulfill({ status: 200, contentType: 'application/json', body: '{"data":{}}' })
    const response = await route.fetch()
    const body = await response.json()
    body.data = unseen(body.data)
    return route.fulfill({ response, json: body })
  })
  await page.route('**/api/v2/auth/verify', async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    if (body?.data) body.data.preferences = unseen(body.data.preferences)
    return route.fulfill({ response, json: body })
  })
}

// Where the card and the panel overlap, the panel is drawn
const coveredBy = (page, panel: string) => page.locator('.kofi-card').evaluate((card, sel) => {
  const a = card.getBoundingClientRect()
  const p = document.querySelector(sel)!
  const b = p.getBoundingClientRect()
  const x0 = Math.max(a.left, b.left), x1 = Math.min(a.right, b.right), y0 = Math.max(a.top, b.top), y1 = Math.min(a.bottom, b.bottom)
  if (x1 - x0 < 4 || y1 - y0 < 4) return 'no overlap'
  return p.contains(document.elementFromPoint((x0 + x1) / 2, (y0 + y1) / 2)) ? 'panel' : 'card'
}, panel)

test('the Ko-fi card stays under the notifications, the modules menu and the account menu', async ({ page, api }) => {
  void api
  await page.addInitScript(() => { try { localStorage.setItem('i18nextLng', 'de') } catch { /* noop */ } })
  await showSupportCard(page)
  await page.setViewportSize({ width: 1024, height: 600 })
  await page.goto('/certificates')
  await quietMessages(page)
  await expect(page.locator('.kofi-card')).toBeVisible()
  expect(await onTop(page, '.kofi-card')).toBe(true)

  await page.locator('#notif-button').click()
  await expect(page.locator('#notif-panel')).toBeVisible()
  expect(await coveredBy(page, '#notif-panel')).toBe('panel')
  await page.locator('#notif-close').click()
  await page.locator('#modules-button').click()
  await expect(page.locator('#modules-menu')).toBeVisible()
  expect(await coveredBy(page, '#modules-menu')).toBe('panel')
  await page.keyboard.press('Escape')

  // On a phone the card does not float at all: the overview alone shows it, in its flow
  await page.setViewportSize({ width: 360, height: 640 })
  await expect(page.locator('.kofi-card')).toHaveCount(0)
  await page.locator('#user-button').click()
  await expect(page.locator('#user-menu')).toBeVisible()
  await page.locator('#user-lock').click({ trial: true })
  // A session check still in flight when the test ends finds its response gone: the routes leave first
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test('the Ko-fi card stays under a window opened after it and maximized', async ({ page, api }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  await showSupportCard(page)
  await page.setViewportSize({ width: 1489, height: 900 })
  await page.goto('/certificates')
  await quietMessages(page)
  await expect(page.locator('.kofi-card')).toBeVisible()
  await openInInspector(page, cert.common_name)
  await page.locator('#inspector').getByRole('button', { name: 'Detach into a window' }).click()
  const win = page.getByRole('dialog', { name: cert.common_name })
  await win.getByRole('button', { name: 'Maximize the window' }).click()
  await expectMaximized(page, win)
  await expect(page.locator('.kofi-card')).toBeVisible()
  expect(await coveredBy(page, '[data-detached]')).toBe('panel')
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})
