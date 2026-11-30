import { test, expect, open, showEverySection } from './support/fixtures'

// Settings at a laptop's widths: every card takes the whole column, a form as wide as a table (no 960 px cap beside the scheduler);
// 1489 and 1300 px give a column of 1217 and 1028 px, both between the old cap of 960 px and the switch of the groups at 1280
const EPS = 1

for (const [width, height] of [[1489, 971], [1300, 900]] as const) {
  test(`at ${width} x ${height} every settings card has the width of the column`, async ({ page, api: _api }) => {
    await page.setViewportSize({ width, height })
    await open(page, '/settings')
    await showEverySection(page)
    const m = await page.locator('#settings-form').evaluate((form) => {
      const c = getComputedStyle(form)
      const column = form.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight)
      const cards = [...form.querySelectorAll(':scope > .settings-section')].map((el) => ({ id: el.id, width: el.getBoundingClientRect().width }))
      return { column, cards, overflow: document.documentElement.scrollWidth - window.innerWidth }
    })
    expect(m.cards.length).toBeGreaterThan(10)
    expect(m.cards.map((c) => c.id)).toEqual(expect.arrayContaining(['set-sec-updates', 'set-sec-scheduler', 'set-sec-database']))
    for (const c of m.cards) expect(Math.abs(c.width - m.column), `${c.id}: ${c.width} for a column of ${m.column}`).toBeLessThanOrEqual(EPS)
    expect(m.overflow).toBeLessThanOrEqual(0)
  })
}
