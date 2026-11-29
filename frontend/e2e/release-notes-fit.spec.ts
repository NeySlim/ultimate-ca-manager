import { test, expect } from './support/fixtures'

// Settings > Updates: the notes of the available version (a Markdown with long command lines) stay in their group,
// and the group in its column of the card (two columns from a 1278 px card, one under it, a phone).
const EPS = 1
const LINE = 'sudo apt-get install -y gcc pkg-config python3-dev python3-venv libpq-dev libxml2-dev libxslt1-dev zlib1g-dev libssl-dev libxmlsec1-dev'
const NOTES = [
  'UCM 9.9 is a build centred on speed: pages open sooner and the API does less work per request.',
  '## Faster',
  ...Array.from({ length: 12 }, (_, i) => `- **Point ${i}.** The code of the pages in the menu is fetched ahead, when the browser is idle and when an entry is hovered.`),
  '## Installation',
  '```bash',
  `${LINE} ${LINE}`,
  'docker run -d -p 8443:8443 -p 8080:8080 -v ucm-data:/opt/ucm/data -v ucm-config:/etc/ucm --restart unless-stopped --name ucm image:9.9',
  '```',
  `Read \`https://github.com/example/example/releases/download/v9.9/ucm_9.9_all.deb.sha256-and-a-very-long-unbroken-name\` first.`,
].join('\n\n')

const CHECK = {
  update_available: true, current_version: '3.3-dev', latest_version: '9.9', published_at: '2026-11-29T00:00:00Z',
  release_notes: NOTES, current_release_notes: '', can_auto_update: true, html_url: 'https://github.com/example/example',
  checked_at: '2026-11-29T00:00:00Z', update_campaign: null, major_upgrade: null, ha_mode: false,
}

for (const { width, height } of [{ width: 1570, height: 1060 }, { width: 1920, height: 1060 }, { width: 1280, height: 1000 }, { width: 390, height: 844 }]) {
  test(`at ${width}px the release notes and their group stay in the group's column`, async ({ page, api: _api }) => {
    await page.setViewportSize({ width, height })
    await page.route('**/api/v2/system/updates/check**', (route) => route.fulfill({ json: { data: CHECK } }))
    await page.goto('/settings?tab=updates')
    const body = page.locator('#set-sec-updates .release-notes-body')
    await expect(body).toBeVisible()
    // the group of automatic updates beside it (loaded on its own)
    await expect(page.locator('#set-update_popup')).toBeAttached()
    await body.scrollIntoViewIfNeeded()
    const m = await body.evaluate((el) => {
      const group = el.closest('.settings-group')!
      const g = group.getBoundingClientRect()
      const b = el.getBoundingClientRect()
      // what the group draws (its rows, rules, buttons, the notes' box), not what scrolls inside the notes
      const over = [...group.querySelectorAll('*')].filter((k) => !el.contains(k) || k === el)
        .filter((k) => (k as HTMLElement).offsetParent && k.getBoundingClientRect().right > g.right + 1)
        .map((k) => `${k.tagName.toLowerCase()}.${k.className}: ${Math.round(k.getBoundingClientRect().right)} > ${Math.round(g.right)}`)
      const card = group.closest('.settings-body')!
      const c = card.getBoundingClientRect(), cs = getComputedStyle(card)
      return {
        over, groupRight: g.right, groupWidth: g.width, cardRight: c.right - parseFloat(cs.paddingRight), cardInner: card.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight), columns: cs.columnCount,
        height: b.height, scrollHeight: el.scrollHeight, clientHeight: el.clientHeight, scrollWidth: el.scrollWidth, clientWidth: el.clientWidth,
      }
    })
    expect(m.over).toEqual([])
    expect(m.groupRight).toBeLessThanOrEqual(m.cardRight + EPS)
    // two columns from a 1278 px card: the group holds one of them, 48 px apart
    expect(m.columns).toBe(width >= 1570 ? '2' : 'auto')
    if (m.columns === '2') expect(Math.abs(m.groupWidth - (m.cardInner - 48) / 2)).toBeLessThanOrEqual(EPS)
    // the notes keep their bounded height and scroll down; a command line scrolls in its own block, not the notes
    expect(m.height).toBeLessThanOrEqual(320 + EPS)
    expect(m.scrollHeight).toBeGreaterThan(m.clientHeight)
    expect(m.scrollWidth).toBeLessThanOrEqual(m.clientWidth + EPS)
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  })
}
