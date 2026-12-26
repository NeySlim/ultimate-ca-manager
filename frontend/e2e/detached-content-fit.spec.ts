import { test, expect, createCA, issueCert, uid } from './support/fixtures'

// The content of the detached windows follows the window's own size, never the browser's: an authority
// scrolls to its last section, a low certificate keeps its tabs, the heading wraps without overlap, a wide
// authority goes to two columns, the comparison keeps a useful table (RSZ2)

type Rect = { x: number; y: number; w: number; h: number }

const box = async (locator) => (await locator.boundingBox())!

// One window of `kind` over `path`, at `rect`, as the session keeps it across a reload
async function openWindow(page, path: string, kind: string, ids: Array<number | string>, rect: Rect) {
  const key = `${kind}:${ids.join(',')}`
  if (!page.url().includes(path)) await page.goto(path)
  await page.evaluate(([k, kd, list, r]) => {
    sessionStorage.setItem('ucm-detached', JSON.stringify({
      windows: [{ key: k, uid: 'w-fit', kind: kd, ids: list.map(String), title: '', z: 1 }], rects: { [k]: r }, maxed: {},
    }))
  }, [key, kind, ids, rect] as const)
  await page.reload()
  const win = page.locator(`[data-detached="${key}"]`)
  await expect(win).toBeVisible()
  const r = await box(win)
  expect([Math.round(r.width), Math.round(r.height)]).toEqual([rect.w, rect.h])
  return win
}

// The certificate read as a post-quantum one (nothing is written): a second badge, and PKCS#12 and JKS unavailable at length
async function readAsPostQuantum(page, id: number) {
  await page.route(`**/api/v2/certificates/${id}`, async (route) => {
    if (route.request().method() !== 'GET') return route.continue()
    let response, body
    try {
      response = await route.fetch()
      body = await response.json()
    } catch {
      return // a reload dropped the read: nobody is left to show it
    }
    Object.assign(body.data, { key_algo: 'ML-DSA-87', key_algorithm: 'ML-DSA-87', key_type: 'ML-DSA-87', key_size: null, post_quantum: true })
    return route.fulfill({ response, json: body }).catch(() => {})
  })
}

const language = (page, lng: string) => page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lng)

// The elements of the window that scroll vertically, by class
const scrollers = (win) => win.evaluate((w) => [...w.querySelectorAll('*')]
  .filter((el) => /auto|scroll/.test(getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight + 1)
  .map((el) => String(el.className).split(' ')[0]))

test('an authority window scrolls to its last section, at 600 x 600 and 360 x 360', async ({ page, api }) => {
  const ca = await createCA(api)
  for (const [w, h] of [[600, 600], [360, 360]]) {
    const win = await openWindow(page, '/cas', 'ca', [ca.id], { x: 40, y: 40, w, h })
    const side = win.getByTestId('ca-side')
    await expect(side.getByRole('heading', { name: 'Revocation' })).toBeVisible()
    const last = side.locator(':scope > section').last()
    await expect(last).toBeAttached()
    const body = await box(win.locator('.float-body'))
    await page.mouse.move(body.x + body.width / 2, body.y + body.height / 2)
    // The wheel on the body brings the authority's last section into the window
    await expect.poll(async () => {
      await page.mouse.wheel(0, 800)
      const l = await box(last)
      return l.y + l.height <= body.y + body.height + 1
    }, { message: `the last section in view at ${w} x ${h}` }).toBe(true)
  }
})

test('a certificate window at 360 x 220 keeps its tabs in view and scrolls only its panel', async ({ page, api }) => {
  const ca = await createCA(api)
  // A long name and two badges: the heaviest heading
  const cn = `${uid('low')}-concentrator.branch-office.example.com`
  const cert = await issueCert(api, ca.id, { cn, san_dns: [cn, `www.${cn}`, `api.${cn}`, `mail.${cn}`] })
  await readAsPostQuantum(page, cert.id)
  const win = await openWindow(page, '/certificates', 'certificate', [cert.id], { x: 60, y: 60, w: 360, h: 220 })
  const panel = win.locator('.detail-panel')
  await expect(panel.locator('[data-testid=certificate-overview]')).toBeVisible()
  await expect(win.getByTestId('post-quantum-badge')).toBeVisible()
  const frame = await box(win)
  // Every tab inside the window, not scrolled into view
  for (const tab of await win.getByRole('tab').all()) {
    const t = await box(tab)
    expect(t.y + t.height, await tab.innerText()).toBeLessThanOrEqual(frame.y + frame.height + 0.5)
  }
  // One scroll: the panel's, of a useful height; the body holds still
  expect(await scrollers(win)).toEqual(['detail-panel'])
  expect((await box(panel)).height).toBeGreaterThanOrEqual(48)
  // The panel's content is reached by the wheel
  const p = await box(panel)
  await page.mouse.move(p.x + p.width / 2, p.y + p.height / 2)
  await expect.poll(async () => {
    await page.mouse.wheel(0, 600)
    return panel.evaluate((el) => el.scrollTop + el.clientHeight >= el.scrollHeight - 1)
  }).toBe(true)
  // A tab answers a click where it stands
  await win.getByRole('tab', { name: 'Extensions', exact: true }).click()
  await expect(win.getByRole('tab', { name: 'Extensions', exact: true })).toHaveAttribute('aria-selected', 'true')
  expect(await win.locator('.float-body').evaluate((el) => el.scrollTop)).toBe(0)
})

for (const lng of ['fr', 'de']) {
  test(`the heading of a certificate window wraps without overlap from 360 to 640 (${lng})`, async ({ page, api }) => {
    await language(page, lng)
    const ca = await createCA(api)
    const cert = await issueCert(api, ca.id, { cn: `${uid('heading')}-gateway.example.com` })
    await readAsPostQuantum(page, cert.id)
    await page.goto('/certificates')
    for (const w of [360, 420, 480, 560, 640]) {
      const win = await openWindow(page, '/certificates', 'certificate', [cert.id], { x: 40, y: 40, w, h: 600 })
      const heading = win.locator('.dock-heading')
      await expect(heading.locator('.actions .btn').first()).toBeVisible()
      await expect(heading.getByTestId('post-quantum-badge')).toBeVisible()
      const m = await heading.evaluate((head) => {
        const name = head.querySelector('h2')!
        const range = document.createRange()
        range.selectNodeContents(name)
        const parts = [
          { what: 'name', rects: [...range.getClientRects()] },
          ...[...head.querySelectorAll('.detail-title > :not(h2):not(svg)')].map((el) => ({ what: (el as HTMLElement).innerText, rects: [el.getBoundingClientRect()] })),
          ...[...head.querySelectorAll('.actions > *')].map((el) => ({ what: (el as HTMLElement).innerText || el.getAttribute('aria-label'), rects: [el.getBoundingClientRect()] })),
        ]
        const hits: string[] = []
        for (let i = 0; i < parts.length; i += 1) {
          for (let j = i + 1; j < parts.length; j += 1) {
            for (const a of parts[i].rects) for (const b of parts[j].rects) {
              const x = Math.min(a.right, b.right) - Math.max(a.left, b.left)
              const y = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)
              if (x > 1 && y > 1) hits.push(`${parts[i].what} / ${parts[j].what}`)
            }
          }
        }
        const lines = new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size
        return { hits, nameWidth: Math.round(name.getBoundingClientRect().width), lines }
      })
      expect(m.hits, `overlaps at ${w}`).toEqual([])
      // The name keeps the width of its line: two lines at most, never a column of letters
      expect(m.nameWidth, `name width at ${w}`).toBeGreaterThanOrEqual(150)
      expect(m.lines, `name lines at ${w}`).toBeLessThanOrEqual(2)
    }
  })
}

test.describe('an authority window in a browser of 1000 px', () => {
  test.use({ viewport: { width: 1000, height: 800 } })

  test('stays in one column while the window is narrow, whatever the browser', async ({ page, api }) => {
    const ca = await createCA(api)
    // A sheet loaded apart may fail and is never asked again: the windows are drawn by the entry's alone
    await page.route(/\/assets\/(?!index-)[^/]*\.css/, (route) => route.abort())
    const win = await openWindow(page, '/cas', 'ca', [ca.id], { x: 40, y: 40, w: 520, h: 600 })
    const side = win.getByTestId('ca-side')
    await expect(side.getByRole('heading', { name: 'Revocation' })).toBeVisible()
    expect(await side.evaluate((el) => getComputedStyle(el).display)).toBe('block')
  })
})

for (const [title, failures] of [['once is drawn on a second try', 1], ['at each try says so in the window, the console kept', Infinity]] as const) {
  test(`a window whose code fails to load ${title}`, async ({ page, api }) => {
    const ca = await createCA(api)
    const win = await openWindow(page, '/cas', 'ca', [ca.id], { x: 40, y: 40, w: 520, h: 600 })
    let asked = 0
    await page.route('**/assets/CAFloat-*.js', (route) => (asked++ < failures ? route.abort() : route.continue()))
    let loads = 0
    page.on('load', () => { loads += 1 })
    await page.reload()
    if (failures === 1) await expect(win.getByTestId('ca-side').getByRole('heading', { name: 'Revocation' })).toBeVisible()
    else {
      await expect(win.getByRole('alert')).toBeVisible()
    }
    await expect(page.locator('#main-title')).toBeVisible()
    expect([asked, loads]).toEqual([2, 1])
    if (failures === 1) return
    // Its button reloads the page, the window back with its content
    await page.unroute('**/assets/CAFloat-*.js')
    await win.getByRole('alert').getByRole('button').click()
    await expect(win.getByTestId('ca-side').getByRole('heading', { name: 'Revocation' })).toBeVisible()
  })
}

test('a page whose code never loads ends on the error, it does not reload in a loop', async ({ page, api: _signedIn }) => {
  await page.goto('/certificates')
  await page.route('**/assets/CAsPage-*.js', (route) => route.abort())
  let loads = 0
  page.on('load', () => { loads += 1 })
  await page.goto('/cas').catch(() => {}) // the console's own reload may cut it
  await expect(page.getByText('Something went wrong')).toBeVisible()
  await expect(page.getByText(/reconnect|Service is back/)).toHaveCount(0)
  const settled = loads
  await page.waitForTimeout(4000)
  expect([settled <= 2, loads]).toEqual([true, settled])
  await page.unroute('**/assets/CAsPage-*.js')
  await page.getByRole('button', { name: 'Try Again' }).click()
  await expect(page.locator('#main-title')).toBeVisible()
})

// Where the authority's sections stand: how many in each half of the panel, and the top of the first one of each half
const sectionHalves = (side) => side.evaluate((el) => {
  const s = el.getBoundingClientRect()
  const mid = s.left + s.width / 2
  const rects = [...el.querySelectorAll('.kvg section.ca-side-section')].map((x) => x.getBoundingClientRect())
  const left = rects.filter((r) => r.right <= mid + 1), right = rects.filter((r) => r.left >= mid - 1)
  return {
    total: rects.length, left: left.length, right: right.length,
    tops: [left, right].map((half) => (half.length ? Math.round(Math.min(...half.map((r) => r.top))) : null)),
  }
})

// The words of the facts' terms and values drawn on two lines (technical values in their chip left out)
const brokenWords = (side) => side.evaluate((el) => {
  const out: string[] = []
  for (const cell of el.querySelectorAll('.kvg dl.kv > .row > :is(dt, dd.v)')) {
    const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT)
    for (let node = walker.nextNode() as Text | null; node; node = walker.nextNode() as Text | null) {
      if (node.parentElement?.closest('.code-value, .mono, code')) continue
      for (const m of node.data.matchAll(/[\p{L}\p{N}]+/gu)) {
        const range = document.createRange()
        range.setStart(node, m.index!)
        range.setEnd(node, m.index! + m[0].length)
        if (new Set([...range.getClientRects()].filter((r) => r.width > 0).map((r) => Math.round(r.top))).size > 1) out.push(m[0])
      }
    }
  }
  return out
})

test('an authority window goes to two columns past 760 px, its sections shared between them', async ({ page, api }) => {
  const ca = await createCA(api)
  let win = await openWindow(page, '/cas', 'ca', [ca.id], { x: 40, y: 40, w: 740, h: 600 })
  let side = win.getByTestId('ca-side')
  await expect(side.getByRole('heading', { name: 'Revocation' })).toBeVisible()
  // One column: every section on the panel's whole width
  expect(await sectionHalves(side)).toMatchObject({ total: 4, left: 0, right: 0 })
  for (const w of [770, 1100]) {
    win = await openWindow(page, '/cas', 'ca', [ca.id], { x: 20, y: 20, w, h: 600 })
    side = win.getByTestId('ca-side')
    await expect(side.getByRole('heading', { name: 'Revocation' })).toBeVisible()
    // Two columns that both carry facts from their top: identity and key, then issuance and revocation
    const halves = await sectionHalves(side)
    expect(halves, `sections at ${w}`).toMatchObject({ total: 4, left: 2, right: 2 })
    expect(Math.abs(halves.tops[0]! - halves.tops[1]!), `tops at ${w}`).toBeLessThanOrEqual(1)
    const widths = await side.locator('.ca-side-bar .btn').evaluateAll((els) => els.map((el) => el.getBoundingClientRect().width))
    expect(widths.length).toBeGreaterThan(0)
    for (const width of widths) expect(width).toBeLessThan(400)
  }
})

test("an authority window keeps the actions at its top while it scrolls, in one column, two, and low", async ({ page, api }) => {
  const ca = await createCA(api)
  for (const [w, h] of [[520, 600], [900, 600], [360, 360]]) {
    const win = await openWindow(page, '/cas', 'ca', [ca.id], { x: 20, y: 20, w, h })
    const side = win.getByTestId('ca-side')
    await expect(side.getByRole('heading', { name: 'Revocation' })).toBeVisible()
    const body = win.locator('.float-body')
    // The name stays with the actions where the window is tall enough, the actions alone in a low one
    const bar = side.locator(h < 440 ? '.ca-side-bar' : '.ca-side-top')
    const issue = side.getByRole('button', { name: 'Issue', exact: true })
    // Under the name before any scroll, then held at the body's top to the last section
    await expect(issue, `at ${w}`).toBeInViewport({ ratio: 1 })
    expect((await box(bar)).y + (await box(bar)).height, `at ${w}`).toBeLessThanOrEqual((await box(body)).y + (await box(body)).height)
    await body.evaluate((el) => { el.scrollTop = el.scrollHeight })
    expect(await body.evaluate((el) => el.scrollTop)).toBeGreaterThan(200)
    expect(Math.abs((await box(bar)).y - (await box(body)).y), `at ${w}`).toBeLessThanOrEqual(1)
    await expect(issue, `at ${w}, scrolled`).toBeInViewport({ ratio: 1 })
    if (h >= 440) await expect(side.locator('h2')).toBeInViewport({ ratio: 1 })
    await issue.click()
    await expect(page.locator('dialog[open]')).toBeVisible()
    await page.keyboard.press('Escape')
  }
})

test('an authority window of 770 px folds its facts on their column, no word cut (de)', async ({ page, api }) => {
  await language(page, 'de')
  const ca = await createCA(api)
  const win = await openWindow(page, '/cas', 'ca', [ca.id], { x: 20, y: 20, w: 770, h: 700 })
  const side = win.getByTestId('ca-side')
  await expect(side.locator('.kvg dl.kv').first()).toBeVisible()
  await page.evaluate(() => document.fonts.ready)
  expect(await brokenWords(side)).toEqual([])
  // A column under 410 px puts a row's action under its value, as a narrow panel does
  const rows = await side.locator('.kvg dl.kv > .row:has(> dd.act)').evaluateAll((els) => els.map((row) => {
    const v = row.querySelector(':scope > :is(dd.v, dd.absent)')!.getBoundingClientRect()
    const a = row.querySelector(':scope > dd.act')!.getBoundingClientRect()
    return [row.querySelector('dt')!.textContent, Math.round(a.top - v.bottom)]
  }))
  expect(rows.length).toBeGreaterThan(0)
  for (const [term, gap] of rows) expect(gap, `${term}: its action under its value`).toBeGreaterThanOrEqual(0)
})

test.describe('the Authorities page in a browser of 900 px', () => {
  test.use({ viewport: { width: 900, height: 900 } })

  test("shares the authority's sections between its two columns", async ({ page, api }) => {
    const ca = await createCA(api)
    await page.goto(`/cas?authority=${ca.id}`)
    const side = page.getByRole('main').locator('aside.ca-side')
    await expect(side.getByRole('heading', { name: 'Revocation' })).toBeVisible()
    const halves = await sectionHalves(side)
    expect(halves).toMatchObject({ total: 4, left: 2, right: 2 })
    expect(Math.abs(halves.tops[0]! - halves.tops[1]!)).toBeLessThanOrEqual(1)
  })
})

async function comparison(api, page) {
  const ca = await createCA(api)
  const tag = uid('fitcmp')
  const a = await issueCert(api, ca.id, { cn: `${tag}-a.example.com` })
  const b = await issueCert(api, ca.id, { cn: `${tag}-b.example.com` })
  await page.goto('/certificates')
  return [a.id, b.id]
}

test('a comparison 220 px high keeps a useful table, the summary scrolling away above it', async ({ page, api }) => {
  const ids = await comparison(api, page)
  for (const w of [360, 600]) {
    const win = await openWindow(page, '/certificates', 'compare', ids, { x: 40, y: 40, w, h: 220 })
    const scroll = win.locator('.compare-scroll')
    await expect(scroll.locator('tr[data-row="subject"]')).toBeAttached()
    expect((await box(scroll)).height, `table height at ${w}`).toBeGreaterThanOrEqual(120)
    // The body scrolls the summary away: the whole table then stands in the window
    const body = win.locator('.float-body')
    await body.evaluate((el) => { el.scrollTop = el.scrollHeight })
    const s = await box(scroll)
    const f = await box(body)
    expect(s.y).toBeGreaterThanOrEqual(f.y - 1)
    expect(s.y + s.height).toBeLessThanOrEqual(f.y + f.height + 1)
  }
})

// The places where each word of `el` goes to a new line (its letters' tops change)
const breaks = (el) => {
  const out: Array<[string, number]> = []
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
  for (let node = walker.nextNode() as Text | null; node; node = walker.nextNode() as Text | null) {
    for (const m of node.data.matchAll(/[\p{L}]+/gu)) {
      let top: number | null = null
      for (let i = 0; i < m[0].length; i += 1) {
        const range = document.createRange()
        range.setStart(node, m.index! + i)
        range.setEnd(node, m.index! + i + 1)
        // A letter's own box (a range at a line's start also reports the end of the line before)
        const t = Math.round(Math.max(...[...range.getClientRects()].filter((r) => r.width > 0).map((r) => r.top)))
        if (top !== null && t > top + 2) out.push([m[0], i])
        top = t
      }
    }
  }
  return out
}

for (const w of [360, 420]) {
  test(`a comparison of two certificates ${w} px wide fits without a sideways scroll, its labels broken at syllables (de)`, async ({ page, api }) => {
    await language(page, 'de')
    const ids = await comparison(api, page)
    const win = await openWindow(page, '/certificates', 'compare', ids, { x: 40, y: 40, w, h: 600 })
    const scroll = win.locator('.compare-scroll')
    await expect(scroll.locator('tr[data-row="subject"]')).toBeAttached()
    await page.evaluate(() => document.fonts.ready)
    const [client, full] = await scroll.evaluate((el) => [el.clientWidth, el.scrollWidth])
    expect(full).toBeLessThanOrEqual(client + 1)
    // Every label inside its cell; a long German one cut only between its syllables, as the hyphenation of "de" cuts it
    const labels = scroll.locator('tbody th')
    for (const over of await labels.evaluateAll((els) => els.map((el) => el.scrollWidth - el.clientWidth))) expect(over).toBeLessThanOrEqual(0)
    const syllables = { Schlüsselalgorithmus: [6, 9, 11, 13, 17], Schlüsselverwendungen: [6, 9, 12, 15, 18] }
    for (const row of ['key', 'usages']) {
      const cuts = await scroll.locator(`tr[data-row="${row}"] th`).evaluate(breaks)
      const long = cuts.filter(([word]) => word in syllables)
      expect(long.length, `${row} at ${w}: its long word on two lines`).toBeGreaterThan(0)
      for (const [word, at] of long) expect(syllables[word], `${word} cut after ${word.slice(0, at)}`).toContain(at)
    }
  })
}

test('a comparison of two certificates fits a phone without a sideways scroll (de)', async ({ page, api }) => {
  await language(page, 'de')
  const ca = await createCA(api)
  const tag = uid('phcmp')
  const certs = [await issueCert(api, ca.id, { cn: `${tag}-a.example.com` }), await issueCert(api, ca.id, { cn: `${tag}-b.example.com` })]
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(tag)
  for (const c of certs) await page.getByRole('checkbox', { name: new RegExp(c.common_name.replace(/\./g, '\\.')) }).check()
  await page.locator('.batchbar').getByRole('button', { name: /^Vergleich/ }).click()
  const scroll = page.getByTestId('compare-dialog').locator('.compare-scroll')
  await expect(scroll.locator('tr[data-row="subject"]')).toBeAttached()
  await page.evaluate(() => document.fonts.ready)
  const [client, full] = await scroll.evaluate((el) => [el.clientWidth, el.scrollWidth])
  expect(full, `scroll ${full} for ${client}`).toBeLessThanOrEqual(client + 1)
})

test('the radio of an export format keeps its size beside a long description', async ({ page, api }) => {
  const ca = await createCA(api)
  const cert = await issueCert(api, ca.id)
  await readAsPostQuantum(page, cert.id)
  const win = await openWindow(page, '/certificates', 'certificate', [cert.id], { x: 40, y: 40, w: 360, h: 600 })
  await win.locator(`[data-export="${cert.id}"]`).click()
  const dialog = page.getByTestId('export-dialog')
  await expect(dialog.locator('.format-option').first()).toBeVisible()
  await expect(dialog.locator('.format-option:has(input[value=pkcs12])')).toContainText('ML-DSA-87')
  const radios = await dialog.locator('.format-option > input[type=radio]').evaluateAll((els) => els.map((el) => {
    const r = el.getBoundingClientRect()
    return [(el as HTMLInputElement).value, Math.round(r.width * 10) / 10]
  }))
  for (const [format, width] of radios) expect(width, String(format)).toBeGreaterThanOrEqual(13)
})
