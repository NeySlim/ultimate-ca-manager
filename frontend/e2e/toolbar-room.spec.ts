import { readFileSync } from 'node:fs'
import { test, expect, createCA, issueCert } from './support/fixtures'
import type { Locator } from '@playwright/test'

// The filters whose choice is cut: the text, the padding and the arrow against the width drawn
const cutIn = (toolbar: Locator) => toolbar.evaluate((el) => {
  const ctx = document.createElement('canvas').getContext('2d')!
  return [...el.querySelectorAll('select')].filter((s) => {
    const cs = getComputedStyle(s)
    ctx.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`
    return ctx.measureText(s.options[s.selectedIndex]?.text || '').width > s.getBoundingClientRect().width - 37.5
  }).map((s) => `${s.options[s.selectedIndex].text}: ${Math.round(s.getBoundingClientRect().width)}`)
})
const SIZES = [[1440, 900], [1366, 768], [1280, 800]]

// The tools of a list beside the open panel: one line with the filters, never a button alone on a line
for (const lang of ['en', 'fr', 'de', 'es', 'it', 'pt', 'uk', 'ru', 'zh', 'ja']) {
  test(`each filter of a list shows its whole choice on a wide window, in ${lang}`, async ({ page, api }) => {
    const ca = await createCA(api)
    await issueCert(api, ca.id)
    await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lang)
    for (const path of ['/certificates', '/audit', '/templates', '/users']) {
      await page.goto(path)
      const toolbar = page.locator('.atl .page-content .toolbar:has(> .search)').first()
      await expect(toolbar).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      for (const [width, height] of SIZES) {
        await page.setViewportSize({ width, height })
        expect(await cutIn(toolbar), `${path} at ${width}`).toEqual([])
        const room = await toolbar.evaluate((el) => ({ over: el.scrollWidth - el.clientWidth, lines: el.clientHeight, search: el.querySelector('.search')!.getBoundingClientRect().width }))
        expect(room.over, `${path} at ${width}`).toBeLessThanOrEqual(1)
        expect(room.lines, `${path} at ${width}`).toBeLessThan(50)
        expect(room.search, `${path} at ${width}`).toBeGreaterThanOrEqual(170)
      }
    }
  })
}

for (const lang of ['en', 'fr', 'de']) {
  test(`no button of a toolbar stands alone on a line beside the panel, in ${lang}`, async ({ page, api }) => {
    // Eight pages at each size, opened one after the other on the shared instance
    test.slow()
    const ca = await createCA(api)
    const cert = await issueCert(api, ca.id)
    await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lang)
    for (const [width, height] of SIZES) {
      await page.setViewportSize({ width, height })
      for (const path of [`/certificates?item=${cert.id}`, `/cas?item=${ca.id}`, '/audit', '/logs', '/user-certificates', '/templates', '/crl-ocsp', '/users']) {
        await page.goto(path)
        const toolbar = page.locator('.atl .page-content .toolbar:has(> .search)').first()
        await expect(toolbar).toBeVisible()
        await page.evaluate(() => document.fonts.ready)
        if (path.startsWith('/certificates')) await expect(page.locator('.atl #app')).toHaveClass(/dock-right/)
        const lines = await toolbar.evaluate((el) => {
          const kids = [...el.children].filter((k) => k.getBoundingClientRect().width > 1 && !k.matches('.tools-divider'))
          const rows = new Map<number, string[]>()
          for (const k of kids) {
            const mid = Math.round((k.getBoundingClientRect().top + k.getBoundingClientRect().bottom) / 2 / 8)
            rows.set(mid, [...(rows.get(mid) || []), k.matches('button, .btn, .icon-btn') ? 'button' : 'field'])
          }
          return { rows: [...rows.values()], over: el.scrollWidth - el.clientWidth }
        })
        expect(lines.rows.filter((r) => r.every((k) => k === 'button')), `${path} at ${width}`).toEqual([])
        expect(lines.over, `${path} at ${width}`).toBeLessThanOrEqual(1)
        // Each filter shows its whole choice
        const cut = await cutIn(toolbar)
        expect(cut, `${path} at ${width}`).toEqual([])
        if (path.startsWith('/certificates')) {
          await expect(toolbar).toHaveClass(/folded/)
          expect(lines.rows.length, `${path} at ${width}`).toBeLessThanOrEqual(2)
          await toolbar.locator('[aria-haspopup="menu"]').click()
          await expect(page.getByRole('menu').locator('[data-action]')).toHaveCount(4)
          await page.keyboard.press('Escape')
        }
      }
    }
  })
}

for (const lang of ['en', 'fr', 'de', 'ru']) {
  test(`the certificates found: the search shows its words whole and the states hold on one line, in ${lang}`, async ({ page, api: _api }) => {
    const { response } = JSON.parse(readFileSync(new URL('../../contracts/api/discovery_list.json', import.meta.url), 'utf8'))
    await page.route((url) => url.pathname === '/api/v2/discovery', (route) => route.fulfill({ json: { data: response } }))
    await page.route('**/api/v2/discovery/stats', (route) => route.fulfill({ json: { data: { total: 17, managed: 13, unmanaged: 4, expiring_soon: 2, expired: 2, errors: 1 } } }))
    await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lang)
    await page.goto('/discovery?tab=discovered')
    await expect(page.locator('#found-more')).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    for (const [width, height] of [[1600, 1000], ...SIZES]) {
      await page.setViewportSize({ width, height })
      const drawn = await page.locator('#found-search').evaluate((input: HTMLInputElement) => {
        const ctx = document.createElement('canvas').getContext('2d')!
        const cs = getComputedStyle(input)
        ctx.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`
        const tops = [...document.querySelectorAll('.state-chips .state-chip')].map((c) => Math.round(c.getBoundingClientRect().top))
        return { cut: Math.ceil(ctx.measureText(input.placeholder).width) > input.clientWidth, lines: new Set(tops).size }
      })
      expect(drawn, `${width}`).toEqual({ cut: false, lines: 1 })
    }
  })
}

// The foot of a paged list beside the panel and on a phone: every word and button of it whole, inside the list
for (const lang of ['en', 'fr', 'de', 'es', 'it', 'pt', 'uk', 'ru', 'zh', 'ja']) {
  test(`the foot of a paged list cuts nothing, in ${lang}`, async ({ page, api }) => {
    test.slow()
    const cert = await issueCert(api, (await createCA(api)).id)
    await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lang)
    // The long range and page number of a large instance
    await page.route((url) => /^\/api\/v2\/(certificates|audit\/logs|csrs|users|templates|truststore|cas)$/.test(url.pathname), async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      const response = await route.fetch()
      const body = await response.json()
      if (body?.meta) body.meta = { ...body.meta, total: 123456, total_pages: 4939 }
      return route.fulfill({ response, json: body })
    })
    const cut: string[] = []
    let paged = 0
    for (const path of [`/certificates?item=${cert.id}`, '/audit', '/csrs', '/csrs?tab=history', '/users', '/templates', '/truststore', '/crl-ocsp', '/user-certificates']) {
      await page.setViewportSize({ width: 1240, height: 809 })
      await page.goto(path)
      const foot = page.locator('.atl .page-content .table-footer').first()
      await expect(page.locator('.atl .page-content tbody tr:not(.sk-row)').first()).toBeVisible()
      if (!await foot.count()) continue
      if (!path.includes('item=')) {
        const name = page.locator('.atl .page-content tbody button[data-open]').first()
        if (await name.count()) await name.click()
      }
      await page.evaluate(() => document.fonts.ready)
      for (const width of [1240, 1300, 390]) {
        await page.setViewportSize({ width, height: 809 })
        await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))))
        if (!await foot.count()) continue
        const m = await foot.evaluate((el) => {
          const f = el.getBoundingClientRect()
          const parts = [...el.querySelectorAll('button, select, input, span, label')].filter((p) => p.getBoundingClientRect().width > 0)
          return {
            next: !!el.querySelector('[data-page=next]'),
            out: parts.filter((p) => { const r = p.getBoundingClientRect(); return r.left < f.left - 1 || r.right > f.right + 1 || r.top < f.top - 1 || r.bottom > f.bottom + 1 }).map((p) => p.textContent || p.id || p.tagName),
            clipped: parts.filter((p) => !p.matches('input, select') && p.scrollWidth > p.clientWidth + 1 && getComputedStyle(p).display !== 'inline').map((p) => p.textContent),
            wrapped: [...el.querySelectorAll('.controls span, .controls .btn, .folded-note')].filter((p) => { const r = document.createRange(); r.selectNodeContents(p); return new Set([...r.getClientRects()].map((x) => Math.round(x.top / 4))).size > 1 }).map((p) => p.textContent),
            over: el.scrollWidth - el.clientWidth, edge: Math.round(f.right - el.parentElement!.getBoundingClientRect().right),
          }
        })
        if (m.next) paged += 1
        if (m.out.length || m.clipped.length || m.wrapped.length || m.over > 1 || m.edge > 1) cut.push(`${path} at ${width}: ${JSON.stringify(m)}`)
      }
    }
    expect(cut).toEqual([])
    expect(paged).toBeGreaterThan(9)
  })
}
