import { test, expect } from './support/fixtures'

// Tools > Converter: the download button names the output file; a long name stays in the result's group
// (passed to the next line), from a phone to a wide window, and the action keeps its first word and its icon.
const EPS = 1
const FILENAME = 'intermediate-certificate-authority-for-the-production-web-servers-of-the-north-region-and-their-load-balancers-in-front-of-the-public-portal-2026.der'
const PEM = '-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----'

for (const width of [390, 480, 768, 964, 1280, 1570]) {
  test(`at ${width}px the download button of a long file name stays in its group`, async ({ page, api: _api }) => {
    await page.setViewportSize({ width, height: 1000 })
    await page.route('**/api/v2/tools/convert', (route) => route.fulfill({ json: { data: { data: 'AAAA', filename: FILENAME, format: 'der' } } }))
    await page.goto('/tools?tab=converter')
    await page.locator('#tool-convert-input').fill(PEM)
    await page.locator('#test-converter').click()
    const button = page.getByRole('button', { name: `Download ${FILENAME}` })
    await expect(button).toBeVisible()
    await button.scrollIntoViewIfNeeded()
    const m = await button.evaluate((el) => {
      const group = el.closest('.settings-group')!
      const g = group.getBoundingClientRect()
      const b = el.getBoundingClientRect()
      // what the group draws stays in the group; the test line that names the file too (it sits in the same column)
      const drawn = (k: Element) => (k as HTMLElement).offsetParent && !k.classList.contains('sr-only')
      const over = [...group.querySelectorAll('*'), ...document.querySelectorAll('.settings-test *')].filter(drawn)
        .filter((k) => k.getBoundingClientRect().right > g.right + 1)
        .map((k) => `${k.tagName.toLowerCase()}.${k.className}: ${Math.round(k.getBoundingClientRect().right)} > ${Math.round(g.right)}`)
      const icon = el.querySelector('svg')!.getBoundingClientRect()
      return { over, left: b.left, right: b.right, groupLeft: g.left, groupRight: g.right, scrollWidth: el.scrollWidth, clientWidth: el.clientWidth, iconLeft: icon.left, iconWidth: icon.width }
    })
    expect(m.over).toEqual([])
    expect(m.left).toBeGreaterThanOrEqual(m.groupLeft - EPS)
    expect(m.right).toBeLessThanOrEqual(m.groupRight + EPS)
    // the words wrap inside the button: nothing is clipped, the icon keeps its place and size
    expect(m.scrollWidth).toBeLessThanOrEqual(m.clientWidth + EPS)
    expect(m.iconWidth).toBeGreaterThan(10)
    expect(m.iconLeft).toBeLessThan(m.left + 20)
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  })
}
