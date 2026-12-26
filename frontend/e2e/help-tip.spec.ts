import { test, expect, createCA } from './support/fixtures'
import type { Locator, Page } from '@playwright/test'
import { usePalette, expectPalette } from './support/themes'

// The « ? » of a long hint in the issue form, from the keyboard: Tab opens its bubble inside the
// dialog, the field still reads the text, Escape closes the bubble and leaves the dialog open.
// A bubble opens in the top layer: no panel (Verre's backdrop filter) clips it, and on a phone it
// stays inside its dialog.
test.use({ viewport: { width: 1250, height: 900 } })

test('a long hint opens from the keyboard in a bubble that stays in the dialog, Escape closes it', async ({ page, api }) => {
  const ca = await createCA(api)
  await page.goto('/certificates?action=create')
  const dialog = page.getByRole('dialog', { name: 'Issue a certificate' })
  await expect(dialog).toBeVisible()
  await dialog.getByLabel('Authority').selectOption(String(ca.id))

  // The common name of a server certificate explains itself in two sentences: a « ? » after its label
  const help = dialog.getByRole('button', { name: 'Help: Common name (CN)' })
  const bubble = dialog.locator(`[id="${await help.getAttribute('aria-controls')}"]`)
  await expect(help).toHaveAttribute('aria-expanded', 'false')
  await expect(bubble).toContainText('Host name of the certificate')
  // read without opening it: the field names the bubble's text
  await expect(dialog.getByLabel('Common name (CN)')).toHaveAccessibleDescription(/Host name of the certificate/)

  await dialog.getByLabel('Authority').focus()
  await page.keyboard.press('Tab')
  await expect(help).toBeFocused()
  await expect(help).toHaveAttribute('aria-expanded', 'true')
  await expect(bubble).toBeVisible()
  const [b, d] = [await bubble.boundingBox(), await dialog.boundingBox()]
  expect(b!.width).toBeGreaterThan(120)
  expect(b!.x).toBeGreaterThanOrEqual(d!.x)
  expect(b!.x + b!.width).toBeLessThanOrEqual(d!.x + d!.width + 0.5)
  expect(b!.y).toBeGreaterThanOrEqual(d!.y)
  expect(b!.y + b!.height).toBeLessThanOrEqual(d!.y + d!.height + 0.5)

  await page.keyboard.press('Escape')
  await expect(help).toHaveAttribute('aria-expanded', 'false')
  await expect(dialog).toBeVisible()
  await expect(help).toBeFocused()

  // Enter pins it; a second Escape after it closes the dialog itself
  await page.keyboard.press('Enter')
  await expect(help).toHaveAttribute('aria-expanded', 'true')
  await page.keyboard.press('Escape')
  await expect(help).toHaveAttribute('aria-expanded', 'false')
  await expect(dialog).toBeVisible()
})

// Every « ? » the page shows, opened from the keyboard one after the other
async function eachBubble(page: Page, scope: Locator, check: (bubble: Locator) => Promise<void>) {
  const helps = scope.locator('.help-tip-btn:visible')
  const count = await helps.count()
  expect(count, 'a « ? » to open').toBeGreaterThan(0)
  for (let i = 0; i < count; i++) {
    const help = helps.nth(i)
    await help.focus()
    await expect(help).toHaveAttribute('aria-expanded', 'true')
    const bubble = page.locator(`[id="${await help.getAttribute('aria-controls')}"]`)
    await expect(bubble).toBeVisible()
    await check(bubble)
    await page.keyboard.press('Escape')
    await expect(help).toHaveAttribute('aria-expanded', 'false')
  }
}

// The groups a section folds, opened: their fields have help too
async function unfold(section: Locator) {
  await expect(section.locator('.settings-grid').first()).toBeAttached()
  const folded = section.locator('.fold-toggle[aria-expanded="false"]')
  // By the keyboard: a pointer left there would hover the help a scroll brings under it
  while (await folded.count()) await folded.first().press('Enter')
}

// What covers each corner of the bubble, a pixel inside it: the bubble itself, never the page around it
const hiddenCorners = (bubble: Locator) => bubble.evaluate((el) => {
  const r = el.getBoundingClientRect()
  return [[r.left + 1, r.top + 1], [r.right - 2, r.top + 1], [r.left + 1, r.bottom - 2], [r.right - 2, r.bottom - 2]]
    .filter(([x, y]) => !el.contains(document.elementFromPoint(x, y))).length
})

test.describe('Verre, its panels behind a backdrop filter', () => {
  test.beforeEach(async ({ page }) => { await usePalette(page, 'verre', 'light') })

  for (const tab of ['general', 'security', 'audit']) {
    test(`no panel clips a bubble of the ${tab} settings`, async ({ page, api }) => {
      void api
      await page.goto(`/settings?tab=${tab}`)
      await expectPalette(page, 'verre', 'light')
      const section = page.locator(`#set-sec-${tab}`)
      await unfold(section)
      await expect(section.locator('.help-tip-btn').first()).toBeVisible()
      await eachBubble(page, section, async (bubble) => {
        expect(await hiddenCorners(bubble), `${await bubble.textContent()} at ${JSON.stringify(await bubble.boundingBox())}`).toBe(0)
      })
    })
  }
})

// A scroll that takes a bubble's button out of the window leaves the bubble drawn inside the window, at its edge
test('a bubble stays in the window when a scroll takes its button out of it', async ({ page, api }) => {
  void api
  await page.goto('/settings?tab=security')
  await unfold(page.locator('#set-sec-security'))
  const help = page.locator('#set-sec-security .help-tip-btn:visible').first()
  await expect(help).toBeVisible()
  // Room to scroll the button out by either edge, whatever the section holds
  await page.addStyleTag({ content: '#set-sec-security{margin-block:1200px !important}' })
  const text = page.locator(`[id="${await help.getAttribute('aria-controls')}"]`)
  await expect(help).toBeVisible()
  await help.focus()
  await expect(help).toHaveAttribute('aria-expanded', 'true')
  for (const [side, to] of [['below', 150], ['above', -150]] as const) {
    const out = await help.evaluate((btn, to) => {
      let box: HTMLElement | null = btn.parentElement
      while (box && !(box.scrollHeight > box.clientHeight && /auto|scroll/.test(getComputedStyle(box).overflowY))) box = box.parentElement
      const scroller = box ?? document.scrollingElement!
      const r = btn.getBoundingClientRect()
      scroller.scrollBy({ top: to > 0 ? r.top - window.innerHeight - to : r.bottom - to, behavior: 'instant' })
      const now = btn.getBoundingClientRect()
      return to > 0 ? now.top > window.innerHeight : now.bottom < 0
    }, to)
    expect(out, `the button scrolled ${side} the window`).toBe(true)
    await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))))
    await expect(help).toHaveAttribute('aria-expanded', 'true')
    expect(await hiddenCorners(text), `${side}: ${JSON.stringify(await text.boundingBox())}`).toBe(0)
  }
})

test.describe('a phone of 360 px', () => {
  test.use({ viewport: { width: 360, height: 740 } })

  for (const [family, mode] of [['atelier', 'dark'], ['verre', 'light']] as const) {
    test(`every bubble of the issue form stays inside the dialog, ${family}`, async ({ page, api }) => {
      await usePalette(page, family, mode)
      const ca = await createCA(api)
      await page.goto('/certificates?action=create')
      const dialog = page.getByRole('dialog', { name: 'Issue a certificate' })
      await expect(dialog).toBeVisible()
      await dialog.getByLabel('Authority').selectOption(String(ca.id))
      await expect(dialog.getByRole('button', { name: 'Help: Common name (CN)' })).toBeVisible()
      await eachBubble(page, dialog, async (bubble) => {
        const [b, d] = [await bubble.boundingBox(), await dialog.boundingBox()]
        expect(b!.x).toBeGreaterThanOrEqual(d!.x - 0.5)
        expect(b!.x + b!.width).toBeLessThanOrEqual(d!.x + d!.width + 0.5)
        expect(b!.y).toBeGreaterThanOrEqual(d!.y - 0.5)
        expect(b!.y + b!.height).toBeLessThanOrEqual(d!.y + d!.height + 0.5)
        expect(await hiddenCorners(bubble)).toBe(0)
      })
    })
  }
})
