import { test, expect, createCA, issueCert } from './support/fixtures'

// The tools of a list beside the open panel: one line with the filters, never a button alone on a line
for (const lang of ['en', 'fr', 'de']) {
  test(`no button of a toolbar stands alone on a line beside the panel, in ${lang}`, async ({ page, api }) => {
    const ca = await createCA(api)
    const cert = await issueCert(api, ca.id)
    await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lang)
    for (const [width, height] of [[1440, 900], [1366, 768], [1280, 800]]) {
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
        if (path.startsWith('/certificates')) {
          expect(lines.rows.length, `${path} at ${width}`).toBeLessThanOrEqual(2)
          await toolbar.locator('[aria-haspopup="menu"]').click()
          await expect(page.getByRole('menu').locator('[data-action]')).toHaveCount(3)
          await page.keyboard.press('Escape')
        }
      }
    }
  })
}
