import { test, expect, createCA, seedOnce, uid } from './support/fixtures'
import { PALETTES, usePalette, expectPalette } from './support/themes'

// Real geometry of the Authorities page, as the Atelier mockup draws it (its style.css, copied): jsdom measures nothing
type Box = { x: number; y: number; width: number; height: number }
const box = async (locator): Promise<Box> => {
  const b = await locator.boundingBox()
  expect(b).not.toBeNull()
  return b as Box
}
const css = (locator, prop: string) => locator.evaluate((el, p) => getComputedStyle(el).getPropertyValue(p), prop)

test.describe('desktop', () => {
  test.use({ viewport: { width: 1600, height: 1000 } })

  test('the hierarchy and the side panel keep the mockup\'s columns and cards', async ({ page, api }) => {
    const root = await createCA(api)
    await createCA(api, { parentCAId: root.id })
    await page.goto(`/cas?authority=${root.id}`)
    const main = page.getByRole('main')
    const side = main.locator('aside.ca-side')
    await expect(side).toBeVisible()

    // ca-layout: the tree takes the room left, a 330 px panel at 22 px from it
    const tree = await box(main.locator('.ca-tree-panel'))
    const panel = await box(side)
    expect(Math.round(panel.width)).toBe(330)
    expect(Math.round(panel.x - (tree.x + tree.width))).toBe(22)
    expect(Math.round(panel.y)).toBe(Math.round(tree.y))
    // A node is a 244 px card; its sub-authorities sit 44 px further right
    const card = await box(main.locator(`[data-ca="${root.id}"]`))
    expect(Math.round(card.width)).toBe(244)
    expect(await css(main.locator(`[data-ca="${root.id}"]`), 'border-top-left-radius')).toBe('5px')
    expect(await css(side.locator('h2'), 'font-size')).toBe('18px')
    // The actions, of at least 36 px, on one line right under the name
    const bar = await box(side.locator('.ca-side-bar'))
    const issue = await box(side.getByRole('button', { name: 'Issue', exact: true }))
    const more = await box(side.getByRole('button', { name: 'Other actions' }))
    expect(issue.height).toBeGreaterThanOrEqual(36)
    expect(Math.round(issue.y)).toBe(Math.round(more.y))
    expect(bar.y + bar.height).toBeLessThan(panel.y + 200)
  })
})

// 1440 px with the menu whole, then with the vertical scrollbar of a long page taken off: the third level was cut by 46 px
for (const width of [1440, 1425]) {
  test(`three levels of authorities fit the panel at ${width} px, their connectors joined`, async ({ page, api }) => {
    const root = await createCA(api, { commonName: uid('Atlantique Energie Root CA') })
    const policy = await createCA(api, { commonName: uid('Atlantique Energie Policy CA'), parentCAId: root.id })
    const issuing = await createCA(api, { commonName: uid('Atlantique Energie TLS Issuing CA'), parentCAId: policy.id })
    await page.setViewportSize({ width, height: 900 })
    await page.goto(`/cas?authority=${issuing.id}`)
    const cards = [root, policy, issuing].map((ca) => page.locator(`#ca-tree [data-ca="${ca.id}"]`))
    await expect(cards[2]).toBeVisible()
    const scroll = page.locator('#ca-tree-scroll')
    expect(await scroll.evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0)
    const frame = await box(scroll)
    const [first, second, third] = await Promise.all(cards.map(box))
    expect(third.x + third.width).toBeLessThanOrEqual(frame.x + frame.width - 21)
    for (const card of [first, second, third]) expect(card.width).toBeGreaterThanOrEqual(232)
    // The two halves of a connector meet: together they are the gap between the cards
    const halves = await page.evaluate((id) => {
      const node = document.querySelector(`[data-ca="${id}"]`)!.parentElement!
      return [parseFloat(getComputedStyle(node.parentElement!, '::before').width), parseFloat(getComputedStyle(node, '::before').width), -parseFloat(getComputedStyle(node, '::before').left)]
    }, issuing.id)
    expect(halves[0] + halves[1]).toBeCloseTo(third.x - second.x - second.width, 0)
    expect(halves[2]).toBeCloseTo(halves[1], 1)
  })
}

// An authority offline, one awaiting its certificate, one that issues: the three bars
const PASSWORD = 'Offline-Pass-2026-xZ!'
const states = (api) => seedOnce('cas-layout-states', async () => {
  const root = await createCA(api)
  const offline = await createCA(api)
  await api.post(`/cas/${offline.id}/offline`, { password: PASSWORD, mode: 'password_protected' })
  const pending = await api.post('/cas', { type: 'external', commonName: `awaiting-${Date.now()}`, keyAlgo: 'RSA', keySize: 2048 })
  return { root: root.id, offline: offline.id, pending: pending.id }
})
// The panel or the page, whichever scrolls it, taken to its end
const scrollToEnd = (side) => side.evaluate((el) => {
  for (let e = el; e; e = e.parentElement) if (e.scrollHeight > e.clientHeight + 1) e.scrollTop = e.scrollHeight
})
// The element drawn in the middle of `locator` is `locator`, or in it
const onTop = (locator) => locator.evaluate((el) => {
  const r = el.getBoundingClientRect()
  return el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))
})

test.describe('the action bar', () => {
  test.use({ viewport: { width: 1440, height: 900 } })

  test('restores an offline authority in two clicks, with no scroll', async ({ page, api }) => {
    const ca = await createCA(api)
    await api.post(`/cas/${ca.id}/offline`, { password: PASSWORD, mode: 'password_protected' })
    await page.goto(`/cas?authority=${ca.id}`)
    const side = page.getByRole('main').locator('aside.ca-side')
    const restore = side.getByRole('button', { name: 'Restore CA' })
    await expect(restore).toBeInViewport({ ratio: 1 })
    await expect(side.getByRole('button', { name: 'Issue', exact: true })).toHaveCount(0)
    await restore.click()
    const dialog = page.getByRole('dialog')
    await dialog.locator('input[type="password"]').fill(PASSWORD)
    await dialog.getByRole('button', { name: /^Restore/ }).click()
    // Back in service: the main action is Issue again
    await expect(side.getByRole('button', { name: 'Issue', exact: true })).toBeVisible()
    await expect(restore).toHaveCount(0)
  })

  for (const [family, mode] of PALETTES) {
    test(`stays under the name when the panel scrolls, on an opaque ground (${family} ${mode})`, async ({ page, api }) => {
      const { offline } = await states(api)
      await usePalette(page, family, mode)
      await page.goto(`/cas?authority=${offline}`)
      await expectPalette(page, family, mode)
      const side = page.getByRole('main').locator('aside.ca-side')
      await expect(side.getByRole('heading', { name: 'Revocation' })).toBeVisible()
      const panel = await box(side)
      await scrollToEnd(side)
      expect(await side.evaluate((el) => el.scrollTop)).toBeGreaterThan(300)
      for (const shown of [side.locator('h2'), side.getByRole('button', { name: 'Restore CA' }), side.getByRole('button', { name: 'Other actions' })]) {
        const b = await box(shown)
        expect(b.y).toBeGreaterThanOrEqual(panel.y)
        expect(b.y + b.height).toBeLessThan(panel.y + 200)
        expect(await onTop(shown)).toBe(true)
      }
      // Held at the panel's very top: no fact shows above the name
      expect(Math.abs((await box(side.locator('.ca-side-top'))).y - panel.y)).toBeLessThanOrEqual(2)
      const ground = await css(side.locator('.ca-side-top'), 'background-color')
      expect(ground).toMatch(/^rgb\(/)
    })
  }
})

test.describe('the action bar on a low screen', () => {
  test.use({ viewport: { width: 1366, height: 640 } })

  test('stays alone at the top of the panel, the name scrolling away', async ({ page, api }) => {
    const { offline } = await states(api)
    await page.goto(`/cas?authority=${offline}`)
    const side = page.getByRole('main').locator('aside.ca-side')
    await expect(side.getByRole('heading', { name: 'Revocation' })).toBeVisible()
    await scrollToEnd(side)
    expect(Math.abs((await box(side.locator('.ca-side-bar'))).y - (await box(side)).y)).toBeLessThanOrEqual(2)
    expect(await onTop(side.getByRole('button', { name: 'Restore CA' }))).toBe(true)
  })
})

test.describe('the action bar in a panel of 290 px', () => {
  test.use({ viewport: { width: 1240, height: 900 } })

  for (const lng of ['en', 'fr', 'de', 'es', 'it', 'pt', 'uk', 'ru', 'zh', 'ja']) {
    test(`cuts no label and overflows nothing (${lng})`, async ({ page, api }) => {
      const ids = await states(api)
      await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lng)
      for (const id of [ids.offline, ids.pending, ids.root]) {
        await page.goto(`/cas?authority=${id}`)
        const side = page.getByRole('main').locator('aside.ca-side')
        await expect(side.locator('.ca-side-bar .btn').first()).toBeVisible()
        await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${lng}`))
        await page.evaluate(() => document.fonts.ready)
        expect(Math.round((await box(side)).width)).toBe(290)
        const m = await side.locator('.ca-side-bar').evaluate((bar) => {
          const b = bar.getBoundingClientRect()
          const buttons = [...bar.querySelectorAll('button')].map((el) => ({ el, r: el.getBoundingClientRect() }))
          return {
            cut: buttons.filter(({ el }) => el.scrollWidth > el.clientWidth + 1).map(({ el }) => el.textContent),
            out: buttons.filter(({ r }) => r.left < b.left - 0.5 || r.right > b.right + 0.5).map(({ el }) => el.textContent),
            lines: new Set(buttons.map(({ r }) => Math.round(r.top))).size,
            // Each line ends at the bar's edge: no button left alone on a ragged one, « ⋯ » beside a button
            ends: [...new Set(buttons.map(({ r }) => Math.round(r.top)))].map((top) => {
              const line = buttons.filter(({ r }) => Math.round(r.top) === top)
              return { gap: Math.round(b.right - Math.max(...line.map(({ r }) => r.right))), alone: line.length === 1 && !line[0].el.textContent }
            }),
          }
        })
        expect([m.cut, m.out], `${lng} ${id}`).toEqual([[], []])
        expect(m.lines, `${lng} ${id}`).toBeLessThanOrEqual(2)
        for (const end of m.ends) expect(end, `${lng} ${id}`).toEqual({ gap: 0, alone: false })
      }
    })
  }
})

test.describe('the keyboard in the panel', () => {
  for (const [width, height, lng] of [[1240, 900, 'ru'], [1440, 900, 'de'], [900, 650, 'fr']] as const) {
    test(`never focuses a control behind the name and its actions (${width} x ${height}, ${lng})`, async ({ page, api }) => {
      await page.setViewportSize({ width, height })
      const ca = await api.post('/cas', { type: 'root', commonName: `Northern Gateway Regional Issuing Authority ${Date.now()}`,
        organization: 'Northern Gateway Shared Services and Infrastructure Holding', country: 'FR', keyAlgo: 'RSA', keySize: 2048, validityYears: 5 })
      await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lng)
      await page.goto(`/cas?authority=${ca.id}`)
      const side = page.getByRole('main').locator('aside.ca-side')
      await expect(side.locator('.ca-side-bar .btn').first()).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      // The header takes the panel's width: its detach button at the far end
      const [panel, head] = [await box(side), await box(side.locator('.ca-side-head'))]
      expect(panel.width - head.width).toBeLessThanOrEqual(44)
      await side.locator(':is(a, button):visible').last().focus()
      let seen = 0
      for (let i = 0; i < 40; i++) {
        const at = await page.evaluate(() => {
          const el = document.activeElement as HTMLElement
          const panel = el.closest('aside.ca-side')
          if (!panel || el.closest('.ca-side-top')) return null
          const top = [...panel.querySelectorAll('.ca-side-top, .ca-side-bar')].find((e) => getComputedStyle(e).position === 'sticky')!
          return { name: el.textContent || el.getAttribute('aria-label'), under: Math.round(top.getBoundingClientRect().bottom - el.getBoundingClientRect().top) }
        })
        if (!at) break
        seen += 1
        expect(at.under, at.name!).toBeLessThanOrEqual(0)
        await page.keyboard.press('Shift+Tab')
      }
      expect(seen).toBeGreaterThan(8)
    })
  }
})

test.describe('phone', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('the panel goes under the tree, the cards take the width, nothing overflows', async ({ page, api }) => {
    const root = await createCA(api)
    await page.goto(`/cas?authority=${root.id}`)
    const main = page.getByRole('main')
    const side = main.locator('aside.ca-side')
    await expect(side).toBeVisible()
    const tree = await box(main.locator('.ca-tree-panel'))
    const panel = await box(side)
    expect(panel.y).toBeGreaterThan(tree.y + tree.height - 1)
    expect(Math.round(panel.width)).toBe(Math.round(tree.width))
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
    // The head's hidden buttons stay one tap away under « ⋯ »
    await main.locator('.page-head [aria-haspopup=menu]').click()
    await expect(page.getByTestId('action-menu').getByRole('menuitem', { name: 'Import' })).toBeVisible()
  })
})

test.describe('the action bar where the page scrolls', () => {
  for (const [width, height] of [[390, 844], [900, 900], [844, 390]]) {
    test.describe(`${width} x ${height}`, () => {
      test.use({ viewport: { width, height } })

      test('stays in view and leaves four fifths of a phone to the facts', async ({ page, api }) => {
        const { offline } = await states(api)
        await page.goto(`/cas?authority=${offline}`)
        const side = page.getByRole('main').locator('aside.ca-side')
        const restore = side.getByRole('button', { name: 'Restore CA' })
        await side.getByRole('heading', { name: 'Revocation' }).evaluate((el) => el.scrollIntoView({ block: 'center' }))
        await expect(restore).toBeInViewport({ ratio: 1 })
        expect(await onTop(restore)).toBe(true)
        const stuck = side.locator(width === 900 ? '.ca-side-top' : '.ca-side-bar')
        expect((await box(stuck)).height).toBeLessThanOrEqual(height / 5)
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
      })
    })
  }
})

test.describe('a phone of 360 px', () => {
  test.use({ viewport: { width: 360, height: 800 } })

  test('the side panel cuts no word, keeps the actions out of the values, folds its help', async ({ page, api }) => {
    const root = await createCA(api)
    await page.goto(`/cas?authority=${root.id}`)
    const side = page.getByRole('main').locator('aside.ca-side')
    await expect(side.locator('.kvg dl.kv').first()).toBeVisible()
    // Every word of a term or a value on one line (a technical value in its chip wraps after its separators)
    const cut = await side.evaluate((aside) => {
      const out: string[] = []
      const cells = [...aside.querySelectorAll('.kvg dl.kv > .row > :is(dt, dd.v, dd.absent)')]
      for (const cell of cells) {
        const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT)
        for (let node = walker.nextNode(); node; node = walker.nextNode()) {
          if ((node.parentElement as Element).closest('.code-value')) continue
          const text = node.textContent || ''
          for (const m of text.matchAll(/\S+/g)) {
            const range = document.createRange()
            range.setStart(node, m.index!)
            range.setEnd(node, m.index! + m[0].length)
            const tops = new Set([...range.getClientRects()].filter((r) => r.width > 0).map((r) => Math.round(r.top)))
            if (tops.size > 1) out.push(m[0])
          }
        }
      }
      return out
    })
    expect(cut).toEqual([])
    // A URL cut in its middle holds on one line until it is opened
    const urls = side.locator('.code-value > .val.mid:not(.open)')
    expect(await urls.count()).toBeGreaterThan(0)
    const lines = await urls.evaluateAll((els) => els.map((el) => {
      // Lines = text rectangles whose tops differ by more than a few pixels
      const tops: number[] = []
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const range = document.createRange()
        range.selectNodeContents(node)
        for (const r of range.getClientRects()) if (r.width > 0 && !tops.some((t) => Math.abs(t - r.top) < 4)) tops.push(r.top)
      }
      return tops.length
    }))
    expect(lines).toEqual(lines.map(() => 1))
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
    // The CA's signature is named by its hash, as a certificate's is
    await expect(side.locator('.row', { has: page.locator('dt', { hasText: /^Signature$/ }) }).locator('dd.v')).toHaveText(/^SHA-(256|384|512)$/)
    // The actions sit apart from the values
    await expect(side.locator('.kvg dd.v button[data-write]')).toHaveCount(0)
    await expect(side.locator('.kvg dd.act button[data-write]').first()).toBeVisible()
    // The help of « Unique subject » folded behind its button, unfolded on the whole width of the block
    const tip = side.getByRole('button', { name: 'Help: Unique subject' })
    await expect(tip).toHaveAttribute('aria-expanded', 'false')
    const helpId = await tip.getAttribute('aria-controls')
    const help = side.locator(`[id="${helpId}"]`)
    await expect(help).toBeHidden()
    await tip.click()
    await expect(help).toBeVisible()
    const block = (await side.locator('.kvg dl.kv').filter({ has: page.locator(`[id="${helpId}"]`) }).boundingBox())!
    const h = (await help.boundingBox())!
    expect(Math.abs(h.x - block.x)).toBeLessThanOrEqual(1)
  })
})

test.describe('the folded details of an authority', () => {
  test.use({ viewport: { width: 1600, height: 1000 } })

  test('are typed rows: a fingerprint copied whole, a key identifier in its chip, its OID under it', async ({ page, api }) => {
    const root = await createCA(api)
    const full = await api.get(`/cas/${root.id}`)
    expect(full.thumbprint_sha256).toMatch(/^([0-9A-F]{2}:){31}[0-9A-F]{2}$/)
    await page.goto(`/cas?authority=${root.id}`)
    const side = page.getByRole('main').locator('aside.ca-side')
    await expect(side.locator('.kvg dl.kv').first()).toBeVisible()
    await page.evaluate(() => {
      const copied: string[] = []
      ;(window as any).__copied = copied
      navigator.clipboard.writeText = (text: string) => { copied.push(text); return Promise.resolve() }
    })
    // By the keyboard: a toast of another test's activity may cover the bottom of the panel
    for (const id of ['ca-extensions', 'ca-fingerprints', 'ca-metadata']) await side.getByTestId(id).locator('.advanced-toggle').press('Enter')
    await expect(side.getByTestId('ca-metadata').locator('dl.kv')).toBeVisible()
    await expect(side.locator('dl.props')).toHaveCount(0)
    const row = (fold: string, label: RegExp) => side.getByTestId(fold).locator('.row', { has: page.locator('dt', { hasText: label }) })
    const digest = row('ca-fingerprints', /^SHA-256$/)
    await expect(digest.locator('.val.hex > .line')).toHaveCount(4)
    await digest.getByRole('button', { name: 'Copy SHA-256' }).press('Enter')
    await expect.poll(() => page.evaluate(() => (window as any).__copied)).toEqual([full.thumbprint_sha256])
    const ski = row('ca-extensions', /^Subject Key Identifier$/)
    await expect(ski.locator('dd.v .code-value.hex')).toBeVisible()
    await expect(ski.locator('dd.v > .sub')).toHaveText('2.5.29.14')
    // No button of the panel sits in a value outside a chip
    await expect(side.locator('dl.kv dd.v button:not(.cp):not(.text-link)')).toHaveCount(0)
  })
})
