import { test, expect, openSection } from './support/fixtures'

// Settings at a laptop's widths: every card takes the whole column, a form as wide as a table (no 960 px cap beside the scheduler);
// 1489 and 1300 px give a column of 1217 and 1028 px, both between the old cap of 960 px and the switch of the groups at 1280
const EPS = 1

for (const [width, height] of [[1489, 971], [1300, 900]] as const) {
  test(`at ${width} x ${height} the card of a settings section has the width of the column`, async ({ page, api: _api }) => {
    await page.setViewportSize({ width, height })
    for (const id of ['security', 'scheduler', 'database', 'updates']) {
      await openSection(page, id)
      const m = await page.locator('#settings-form > .settings-form').evaluate((form) => ({
        column: form.clientWidth, card: form.querySelector('.settings-section')!.getBoundingClientRect().width,
        overflow: document.documentElement.scrollWidth - window.innerWidth,
      }))
      expect(Math.abs(m.card - m.column), `${id}: ${m.card} for a column of ${m.column}`).toBeLessThanOrEqual(EPS)
      expect(m.overflow).toBeLessThanOrEqual(0)
    }
  })
}
