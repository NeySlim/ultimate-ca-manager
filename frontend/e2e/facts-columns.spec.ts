import { test, expect, createCA, issueCert, uid } from './support/fixtures'
import { panelOption } from './support/shell'

// Rows of facts (dl.kv) read in the column that holds them, in a certificate's window and an authority's window,
// across the widths where the overview has three, two and one columns: a term, its value and its action never
// overlap, a value keeps its words up to 8rem beside an action where calc-size() is known, a term breaks between its words, nothing scrolls sideways.

// A route still fetching when a test ends must not fail the run: every interception goes with its test
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: 'ignoreErrors' }) })

type Survey = { rows: number; overlap: string[]; overflow: string[]; broken: string[]; narrow: string[] }

// Runs in the page: every visible row of every dl.kv under `root`
function survey(root: Element): Survey {
  const out: Survey = { rows: 0, overlap: [], overflow: [], broken: [], narrow: [] }
  // A cell's ink: its box joined with the text it draws, which may spill out of it; text its own box clips (a URL
  // cut in its middle) is not drawn
  const clipped = (node: Node, top: Element) => {
    for (let el = node.parentElement; el && el !== top; el = el.parentElement) if (/hidden|clip/.test(getComputedStyle(el).overflowX)) return true
    return false
  }
  const ink = (el: Element) => {
    const a = el.getBoundingClientRect()
    const box = { left: a.left, right: a.right, top: a.top, bottom: a.bottom }
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (!node.textContent?.trim() || clipped(node, el)) continue
      const range = document.createRange()
      range.selectNodeContents(node)
      for (const r of range.getClientRects()) {
        if (!r.width) continue
        box.left = Math.min(box.left, r.left); box.right = Math.max(box.right, r.right)
        box.top = Math.min(box.top, r.top); box.bottom = Math.max(box.bottom, r.bottom)
      }
    }
    return box
  }
  const rows = [...root.querySelectorAll('dl.kv > .row')].filter((r) => (r as HTMLElement).offsetParent)
  for (const row of rows) {
    out.rows++
    const dt = row.querySelector(':scope > dt') as HTMLElement
    const name = (dt.textContent || '').trim()
    const value = row.querySelector(':scope > :is(dd.v, dd.absent)') as HTMLElement | null
    const act = row.querySelector(':scope > dd.act') as HTMLElement | null
    const cells = [dt, value, act].filter(Boolean) as HTMLElement[]
    for (let i = 0; i < cells.length; i++) {
      for (let j = i + 1; j < cells.length; j++) {
        const a = ink(cells[i]), b = ink(cells[j])
        const w = Math.min(a.right, b.right) - Math.max(a.left, b.left)
        const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)
        if (w > 1 && h > 1) out.overlap.push(`${name}: ${cells[i].tagName}.${cells[i].className} over ${cells[j].tagName}.${cells[j].className}`)
      }
    }
    if (value) {
      const v = value.getBoundingClientRect(), k = ink(value)
      // 4 px: the hanging space at the end of a line of preserved spaces (a comment)
      if (value.scrollWidth > value.clientWidth + 1 || k.right > v.right + 4 || k.left < v.left - 2) out.overflow.push(`${name}: ${Math.round(k.right - k.left)} in ${Math.round(v.width)}`)
      // A chip never spills out of its value, nor runs under its copy button
      for (const chip of value.querySelectorAll('.code-value')) {
        const c = chip.getBoundingClientRect(), t = ink(chip.querySelector('.val') as Element), cp = chip.querySelector('.cp')?.getBoundingClientRect()
        if (c.right > v.right + 1 || t.right > c.right + 1 || (cp && t.right > cp.left + 1)) out.overflow.push(`${name}: chip ${Math.round(t.right - t.left)} in ${Math.round(v.width)}`)
      }
      const comment = value.querySelector('.cert-comment')
      const column = row.closest('section') as HTMLElement
      if (comment && v.width < column.clientWidth * 0.5) out.narrow.push(`${name}: ${Math.round(v.width)} of ${column.clientWidth}`)
    }
    // A word (letters and digits) drawn on two lines, in a term or a value; technical values in their chips are left out
    for (const cell of [dt, value].filter(Boolean) as HTMLElement[]) {
      const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT)
      for (let node = walker.nextNode() as Text | null; node; node = walker.nextNode() as Text | null) {
        if (node.parentElement?.closest('.code-value, .mono, code')) continue
        for (const m of node.data.matchAll(/[\p{L}\p{N}]+/gu)) {
          const range = document.createRange()
          range.setStart(node, m.index!)
          range.setEnd(node, m.index! + m[0].length)
          const tops = new Set([...range.getClientRects()].filter((r) => r.width > 0).map((r) => Math.round(r.top)))
          if (tops.size > 1) out.broken.push(`${name}: ${m[0]}`)
        }
      }
    }
  }
  return out
}

function expectFit(s: Survey, where: string) {
  expect(s.rows, where).toBeGreaterThan(3)
  expect(s.overlap, `${where}: overlap`).toEqual([])
  expect(s.overflow, `${where}: overflow`).toEqual([])
  expect(s.broken, `${where}: word cut`).toEqual([])
  expect(s.narrow, `${where}: comment squeezed`).toEqual([])
}

const box = async (locator) => (await locator.boundingBox())!

// The language is chosen before the page loads, over the English the fixture sets
async function useLanguage(page, lang: string) {
  await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lang)
}

// The window to the top left corner, then its east edge dragged until it is `width` wide
async function placeAndResize(page, win, width: number) {
  const handle = win.locator('[data-action=float-move]')
  const h = await box(handle)
  await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2)
  await page.mouse.down()
  await page.mouse.move(h.x + h.width / 2 - (await box(win)).x + 8, h.y + h.height / 2 - (await box(win)).y + 8, { steps: 4 })
  await page.mouse.up()
  await expect.poll(async () => Math.round((await box(win)).width)).toBeGreaterThan(0)
  const edge = win.locator('.float-edge-e')
  const e = await box(edge)
  const r = await box(win)
  await page.mouse.move(e.x + e.width / 2, e.y + e.height / 2)
  await page.mouse.down()
  await page.mouse.move(e.x + e.width / 2 + width - r.width, e.y + e.height / 2, { steps: 4 })
  await page.mouse.up()
  await expect.poll(async () => Math.round((await box(win)).width)).toBe(width)
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))))
}

const COMMENT = 'Renewed by hand after the firewall incident of the spring; ask the network team before any revocation.\nSecond line of the note.'
const CERT_WIDTHS = [580, 590, 620, 700, 1000]

for (const lang of ['fr', 'de']) {
  for (const withComment of [false, true]) {
    test.describe(`a certificate's window in ${lang}, ${withComment ? 'with' : 'without'} a comment`, () => {
      test.use({ viewport: { width: 1440, height: 900 } })

      test('reads its facts in their column at every width', async ({ page, api }) => {
        const ca = await createCA(api)
        const cn = `${uid('cols')}.example.com`
        const cert = await issueCert(api, ca.id, { cn, san_dns: [cn, `www.${cn}`] })
        if (withComment) await api.patch(`/certificates/${cert.id}`, { comment: COMMENT })
        const full = await api.get(`/certificates/${cert.id}`)
        expect(full.caref).toMatch(/^[0-9a-f-]{36}$/)
        await useLanguage(page, lang)
        await page.goto('/certificates')
        await page.getByRole('main').getByRole('searchbox').fill(cn)
        await page.getByRole('main').getByRole('button', { name: cn, exact: true }).click()
        await expect(page.locator('#inspector [data-testid=certificate-overview]')).toBeVisible()
        await panelOption(page.locator('#inspector'), 'dock-detach')
        const win = page.getByRole('dialog', { name: cn })
        await expect(win.locator('[data-testid=certificate-overview]')).toBeVisible()
        if (withComment) await expect(win.locator('.cert-comment')).toContainText('firewall incident')
        await page.evaluate(() => document.fonts.ready)
        for (const width of CERT_WIDTHS) {
          await placeAndResize(page, win, width)
          const where = `${lang} ${width}px`
          expectFit(await win.locator('[data-testid=certificate-overview]').evaluate(survey), `${where} overview`)
          // The comment row: its action after the comment or the absence, never on it
          const comment = win.locator('[data-testid=certificate-overview] dl.kv > .row:has(> dd.act)')
          await expect(comment).toHaveCount(1)
        }
        // « More details » open: the references (UUIDs) wrap in their chips, the panel never scrolls sideways
        await win.locator('.detail-panel .advanced-toggle').press('Enter')
        await expect(win.locator('.advanced-panel dl.kv').first()).toBeVisible()
        for (const width of CERT_WIDTHS) {
          await placeAndResize(page, win, width)
          const where = `${lang} ${width}px`
          const s = await win.locator('.advanced-panel').evaluate(survey)
          expect(s.overflow, `${where} more details: overflow`).toEqual([])
          expect(s.overlap, `${where} more details: overlap`).toEqual([])
          const panel = win.locator('.detail-panel')
          expect(await panel.evaluate((el) => el.scrollWidth - el.clientWidth), `${where}: sideways scroll`).toBeLessThanOrEqual(1)
        }
      })
    })
  }
}

// 780 to 820: two columns of the window, each section folding by its own width
const CA_WIDTHS = [360, 430, 450, 480, 520, 580, 700, 780, 800, 820, 1000]

for (const lang of ['fr', 'de']) {
  test.describe(`an authority's window in ${lang}`, () => {
    test.use({ viewport: { width: 1440, height: 900 } })

    test('reads its facts in their column at every width', async ({ page, api }) => {
      const root = await createCA(api, { commonName: uid('Regional Infrastructure Authority') })
      const child = await createCA(api, { parentCAId: root.id, commonName: `${uid('Pew Pet Lan CA Intermediate')} CA` })
      await issueCert(api, root.id)
      // The authority holds its certificate only: the notice offers to import its key or take one from the HSM
      await page.route(`**/api/v2/cas/${root.id}`, async (route) => {
        if (route.request().method() !== 'GET') return route.fallback()
        const response = await route.fetch()
        const body = await response.json()
        body.data = { ...body.data, certificate_only: true, has_private_key: false }
        return route.fulfill({ response, json: body })
      })
      await useLanguage(page, lang)
      await page.goto(`/cas/${root.id}`)
      await page.getByTestId('ca-side').locator('[data-action=ca-detach]').click()
      const win = page.getByRole('dialog', { name: root.common_name })
      const side = win.getByTestId('ca-side')
      await expect(side.locator('.kvg dl.kv').first()).toBeVisible()
      await side.getByTestId('chain-usage').locator('.advanced-toggle').press('Enter')
      await expect(side.locator('[data-testid=chain-usage-block]').first()).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      for (const width of CA_WIDTHS) {
        await placeAndResize(page, win, width)
        const where = `${lang} ${width}px`
        expectFit(await side.evaluate(survey), where)
        expect(await win.locator('.float-body').evaluate((el) => el.scrollWidth - el.clientWidth), `${where}: sideways scroll`).toBeLessThanOrEqual(1)

        // A sub-authority's name on two lines starts at the left of its value, as the one-line names do
        const link = side.locator('.link-list .text-link', { hasText: child.common_name })
        const cell = side.locator('dl.kv > .row > dd.v', { has: page.locator('.link-list .text-link', { hasText: child.common_name }) })
        const l = await box(link), c = await box(cell)
        const text = await link.evaluate((el) => { const r = document.createRange(); r.selectNodeContents(el); return r.getClientRects()[0].left })
        expect(Math.round(text - c.x), `${where}: sub-authority link`).toBeLessThanOrEqual(1)
        expect(Math.round(l.x - c.x)).toBeLessThanOrEqual(1)

        // A count stands apart from the list under it
        for (const block of await side.locator('[data-testid=chain-usage-block] dd.v:has(> .counter + .link-list > li)').all()) {
          const counter = await box(block.locator('> .counter'))
          const list = await box(block.locator('> .link-list'))
          expect(list.y - (counter.y + counter.height), `${where}: count over its list`).toBeGreaterThanOrEqual(4)
        }

        // The two actions of the key notice read as two
        const notice = side.locator('p.notice', { has: page.locator('[data-action=ca-attach-hsm-key]') })
        const actions = notice.locator('button.text-link')
        await expect(actions).toHaveCount(2)
        const a = await box(actions.nth(0)), b = await box(actions.nth(1))
        const apart = b.y >= a.y + a.height - 1 || b.x - (a.x + a.width) >= 12
        expect(apart, `${where}: the notice's actions ${JSON.stringify([a, b])}`).toBe(true)
      }
    })
  })
}

// The CA page itself between 801 and 1000 px lays its side panel on two columns: each section folds by its own width
for (const width of [810, 840]) {
  test.describe(`the CA page in de at ${width} px`, () => {
    test.use({ viewport: { width, height: 1000 } })

    test('reads its facts in their column', async ({ page, api }) => {
      const root = await createCA(api, { commonName: uid('Regional Infrastructure Authority') })
      await useLanguage(page, 'de')
      await page.goto(`/cas/${root.id}`)
      const side = page.getByTestId('ca-side')
      await expect(side.locator('.kvg dl.kv').first()).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      expectFit(await side.evaluate(survey), `de ${width}px page`)
    })
  })
}

// A name with no break point (underscores) beside its Edit action: it folds in its column rather than widening the
// panel past its edge or running under the action, on the page (one column at 1440, two at 900) and in a window
for (const width of [1440, 900]) {
  test.describe(`a CA named without a break at ${width} px`, () => {
    test.use({ viewport: { width, height: 1000 } })

    test('keeps its name inside the panel, clear of its action', async ({ page, api }) => {
      const name = `Contoso_Corporate_Infrastructure_Issuing_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`
      const root = await createCA(api, { commonName: name })
      await page.goto(`/cas/${root.id}`)
      const side = page.getByTestId('ca-side')
      await expect(side.locator('dl.kv > .row:has(> dd.act) > dd.v', { hasText: name })).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      const check = async (where: string) => {
        expect(await side.evaluate((el) => el.scrollWidth - el.clientWidth), `${where}: sideways scroll`).toBeLessThanOrEqual(1)
        const s = await side.evaluate(survey)
        expect(s.overlap, `${where}: overlap`).toEqual([])
        expect(s.overflow, `${where}: overflow`).toEqual([])
      }
      await check(`${width}px page`)
      if (width !== 1440) return
      await side.locator('[data-action=ca-detach]').click()
      const win = page.getByRole('dialog', { name })
      const inner = win.getByTestId('ca-side')
      await expect(inner.locator('.kvg dl.kv').first()).toBeVisible()
      for (const w of [430, 520, 800]) {
        await placeAndResize(page, win, w)
        expect(await win.locator('.float-body').evaluate((el) => el.scrollWidth - el.clientWidth), `${w}px window: sideways scroll`).toBeLessThanOrEqual(1)
        const s = await inner.evaluate(survey)
        expect(s.overlap, `${w}px window: overlap`).toEqual([])
        expect(s.overflow, `${w}px window: overflow`).toEqual([])
      }
    })
  })
}

// An engine without calc-size() (Firefox, Safari): the declaration is dropped, the value keeps min-content, and the
// rules of @supports not (calc-size) apply. Replays that in Chromium on every same-origin sheet already loaded.
async function withoutCalcSize(page) {
  const fallbacks = await page.evaluate(() => {
    const kept: string[] = []
    const walk = (rules: CSSRuleList) => {
      for (const rule of rules) {
        if (rule instanceof CSSSupportsRule) {
          if (/^not\b/.test(rule.conditionText.trim()) && rule.conditionText.includes('calc-size')) kept.push(...[...rule.cssRules].map((r) => r.cssText))
          continue
        }
        if (rule instanceof CSSStyleRule && rule.style.minWidth.includes('calc-size')) rule.style.setProperty('min-width', 'min-content')
        if ('cssRules' in rule) walk((rule as CSSGroupingRule).cssRules)
      }
    }
    for (const sheet of document.styleSheets) {
      try { walk(sheet.cssRules) } catch { /* a sheet from another origin */ }
    }
    const style = document.createElement('style')
    style.textContent = kept.join('\n')
    document.head.append(style)
    return kept.length
  })
  expect(fallbacks, 'rules under @supports not (calc-size)').toBeGreaterThan(0)
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))))
}

// The same name where calc-size() is unknown: the action goes under the value, the name folds in the column's width
for (const lang of ['fr', 'de']) {
  for (const width of [1440, 900, 430]) {
    test.describe(`a CA named without a break, without calc-size, in ${lang} at ${width} px`, () => {
      test.use({ viewport: { width, height: 1000 } })

      test('keeps its name inside the panel, its action under it', async ({ page, api }) => {
        const name = `Contoso_Corporate_Infrastructure_Issuing_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`
        const root = await createCA(api, { commonName: name })
        await useLanguage(page, lang)
        await page.goto(`/cas/${root.id}`)
        const side = page.getByTestId('ca-side')
        const row = side.locator('dl.kv > .row:has(> dd.act)').filter({ has: page.locator('dd.v', { hasText: name }) })
        await expect(row).toBeVisible()
        await page.evaluate(() => document.fonts.ready)
        await withoutCalcSize(page)
        const check = async (where: string, panel) => {
          expect(await panel.evaluate((el) => el.scrollWidth - el.clientWidth), `${where}: sideways scroll`).toBeLessThanOrEqual(1)
          const s = await side.evaluate(survey)
          expect(s.overlap, `${where}: overlap`).toEqual([])
          expect(s.overflow, `${where}: overflow`).toEqual([])
          const v = await box(row.locator('> dd.v')), a = await box(row.locator('> dd.act'))
          expect(a.y, `${where}: the action under the name`).toBeGreaterThanOrEqual(v.y + v.height - 1)
        }
        await check(`${lang} ${width}px page`, side)
        if (width !== 1440) return
        await side.locator('[data-action=ca-detach]').click()
        const win = page.getByRole('dialog', { name })
        const inner = win.getByTestId('ca-side')
        await expect(inner.locator('.kvg dl.kv').first()).toBeVisible()
        await withoutCalcSize(page)
        for (const w of [430, 520, 800]) {
          await placeAndResize(page, win, w)
          expect(await win.locator('.float-body').evaluate((el) => el.scrollWidth - el.clientWidth), `${w}px window: sideways scroll`).toBeLessThanOrEqual(1)
          const s = await inner.evaluate(survey)
          expect(s.overlap, `${lang} ${w}px window: overlap`).toEqual([])
          expect(s.overflow, `${lang} ${w}px window: overflow`).toEqual([])
        }
      })
    })
  }
}

// A regression guard: a comment with a long unbroken run, beside Edit comment in a certificate's window. A comment's
// row is always `long` (value under its term, min-width 0), so the 8rem floor beside an action never applies to it.
const UNBROKEN = `https://intranet.example.com/wiki/certificats/pare-feu/salle-b/renouvellement_manuel_${'x'.repeat(60)}`

test.describe('an unbroken comment in a certificate window (regression guard)', () => {
  test.use({ viewport: { width: 1440, height: 900 } })

  test('stays in its column at every width', async ({ page, api }) => {
    const ca = await createCA(api)
    const cn = `${uid('unbroken')}.example.com`
    const cert = await issueCert(api, ca.id, { cn })
    await api.patch(`/certificates/${cert.id}`, { comment: UNBROKEN })
    await page.goto('/certificates')
    await page.getByRole('main').getByRole('searchbox').fill(cn)
    await page.getByRole('main').getByRole('button', { name: cn, exact: true }).click()
    await expect(page.locator('#inspector [data-testid=certificate-overview]')).toBeVisible()
    await panelOption(page.locator('#inspector'), 'dock-detach')
    const win = page.getByRole('dialog', { name: cn })
    await expect(win.locator('.cert-comment')).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    for (const width of CERT_WIDTHS) {
      await placeAndResize(page, win, width)
      const s = await win.locator('[data-testid=certificate-overview]').evaluate(survey)
      expect(s.overlap, `${width}px: overlap`).toEqual([])
      expect(s.overflow, `${width}px: overflow`).toEqual([])
      expect(await win.locator('.detail-panel').evaluate((el) => el.scrollWidth - el.clientWidth), `${width}px: sideways scroll`).toBeLessThanOrEqual(1)
    }
  })
})

// A comment of several lines, with an address, beside its action: it reads on the column's width, not in a strip
const HEAVY = 'Renouvelé à la main après la migration du pare-feu de la salle B ; ne pas révoquer avant le 15/03 (voir le ticket INFRA-20931). Contact : équipe réseau, astreinte 24/7.\nDeuxième ligne : https://intranet.example.com/wiki/certificats/pare-feu/salle-b/renouvellement-manuel-2026 puis la fin.'

test.describe('a long comment in German', () => {
  test.use({ viewport: { width: 1660, height: 900 } })

  test('takes the width of its column, in the dock and in a window', async ({ page, api }) => {
    const ca = await createCA(api)
    const cn = `${uid('heavy')}.example.com`
    const cert = await issueCert(api, ca.id, { cn })
    await api.patch(`/certificates/${cert.id}`, { comment: HEAVY })
    await useLanguage(page, 'de')
    await page.goto('/certificates')
    await page.getByRole('main').getByRole('searchbox').fill(cn)
    await page.getByRole('main').getByRole('button', { name: cn, exact: true }).click()
    const overview = page.locator('#inspector [data-testid=certificate-overview]')
    await expect(overview.locator('.cert-comment')).toContainText('INFRA-20931')
    await page.evaluate(() => document.fonts.ready)
    expectFit(await overview.evaluate(survey), 'de dock')
    await panelOption(page.locator('#inspector'), 'dock-detach')
    const win = page.getByRole('dialog', { name: cn })
    await expect(win.locator('.cert-comment')).toBeVisible()
    for (const width of [820, 1000, 1300]) {
      await placeAndResize(page, win, width)
      expectFit(await win.locator('[data-testid=certificate-overview]').evaluate(survey), `de ${width}px window`)
    }
  })
})

// A free value with no break in it (an e-mail address) beside its action, in the dock anchored at the right: it wraps
// in its panel rather than widening the rows past it
const EMAIL = 'pkiadministrators.team@corporateinfrastructure.example.com'
const ACCOUNT = { id: 990101, account_id: 'f1e2d3c4b5a6978877665544', contact: [`mailto:${EMAIL}`], status: 'valid', orders_count: 0, key_type: 'EC-P256', created_at: '2026-11-01T00:00:00Z', terms_of_service_agreed: true }

test.describe('an ACME account in the dock at the right', () => {
  test.use({ viewport: { width: 1440, height: 900 } })

  // `api` signs the page in
  test('wraps a long contact beside its action', async ({ page, api }) => {
    expect(api).toBeTruthy()
    const inspector = { position: 'right', height: 420, width: 360 }
    await page.route('**/api/v2/**', async (route) => {
      const request = route.request()
      const url = new URL(request.url())
      if (url.pathname === '/api/v2/account/preferences' || url.pathname === '/api/v2/auth/verify') {
        if (request.method() !== 'GET') return route.fulfill({ status: 200, contentType: 'application/json', body: '{"data":{}}' })
        const response = await route.fetch()
        const body = await response.json()
        if (url.pathname.endsWith('/preferences')) body.data = { ...(body.data || {}), inspector }
        else if (body?.data) body.data.preferences = { ...(body.data.preferences || {}), inspector }
        return route.fulfill({ response, json: body })
      }
      if (request.method() !== 'GET') return route.continue()
      const json = (data: unknown) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(data) })
      if (url.pathname === '/api/v2/acme/accounts') return json({ data: [ACCOUNT], meta: { total: 1, page: 1, per_page: 100 } })
      if (/^\/api\/v2\/acme\/accounts\/[^/]+\/(orders|challenges)$/.test(url.pathname)) return json({ data: [] })
      if (/^\/api\/v2\/acme\/accounts\/[^/]+$/.test(url.pathname)) return json({ data: ACCOUNT })
      return route.continue()
    })
    await page.goto('/acme')
    await page.locator('.atl button[data-open]:visible').first().click()
    await expect(page.locator('.atl #app')).toHaveClass(/dock-right/)
    const dock = page.locator('#inspector')
    await expect(dock.locator('#acme-edit-email')).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    for (const dl of await dock.locator('dl.kv').all()) {
      expect(await dl.evaluate((el) => el.scrollWidth - el.clientWidth), 'a row of facts wider than its panel').toBeLessThanOrEqual(1)
    }
    const s = await dock.evaluate(survey)
    expect(s.overlap, 'overlap').toEqual([])
    expect(s.overflow, 'overflow').toEqual([])
  })
})

// A revealed SCEP challenge (a token with no break) beside Hide and Copy, in the dock at the right: it wraps in its panel
const TOKEN = 'Q2hhbGxlbmdlVG9rZW5XaXRoTm9CcmVha0luSXQ'.repeat(3)

test.describe('a SCEP challenge in the dock at the right', () => {
  test.use({ viewport: { width: 1440, height: 900 } })

  test('wraps the revealed challenge beside its actions', async ({ page, api }) => {
    const ca = await createCA(api)
    const inspector = { position: 'right', height: 420, width: 360 }
    await page.route('**/api/v2/**', async (route) => {
      const request = route.request()
      const url = new URL(request.url())
      if (url.pathname === '/api/v2/account/preferences' || url.pathname === '/api/v2/auth/verify') {
        if (request.method() !== 'GET') return route.fulfill({ status: 200, contentType: 'application/json', body: '{"data":{}}' })
        const response = await route.fetch()
        const body = await response.json()
        if (url.pathname.endsWith('/preferences')) body.data = { ...(body.data || {}), inspector }
        else if (body?.data) body.data.preferences = { ...(body.data.preferences || {}), inspector }
        return route.fulfill({ response, json: body })
      }
      const json = (data: unknown) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(data) })
      if (request.method() === 'GET' && url.pathname === '/api/v2/scep/challenges') {
        return json({ data: [{ ca_id: ca.id, configured: true, expired: false, generated_at: null, expires_at: null }] })
      }
      if (request.method() === 'GET' && url.pathname === `/api/v2/scep/challenge/${ca.id}`) return json({ data: { ca_id: ca.id, challenge: TOKEN } })
      return route.continue()
    })
    // The challenge of the CA the default address serves
    await page.route((url) => url.pathname === '/api/v2/scep/config', async (route) => {
      if (route.request().method() !== 'GET') return route.continue()
      const response = await route.fetch()
      const body = await response.json()
      body.data = { ...(body.data || {}), enabled: true, ca_id: ca.id, ca_name: ca.common_name }
      return route.fulfill({ response, json: body })
    })
    await page.goto('/scep-config?item=default')
    await expect(page.locator('.atl #app')).toHaveClass(/dock-right/)
    const dock = page.locator('#inspector')
    await dock.locator('#scep-ca-show').click()
    await expect(dock.locator('#scep-ca-hide')).toBeVisible()
    await expect(dock.locator('.code-value', { hasText: TOKEN.slice(0, 20) })).toContainText(TOKEN.slice(0, 20))
    await page.evaluate(() => document.fonts.ready)
    for (const dl of await dock.locator('dl.kv').all()) {
      expect(await dl.evaluate((el) => el.scrollWidth - el.clientWidth), 'a row of facts wider than its panel').toBeLessThanOrEqual(1)
    }
    const s = await dock.evaluate(survey)
    expect(s.overlap, 'overlap').toEqual([])
    expect(s.overflow, 'overflow').toEqual([])
  })
})
