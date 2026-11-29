import { test, expect, createCA, uid, strongPassword } from './support/fixtures'
import { usePalette, expectPalette } from './support/themes'

// Rows of terms and values (Facts, dl.kv): the value in 13 px weight 500 over a 12 px weight 400 term, a 1 px rule
// between rows in the palette's own colour, the term column at most 42 % of the block, no word cut in its middle.
type Survey = {
  rows: number
  lineHeight: number
  terms: string[]
  values: string[]
  rules: string[]
  broken: string[]
  overflow: string[]
  wideTerms: string[]
}

// Runs in the page: every visible row of every dl.kv under `root`
function survey(root: Element, family: string): Survey {
  const out: Survey = { rows: 0, lineHeight: 0, terms: [], values: [], rules: [], broken: [], overflow: [], wideTerms: [] }
  const blocks = [...root.querySelectorAll('dl.kv')].filter((dl) => (dl as HTMLElement).offsetParent)
  for (const dl of blocks) {
    const cs = getComputedStyle(dl)
    out.lineHeight = parseFloat(cs.lineHeight) / parseFloat(cs.fontSize)
    // The rule colour the palette asks for, resolved in the block's own variables
    const probe = document.createElement('span')
    probe.style.color = family === 'aurore'
      ? 'color-mix(in srgb,var(--grad-a) 24%,var(--panel))' : 'color-mix(in srgb,var(--line) 70%,var(--panel))'
    dl.append(probe)
    const rule = getComputedStyle(probe).color
    probe.remove()
    const grid = (dl.closest('.kvg') || dl) as HTMLElement
    const gs = getComputedStyle(grid)
    const gridWidth = grid.clientWidth - parseFloat(gs.paddingLeft) - parseFloat(gs.paddingRight)
    const rows = [...dl.querySelectorAll(':scope > .row')].filter((r) => (r as HTMLElement).offsetParent)
    rows.forEach((row, i) => {
      out.rows++
      const dt = row.querySelector(':scope > dt') as HTMLElement
      const dd = row.querySelector(':scope > dd.v') as HTMLElement | null
      const name = (dt.textContent || '').trim()
      const t = getComputedStyle(dt)
      out.terms.push(`${t.fontSize}/${t.fontWeight}`)
      const rs = getComputedStyle(row)
      if (i > 0 && !(rs.borderTopWidth === '1px' && rs.borderTopStyle === 'solid' && rs.borderTopColor === rule)) {
        out.rules.push(`${name}: ${rs.borderTopWidth} ${rs.borderTopStyle} ${rs.borderTopColor}, not ${rule}`)
      }
      if (!dd) return
      const v = getComputedStyle(dd)
      out.values.push(`${v.fontSize}/${v.fontWeight}`)
      const d = dd.getBoundingClientRect(), k = dt.getBoundingClientRect()
      // A term beside its value takes no more than its share of the block
      if (d.left >= k.right && k.width > gridWidth * 0.42 + 1) out.wideTerms.push(`${name}: ${Math.round(k.width)} of ${Math.round(gridWidth)}`)
      if (dd.scrollWidth > dd.clientWidth + 1) out.overflow.push(`${name}: ${dd.scrollWidth} > ${dd.clientWidth}`)
      // A word (a run of letters and digits) drawn on two lines; technical values in mono are left out
      const walker = document.createTreeWalker(dd, NodeFilter.SHOW_TEXT)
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
    })
  }
  return out
}

function expectReadable(s: Survey, family: string) {
  expect(s.rows).toBeGreaterThan(2)
  expect(Math.abs(s.lineHeight - 1.45)).toBeLessThan(0.01)
  expect(new Set(s.terms), 'term size/weight').toEqual(new Set(['12px/400']))
  expect(new Set(s.values), 'value size/weight').toEqual(new Set(['13px/500']))
  expect(s.rules, `${family} rule between rows`).toEqual([])
  expect(s.wideTerms).toEqual([])
  expect(s.overflow).toEqual([])
  expect(s.broken).toEqual([])
}

// Long words in a CA's name and organisation, under the 64 characters of a CN
const LONG_CA = 'Regional Infrastructure Authority for Production'

for (const [family, mode, width] of [['atelier', 'dark', 1440], ['aurore', 'light', 1440], ['atelier', 'light', 390]] as const) {
  test(`${family} ${mode} at ${width}px: the side panel of a CA reads in ruled rows, no word cut`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 900 })
    const root = await createCA(api, { commonName: `${LONG_CA} ${Date.now().toString(36)}`, organization: 'Example Organisation of Certification Services', country: 'FR' })
    await usePalette(page, family, mode)
    await page.goto(`/cas?authority=${root.id}`)
    await expectPalette(page, family, mode)
    const side = page.getByRole('main').locator('aside.ca-side')
    await expect(side.locator('dl.kv').first()).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    expectReadable(await side.evaluate(survey, family), family)
  })
}

for (const [family, mode] of [['atelier', 'dark'], ['aurore', 'dark']] as const) {
  test(`${family} ${mode}: the account menu reads in ruled rows, no word cut`, async ({ api, signIn }) => {
    // An address wider than the menu's value column: it wraps after its separators, never inside a word
    const username = uid('viewer').replace(/-/g, '_')
    const password = strongPassword()
    await api.post('/users', { username, password, email: `${username}.operations@infrastructure.example.test`, role: 'viewer' })
    const { page } = await signIn(username, password)
    await usePalette(page, family, mode)
    await page.goto('/certificates')
    await expectPalette(page, family, mode)
    await page.getByRole('button', { name: /^Account: / }).click()
    const facts = page.locator('#user-menu .user-facts')
    await expect(facts).toContainText(/Ends /)
    await page.evaluate(() => document.fonts.ready)
    expectReadable(await page.locator('#user-menu').evaluate(survey, family), family)
  })
}
