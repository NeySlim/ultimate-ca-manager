import { test, expect } from './support/fixtures'

// The "What's new" window after an update: a long command line in the notes scrolls in its own block,
// the notes themselves never scroll sideways.
const LINE = 'sudo apt-get install -y gcc pkg-config python3-dev python3-venv libpq-dev libxml2-dev libxslt1-dev zlib1g-dev libssl-dev libxmlsec1-dev'
const NOTES = [
  'UCM 9.9 is a build centred on speed: pages open sooner and the API does less work per request.',
  '## Installation',
  '```bash',
  `${LINE} ${LINE}`,
  '```',
  'The package builds its crypto libraries against the system OpenSSL.',
].join('\n\n')

for (const { width, height } of [{ width: 1570, height: 1060 }, { width: 390, height: 844 }]) {
  test(`at ${width}px a long line of the update notes scrolls in its block`, async ({ page, api: _api }) => {
    await page.setViewportSize({ width, height })
    await page.route('**/api/v2/system/updates/whatsnew**', (route) => route.fulfill({
      json: { data: { enabled: true, version: '9.9', baseline_version: '9.8', installed_at: '2026-11-29T00:00:00Z', release_notes: NOTES } },
    }))
    await page.goto('/')
    const notes = page.locator('[data-testid="update-popup"] .update-popup-notes')
    await expect(notes).toBeVisible()
    const m = await notes.evaluate((el) => {
      const pre = el.querySelector('pre')!
      return { scrollWidth: el.scrollWidth, clientWidth: el.clientWidth, preScroll: pre.scrollWidth, preWidth: pre.clientWidth }
    })
    expect(m.scrollWidth).toBeLessThanOrEqual(m.clientWidth + 1)
    expect(m.preScroll).toBeGreaterThan(m.preWidth)
  })
}
