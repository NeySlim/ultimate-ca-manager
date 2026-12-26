import { test, expect, uid } from './support/fixtures'
import { PALETTES, usePalette, expectPalette } from './support/themes'

// The product's dialogs drawn as the mockup's modal(): a native dialog, its widths, focus in and back
type Box = { x: number; y: number; width: number; height: number }
const box = async (locator): Promise<Box> => {
  const b = await locator.boundingBox()
  expect(b).not.toBeNull()
  return b as Box
}

test.describe('desktop', () => {
  test.use({ viewport: { width: 1600, height: 1000 } })

  test('a form dialog is the wide modal, its first field focused, the opener focused again on Escape', async ({ page, api }) => {
    await page.goto('/csrs')
    const open = page.locator('#csr-generate')
    await open.focus()
    await open.click()
    const dialog = page.getByRole('dialog', { name: 'Generate CSR' })
    await expect(dialog).toBeVisible()
    expect(await dialog.evaluate((el) => el.tagName)).toBe('DIALOG')
    expect(Math.round((await box(dialog)).width)).toBe(920)
    const cn = dialog.getByLabel(/^Common name/)
    await expect(cn).toBeFocused()
    expect(Math.round((await box(cn)).height)).toBe(36)
    await page.keyboard.press('Escape')
    await expect(dialog).toBeHidden()
    await expect(open).toBeFocused()
  })

  test('a confirmation is the narrow modal, the warning notice first and Cancel focused', async ({ page, api }) => {
    const cn = `${uid('ask')}.example.com`
    await api.post('/csrs', { cn, key_type: 'RSA 2048' })
    await page.goto('/csrs')
    await page.getByRole('main').getByRole('row').filter({ hasText: cn }).locator('.entity-name').click()
    const panel = page.locator('#inspector')
    await expect(panel.getByText(cn).first()).toBeVisible()
    await panel.getByRole('button', { name: /^Other actions for/ }).click()
    await page.getByTestId('action-menu').getByRole('menuitem', { name: 'Delete', exact: true }).click()
    const ask = page.getByRole('dialog', { name: `Delete “${cn}”?` })
    await expect(ask).toBeVisible()
    expect(Math.round((await box(ask)).width)).toBe(520)
    await expect(ask.locator('.notice.warn')).toBeVisible()
    await expect(ask.getByRole('button', { name: 'Cancel' })).toBeFocused()
    await ask.getByRole('button', { name: 'Cancel' }).click()
    await expect(ask).toBeHidden()
  })
})

// A dialog's helps and notices read on 64 ch (about 75 characters) of their own font at most, in the wide dialogs too
const DIALOGS: [string, string][] = [['/templates', '#template-new'], ['/policies', '#policy-new'], ['/cas', '[data-action=create-ca]'],
  ['/ssh/cas', '#ssh-ca-new'], ['/hsm', '#hsm-new'], ['/certificates', '[data-action=issue]'], ['/ssh/certificates', '#ssh-cert-new'], ['/rbac', '#rbac-new']]
for (const width of [1280, 1920]) {
  test(`at ${width}px the helps and notices of the form dialogs stop at 64ch`, async ({ page, api: _api }) => {
    test.setTimeout(120_000)
    await page.setViewportSize({ width, height: 1200 })
    let measured = 0
    for (const [path, opener] of DIALOGS) {
      await page.goto(path)
      await page.locator(opener).first().click()
      const dialog = page.locator('dialog[open]').last()
      await expect(dialog, path).toBeVisible()
      // the folded parts hold helps too
      const folded = dialog.locator('.advanced-toggle[aria-expanded=false]')
      // The dialog redraws while its parts unfold: a click that misses is played again
      await expect(async () => {
        while (await folded.count()) await folded.first().click({ timeout: 2_000 })
      }).toPass({ timeout: 30_000 })
      const m = await dialog.evaluate((d) => {
        const over: string[] = []
        let count = 0, widest = 0
        for (const el of d.querySelectorAll('small, p.small, p.muted, p.group-hint, .modal-head p, .notice > span')) {
          if (getComputedStyle(el).display === 'inline' || !(el as HTMLElement).offsetParent) continue
          const probe = document.createElement('span')
          probe.style.cssText = 'position:absolute;visibility:hidden;width:64ch'
          el.appendChild(probe)
          const limit = probe.getBoundingClientRect().width
          probe.remove()
          const w = el.getBoundingClientRect().width
          count += 1
          widest = Math.max(widest, w / limit)
          if (w > limit + 1) over.push(`${el.textContent?.slice(0, 40)}: ${Math.round(w)} > ${Math.round(limit)}`)
        }
        return { over, count, widest, width: d.getBoundingClientRect().width }
      })
      expect(m.over, path).toEqual([])
      measured += m.count
    }
    expect(measured).toBeGreaterThan(30)
  })
}

// A form dialog taller than the window keeps its actions in view at its foot, whichever dialog it is
for (const [width, height] of [[1600, 900], [390, 844]]) {
  test(`at ${width}x${height} the actions of a long form dialog stay in view`, async ({ page, api: _api }) => {
    test.setTimeout(120_000)
    await page.setViewportSize({ width, height })
    let long = 0
    for (const [path, opener] of DIALOGS) {
      await page.goto(path)
      await page.locator(opener).first().click()
      const dialog = page.locator('dialog[open]').last()
      await expect(dialog, path).toBeVisible()
      const m = await dialog.evaluate((d) => {
        const actions = [...d.querySelectorAll('.modal-actions')].filter((a) => (a as HTMLElement).offsetParent).pop()
        if (!actions) return null
        const a = actions.getBoundingClientRect()
        const b = d.getBoundingClientRect()
        return { scrolls: d.scrollHeight > d.clientHeight + 1, inView: a.top >= b.top - 1 && a.bottom <= b.bottom + 1, a: [a.top, a.bottom], b: [b.top, b.bottom] }
      })
      expect(m, path).not.toBeNull()
      if (!m!.scrolls) continue
      long += 1
      expect(m!.inView, `${path} ${JSON.stringify(m)}`).toBe(true)
    }
    expect(long).toBeGreaterThan(2)
  })
}

// The sticky actions of a long dialog lie on the dialog's own ground, opaque, in every palette
for (const [family, mode] of PALETTES) {
  test(`${family} ${mode}: the sticky actions of a long dialog share the dialog's opaque ground`, async ({ page, api: _api }) => {
    test.setTimeout(120_000)
    await usePalette(page, family, mode)
    await page.setViewportSize({ width: 1600, height: 900 })
    for (const [path, opener] of DIALOGS.slice(0, 3)) {
      await page.goto(path)
      await expectPalette(page, family, mode)
      await page.locator(opener).first().click()
      const dialog = page.locator('dialog[open]').last()
      await expect(dialog, path).toBeVisible()
      const m = await dialog.evaluate((d) => {
        const actions = [...d.querySelectorAll('.modal-actions')].filter((a) => (a as HTMLElement).offsetParent).pop()
        return { dialog: getComputedStyle(d).backgroundColor, actions: actions && getComputedStyle(actions).backgroundColor }
      })
      expect(m.actions, path).toBe(m.dialog)
      expect(m.dialog, path).toMatch(/^rgb\(/)
    }
  })
}

// The sticky foot of a long dialog spans the dialog's whole width, and a field reached by Tab scrolls in above it
for (const [width, height] of [[390, 844], [1280, 800]]) {
  test(`at ${width}x${height} the foot of a long dialog spans it and no field reached by Tab hides under it`, async ({ page, api: _api }) => {
    test.setTimeout(120_000)
    await page.setViewportSize({ width, height })
    await page.goto('/cas')
    await page.locator('[data-action=create-ca]').first().click()
    const dialog = page.locator('dialog[data-testid=create-ca-dialog]')
    await expect(dialog).toBeVisible()
    const FOOT = ':scope > .modal-body > .modal-actions:last-child, :scope > .modal-body > form > .modal-actions:last-child'

    // (a), (b), (d): scrolled half way, the foot's edges are the dialog's client edges, and it is drawn there
    const edges = await dialog.evaluate(async (d, sel) => {
      d.scrollTop = (d.scrollHeight - d.clientHeight) / 2
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
      const foot = d.querySelector(sel)!
      const f = foot.getBoundingClientRect()
      const b = d.getBoundingClientRect()
      const left = b.left + d.clientLeft, right = left + d.clientWidth
      const hit = document.elementFromPoint(left + 4, f.top + f.height / 2)
      return {
        scrolls: d.scrollHeight > d.clientHeight + 1, left: f.left - left, right: right - f.right,
        drawn: !!hit && foot.contains(hit), overflowX: d.scrollWidth - d.clientWidth,
      }
    }, FOOT)
    expect(edges.scrolls).toBe(true)
    expect(Math.abs(edges.left), JSON.stringify(edges)).toBeLessThanOrEqual(1)
    expect(Math.abs(edges.right), JSON.stringify(edges)).toBeLessThanOrEqual(1)
    expect(edges.drawn).toBe(true)
    expect(edges.overflowX).toBe(0)

    // (c) Tab through the fields from the top: each one focused ends above the foot
    await dialog.evaluate((d) => { d.scrollTop = 0 })
    await dialog.locator('#ca-cn').focus()
    const hidden: string[] = []
    let visited = 0
    for (let i = 0; i < 80; i += 1) {
      const m = await dialog.evaluate(async (d, sel) => {
        // The scroll a focus asks may be smooth: measured once it has rested six frames
        for (let last = -1, still = 0; still < 6;) {
          await new Promise((r) => requestAnimationFrame(r))
          still = d.scrollTop === last ? still + 1 : 0
          last = d.scrollTop
        }
        const el = document.activeElement as HTMLElement
        const foot = d.querySelector(sel)!
        if (!d.contains(el) || foot.contains(el)) return { done: true }
        const r = el.getBoundingClientRect()
        const top = foot.getBoundingClientRect().top
        return { done: false, under: r.bottom > top + 1, name: `${el.tagName}#${el.id} ${Math.round(r.bottom)}>${Math.round(top)}` }
      }, FOOT)
      if (m.done) break
      visited += 1
      if (m.under) hidden.push(m.name!)
      await page.keyboard.press('Tab')
    }
    expect(visited).toBeGreaterThan(5)
    expect(hidden).toEqual([])
    await expect(dialog).toHaveCSS('scroll-padding-bottom', /^\d+px$/)
  })
}
