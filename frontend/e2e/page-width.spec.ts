import { test, expect, open, showEverySection, createCA, issueCert } from './support/fixtures'
import { panelOption } from './support/shell'

// The measures of the page: beside the side menu the page and the bar's contents hold 1852 px at most,
// centred, the bar's ground from the menu to the edge; the form cards and their texts have their own (below).
const EPS = 1
const PAGE = 1852
// The side menu, folded to its icons under 1200 px
const MENU = 220
const RAIL = 56
const menu = (w: number) => (w < 1200 ? RAIL : MENU)
// The stage's side margin: 24 px, 34 px from 1800 px, then what the page measure leaves of the room beside the menu
const margin = (w: number) => (w > 1920 ? Math.max(34, (w - menu(w) - PAGE) / 2) : w >= 1800 ? 34 : w <= 1000 ? 18 : 24)
const left = (w: number) => menu(w) + margin(w)

type Box = { x: number; y: number; width: number; height: number }
const box = async (locator): Promise<Box> => {
  await expect(locator).toBeVisible()
  return (await locator.boundingBox()) as Box
}
// The box inside an element's side paddings
const content = (locator) => locator.evaluate((el) => {
  const r = el.getBoundingClientRect(), c = getComputedStyle(el)
  const l = parseFloat(c.paddingLeft), rt = parseFloat(c.paddingRight)
  return { x: r.x + l, width: r.width - l - rt }
})
const near = (a: number, b: number, what: string) => expect(Math.abs(a - b), `${what}: ${a} for ${b}`).toBeLessThanOrEqual(EPS)

for (const width of [1600, 1880, 1920, 2560, 3440]) {
  test(`at ${width}px the page and the bar's contents share their measure beside the menu`, async ({ page, api: _api }) => {
    await page.setViewportSize({ width, height: 1000 })
    await open(page, '/certificates')
    const room = width - MENU
    const m = margin(width)
    const bar = await box(page.locator('.atl .masthead'))
    near(bar.x, MENU, 'bar left')
    near(bar.width, room, 'bar width')
    for (const part of ['.masthead', '#app > .stage']) {
      const c = await content(page.locator(`.atl ${part}`).first())
      near(c.x, MENU + m, `${part} content left`)
      near(c.width, room - 2 * m, `${part} content width`)
    }
    const tools = await box(page.locator('.masthead .global-tools'))
    near(tools.x + tools.width, width - m, 'tools right edge')
    const head = await box(page.locator('.atl .page-head'))
    near(head.x, MENU + m, 'page head left')
    near(head.width, room - 2 * m, 'page head width')
  })
}

test('at 3440px the notification panel stays at the window\'s edge', async ({ page, api: _api }) => {
  await page.setViewportSize({ width: 3440, height: 1440 })
  await open(page, '/certificates')
  await page.getByRole('button', { name: /^Notifications/ }).click()
  const panel = await box(page.getByRole('complementary', { name: 'Notifications' }))
  near(panel.x + panel.width, 3440, 'notification panel right edge')
})

for (const width of [1920, 3440]) {
  test(`at ${width}px a certificate's inspector and its detached window stay in the page`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 1200 })
    const cert = await issueCert(api, (await createCA(api)).id)
    await page.goto('/certificates')
    await page.getByRole('main').getByRole('searchbox').fill(cert.common_name)
    await page.getByRole('main').getByRole('button', { name: cert.common_name, exact: true }).click()
    const dock = page.locator('#inspector')
    await expect(dock.getByRole('heading', { name: cert.common_name })).toBeVisible()
    const m = margin(width)
    const d = await box(dock)
    expect(d.x).toBeGreaterThanOrEqual(MENU + m - EPS)
    expect(d.x + d.width).toBeLessThanOrEqual(width - m + EPS)
    await panelOption(dock, 'dock-detach')
    const win = page.getByRole('dialog', { name: cert.common_name })
    const w = await box(win)
    expect(w.x).toBeGreaterThanOrEqual(MENU + m - EPS)
    expect(w.x + w.width).toBeLessThanOrEqual(width - m + EPS)
    // Maximized: the stage's content box, as at 1920 px
    await win.getByRole('button', { name: 'Maximize the window' }).click()
    const full = await box(win)
    near(full.x, MENU + m, 'maximized left')
    near(full.width, width - MENU - 2 * m, 'maximized width')
  })
}

// The Extensions tab of a wide inspector: a value beside its name, the names of a column on one width (280 px at most)
for (const width of [1440, 1600, 1920, 2560]) {
  test(`at ${width}px an extension's value sits beside its name in the enlarged inspector`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 1200 })
    const cert = await issueCert(api, (await createCA(api)).id)
    await page.goto('/certificates')
    await page.getByRole('main').getByRole('searchbox').fill(cert.common_name)
    await page.getByRole('main').getByRole('button', { name: cert.common_name, exact: true }).click()
    await page.locator('#inspector').getByRole('button', { name: 'Enlarge the panel' }).click()
    await page.locator('#inspector').getByRole('tab', { name: 'Extensions' }).click()
    const list = page.getByTestId('certificate-extensions')
    await expect(list).toBeVisible()
    const rows = await list.locator('.extension').evaluateAll((els) => els.map((el) => {
      const r = el.getBoundingClientRect(), dt = el.querySelector('dt')!.getBoundingClientRect(), dd = el.querySelector('dd')!
      return { x: r.x, right: r.right, name: dt.right - dt.x, value: dd.getBoundingClientRect().x, align: getComputedStyle(dd).textAlign }
    }))
    expect(rows.length).toBeGreaterThan(3)
    const columns = [...new Set(rows.map((r) => Math.round(r.x)))]
    expect(columns).toHaveLength(2)
    for (const x of columns) {
      const col = rows.filter((r) => Math.round(r.x) === x)
      const start = col[0].value
      for (const r of col) {
        // one edge for the values of a column, 28 px past its longest name, never more than 280 px of name
        near(r.value, start, 'values of a column on one edge')
        expect(r.align).toMatch(/^(left|start)$/)
        expect(r.value - r.x).toBeLessThanOrEqual(280 + 28 + EPS)
      }
      expect(start - x).toBeLessThanOrEqual(Math.max(...col.map((r) => r.name)) + 28 + EPS)
    }
  })
}

// Guard against regression, green on the base as after
test('under 1100 px of inspector an extension keeps its value at the right of its row', async ({ page, api }) => {
  await page.setViewportSize({ width: 1024, height: 1200 })
  const cert = await issueCert(api, (await createCA(api)).id)
  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(cert.common_name)
  await page.getByRole('main').getByRole('button', { name: cert.common_name, exact: true }).click()
  await page.locator('#inspector').getByRole('tab', { name: 'Extensions' }).click()
  const row = page.getByTestId('certificate-extensions').locator('.extension').first()
  await expect(row).toBeVisible()
  const m = await row.evaluate((el) => ({ right: el.getBoundingClientRect().right, value: el.querySelector('dd')!.getBoundingClientRect().right, align: getComputedStyle(el.querySelector('dd')!).textAlign }))
  expect(m.align).toBe('right')
  near(m.value, m.right, 'value at the right edge of its row')
})

// The form pages (Settings, Account, the tools, the operations, the protocols' configuration): a card takes the whole column
// at every width; from 1280 px of column it lays its groups of fields in two columns 48 px apart. No field nor text grows:
// helps 62ch, notices 78ch, fields 640 px (220 px short).
const WIDE = 1280
const GUTTER = 48
const FIELD = 640
const SHORT = 220
const column = (w: number) => w - menu(w) - 2 * margin(w) - 224

// Every card of the page: its box, the blocks of its body (a plain group of fields beside another one, or what keeps the
// whole card: anything else, a group marked wide or stacked, a group alone in its run between two such blocks), its fields
const cardsOf = (page) => page.locator('.atl .settings-layout .settings-section').evaluateAll((els) => els.map((el) => {
  const r = el.getBoundingClientRect()
  const body = el.querySelector(':scope > .settings-body') as HTMLElement
  const c = getComputedStyle(body)
  const inner = { x: body.getBoundingClientRect().x + parseFloat(c.paddingLeft), width: body.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight) }
  const blocks = [...body.children].filter((k) => (k as HTMLElement).offsetParent && getComputedStyle(k).position === 'static').map((k) => {
    const b = k.getBoundingClientRect()
    const grid = k.matches('.settings-group') && k.querySelector(':scope > .settings-grid')
    return {
      group: k.matches('.settings-group:not(.wide,.stacked)'), plain: false, what: `${k.tagName.toLowerCase()}.${k.className}`,
      x: b.x, y: b.y, width: b.width, bottom: b.bottom, grid: grid ? getComputedStyle(grid).gridTemplateColumns.split(' ').length : 0,
    }
  })
  blocks.forEach((b, i) => { b.plain = b.group && !!(blocks[i - 1]?.group || blocks[i + 1]?.group) })
  const fields = [...body.querySelectorAll('.field > :is(input:not([type=checkbox],[type=radio],[type=file]), select, textarea)')]
    .filter((f) => (f as HTMLElement).offsetParent && !f.closest('dialog'))
    .map((f) => ({ id: f.id, short: !!f.closest('.field.short'), width: f.getBoundingClientRect().width }))
  return { id: el.id, x: r.x, width: r.width, inner, blocks, fields }
}))

// Texts wider than `measure` characters of their own font
const overMeasure = (page, selector: string, measure: number) => page.locator('.atl .settings-layout').evaluate((layout, [sel, ch]) => {
  const out: string[] = []
  for (const el of layout.querySelectorAll(sel as string)) {
    if (getComputedStyle(el).display === 'inline' || !(el as HTMLElement).offsetParent) continue
    const probe = document.createElement('span')
    probe.style.cssText = `position:absolute;visibility:hidden;width:${ch}ch`
    el.appendChild(probe)
    const limit = probe.getBoundingClientRect().width
    probe.remove()
    const w = el.getBoundingClientRect().width
    if (w > limit + 1) out.push(`${el.textContent?.slice(0, 40)}: ${Math.round(w)} > ${Math.round(limit)}`)
  }
  return out
}, [selector, measure] as const)

const expectCards = async (page, width: number, where: string) => {
  const toc = await box(page.locator('.atl .settings-toc'))
  near(toc.x, left(width), `${where}: contents at the left of the page`)
  const col = column(width)
  const wide = col >= WIDE
  const cards = await cardsOf(page)
  expect(cards.length, where).toBeGreaterThan(0)
  for (const c of cards) {
    near(c.x, toc.x + 200 + 24, `${where} ${c.id} beside the contents`)
    near(c.width, col, `${where} ${c.id} width`)
    const half = (c.inner.width - GUTTER) / 2
    const plain = c.blocks.filter((b) => b.plain)
    for (const b of c.blocks) {
      // a table, a notice, a test line, a group marked wide: the whole card; a group of fields: half of it from 1280 px
      near(b.width, wide && b.plain ? half : c.inner.width, `${where} ${c.id} ${b.what} width`)
      if (!wide || !b.plain) near(b.x, c.inner.x, `${where} ${c.id} ${b.what} left`)
      else expect([c.inner.x, c.inner.x + half + GUTTER].some((x) => Math.abs(b.x - x) <= EPS), `${where} ${c.id} ${b.what} in a column: ${b.x}`).toBe(true)
    }
    if (wide) {
      // runs of groups between two blocks on the whole card: both columns start level, their groups 20 px apart, none left alone at the right
      let run: typeof plain = []
      const close = () => {
        const left = run.filter((b) => Math.abs(b.x - c.inner.x) <= EPS), right = run.filter((b) => Math.abs(b.x - c.inner.x) > EPS)
        if (run.length > 1) expect(right.length, `${where} ${c.id}: two columns`).toBeGreaterThan(0)
        if (right.length) near(right[0].y, left[0].y, `${where} ${c.id}: columns start level`)
        for (const side of [left, right]) for (let i = 1; i < side.length; i++) near(side[i].y - side[i - 1].bottom, 20, `${where} ${c.id}: 20 px between groups`)
        run = []
      }
      for (const b of c.blocks) { if (b.plain) run.push(b); else close() }
      close()
      // a group on half a card: two columns of fields under 700 px, four from there; on the whole card, four
      for (const b of c.blocks.filter((k) => k.grid)) {
        expect(b.grid, `${where} ${c.id} ${b.what}: columns of a group of ${Math.round(b.width)} px`).toBe(b.plain && half < 700 ? 2 : 4)
      }
    }
    // a field keeps its cap at every width, whether the card lays its groups abreast or not
    for (const f of c.fields) expect(f.width, `${where} ${c.id} #${f.id}`).toBeLessThanOrEqual((f.short ? SHORT : FIELD) + EPS)
  }
  expect(await overMeasure(page, '.settings-body small, .settings-body p:not(.notice), .settings-section .panel-heading p', 62), `${where}: helps`).toEqual([])
  expect(await overMeasure(page, '.notice > span', 78), `${where}: notices`).toEqual([])
  return { toc, cards, wide, col }
}

// 1771, 1772, 1773: a column of 1279, 1280, 1281 px, each side of the switch of the groups
for (const width of [1280, 1440, 1600, 1771, 1772, 1773, 1920, 2560, 3440]) {
  test(`at ${width}px the settings' cards take the column, with two groups abreast from 1280 px of it`, async ({ page, api: _api }) => {
    await page.setViewportSize({ width, height: 1000 })
    await open(page, '/settings')
    await showEverySection(page)
    const { toc, cards, wide, col } = await expectCards(page, width, '/settings')
    expect(cards.length).toBeGreaterThan(10)
    // the limits themselves are on the page: a notice and a help long enough to be cut, a long field at its cap
    const general = cards.find((c) => c.id === 'set-sec-general')!
    expect(general.blocks.filter((b) => b.plain).length).toBeGreaterThanOrEqual(4)
    near(general.fields.find((f) => f.id === 'set-base_url')!.width, Math.min(FIELD, wide ? (general.inner.width - GUTTER) / 2 : general.inner.width), 'public URL')
    // the restore of a backup, alone after the list of archives, takes the card
    const backup = cards.find((c) => c.id === 'set-sec-backup')!
    near(backup.blocks[backup.blocks.length - 1].width, backup.inner.width, 'restore from backup')
    // The save state is in the page head, centred over the cards' column (#455)
    const bar = await box(page.locator('.page-head #settings-savebar'))
    near(bar.x + bar.width / 2, toc.x + 200 + 24 + col / 2, 'save state over the middle of the cards')
    // A help held to the measure in a centred empty block stays centred under its title
    const empties = await page.locator('.atl .settings-layout').evaluate((layout) => [...layout.querySelectorAll('.settings-body .empty p')]
      .filter((p) => (p as HTMLElement).offsetParent)
      .map((p) => {
        const a = p.getBoundingClientRect(), b = p.closest('.empty')!.getBoundingClientRect()
        return Math.round(Math.abs((a.left + a.right) / 2 - (b.left + b.right) / 2))
      }))
    expect(empties.length).toBeGreaterThan(0)
    expect(empties.filter((d) => d > 1)).toEqual([])
  })
}

for (const width of [1280, 1600, 1920, 2560]) {
  test(`at ${width}px the account and the one-group form pages follow the same rule, their contents at the left`, async ({ page, api: _api }) => {
    await page.setViewportSize({ width, height: 1000 })
    // The proxy form shows once an account of a CA is published
    await page.route((url) => url.pathname === '/api/v2/acme/client/accounts', (route) => route.request().method() !== 'GET' ? route.continue() : route.fulfill({
      json: { data: [{ id: 1, label: "Let's Encrypt", directory_url: 'https://acme-v02.api.letsencrypt.org/directory', is_default: true, is_registered: true, proxy_enabled: true, proxy_slug: 'letsencrypt' }] },
    }))
    for (const path of ['/account', '/tools', '/operations', '/operations?tab=export', '/acme?tab=config', '/acme-client?tab=config', '/acme-client?tab=proxy', '/scep-config?tab=config', '/est-config?tab=config', '/tsa-config?tab=config']) {
      await open(page, path)
      await expect(page.locator('.atl .settings-layout .settings-section').first()).toBeVisible()
      const { cards, wide } = await expectCards(page, width, path)
      // a group alone in its run takes the whole card (expectCards), never half of it with the other half empty
      if (wide) for (const c of cards) {
        for (const b of c.blocks.filter((k) => k.group && !k.plain)) near(b.width, c.inner.width, `${path} ${c.id} ${b.what}: alone, on the card`)
      }
      if (path === '/acme?tab=config') {
        // the profiles editor holds its stacked group's width: its card's, on the whole column
        const profiles = cards.find((c) => c.id === 'set-sec-profiles')!
        const editor = await box(page.locator('#set-sec-profiles .profiles-editor'))
        near(editor.width, profiles.inner.width, 'profiles editor on its card')
        expect(editor.width).toBeGreaterThanOrEqual(column(width) - 2 - 40 - EPS)
        // a stacked group keeps the card even beside a group of fields (none does today: one is set beside it)
        if (wide) {
          const stacked = await page.locator('#set-sec-profiles .settings-group.stacked').evaluate((el) => {
            el.before(document.querySelector('#set-sec-server .settings-group')!.cloneNode(true))
            const w = el.getBoundingClientRect().width
            el.previousElementSibling!.remove()
            return w
          })
          near(stacked, profiles.inner.width, 'stacked group beside a group of fields')
        }
      }
    }
  })
}

// The public URL never grows past its cap as the window grows, and never shrinks on either side of the switch of the groups;
// at the switch (1771 to 1772) it only gives back what its cap exceeds a half card (640 to 595 px, not 1237 to 595)
test('the public URL widens with the window up to its cap, on either side of the switch of the groups', async ({ page, api: _api }) => {
  const url = async (width: number) => {
    await page.setViewportSize({ width, height: 1000 })
    await open(page, '/settings')
    await expect(page.locator('#set-base_url')).toBeVisible()
    return (await box(page.locator('#set-base_url'))).width
  }
  const narrow: number[] = [], wide: number[] = []
  for (const w of [1200, 1500, 1709, 1771]) narrow.push(await url(w))
  for (const w of [1772, 1773, 1799, 1920]) wide.push(await url(w))
  for (const side of [narrow, wide]) for (let i = 1; i < side.length; i++) expect(side[i], `${side}`).toBeGreaterThanOrEqual(side[i - 1] - EPS)
  for (const w of [...narrow, ...wide]) expect(w, `${narrow} | ${wide}`).toBeLessThanOrEqual(FIELD + EPS)
  const half = (column(1772) - 2 - 40 - GUTTER) / 2
  near(wide[0], Math.min(FIELD, half), 'public URL on half a card at 1772 px')
  expect(narrow[narrow.length - 1] - wide[0], `1771 then 1772: ${narrow} | ${wide}`).toBeLessThanOrEqual(FIELD - half + EPS)
})

// Under the switch of the groups: one group per line, the card on the whole column
for (const width of [820, 1024]) {
  test(`at ${width}px the settings keep one group per line in cards on the whole column`, async ({ page, api: _api }) => {
    await page.setViewportSize({ width, height: 1000 })
    await open(page, '/settings')
    await showEverySection(page)
    await expect(page.locator('#set-sec-general')).toBeVisible()
    const cards = await cardsOf(page)
    expect(cards.length).toBeGreaterThan(10)
    for (const c of cards) {
      near(c.width, column(width), `${c.id} width`)
      for (const b of c.blocks) near(b.width, c.inner.width, `${c.id} ${b.what} width`)
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  })
}

test('on a phone the settings keep one column', async ({ page, api: _api }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await open(page, '/settings')
  const columns = await page.locator('.atl .settings-layout').evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(' ').length)
  expect(columns).toBe(1)
})

for (const width of [1920, 3440]) {
  test(`at ${width}px the guide keeps its own measure, its bar's contents in the page`, async ({ page, api: _api }) => {
    await page.setViewportSize({ width, height: 1000 })
    await page.goto('/guide/acme')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('ACME server')
    // The guide scrolls the document: the page is the width its scroll bar leaves
    const view = await page.evaluate(() => document.querySelector('.guide-app')!.clientWidth)
    const m = view > 1920 ? (view - PAGE) / 2 : 34
    near((await box(page.locator('.guide-head .brand'))).x, m, 'guide brand')
    const back = await box(page.locator('.guide-head .guide-back'))
    near(back.x + back.width, view - m, 'guide back button')
    near((await box(page.locator('.guide-toc'))).width, 220, 'guide contents')
    near((await box(page.locator('.guide-main'))).width, 972, 'guide reading column')
  })
}

// A 1440 px window zoomed to 200 %: the page reflows, nothing leaves its side nor needs a sideways scroll
test('at 200 % zoom every page folds into the width and keeps its actions', async ({ page, api }) => {
  const ca = await createCA(api)
  const cert = await issueCert(api, ca.id)
  await page.setViewportSize({ width: 720, height: 450 })
  for (const path of ['/', '/certificates', '/cas', '/csrs', '/templates', '/ssh/cas', '/users', '/approvals', '/audit', '/settings', '/truststore']) {
    await open(page, path)
    await expect(page.locator('.atl .page-head h1')).toBeVisible()
    const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(over, `${path} scrolls sideways`).toBeLessThanOrEqual(0)
    for (const b of await page.locator('.atl .page-head .actions button:visible').all()) {
      const r = await box(b)
      expect(r.x, path).toBeGreaterThanOrEqual(0)
      expect(r.x + r.width, path).toBeLessThanOrEqual(720 + EPS)
    }
  }
  await open(page, `/certificates?item=${cert.id}`)
  await page.locator('[data-cert-menu]').first().click()
  const menu = page.getByTestId('action-menu')
  await expect(menu.getByRole('menuitem').last()).toHaveText(/Delete|Revoke/)
  await menu.getByRole('menuitem').last().scrollIntoViewIfNeeded()
  const last = await box(menu.getByRole('menuitem').last())
  expect(last.y + last.height).toBeLessThanOrEqual(450 + EPS)
})
