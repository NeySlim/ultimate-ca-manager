import { test, expect, createCA } from './support/fixtures'
import type { Locator, Page } from '@playwright/test'
import { usePalette, expectPalette } from './support/themes'

// The « ? » of a long hint in the issue form, from the keyboard: Tab opens its bubble inside the
// dialog, the field still reads the text, Escape closes the bubble and leaves the dialog open.
// A bubble opens in the top layer: no panel (Verre's backdrop filter) clips it.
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
      await expect(section.locator('.help-tip-btn').first()).toBeVisible()
      await eachBubble(page, section, async (bubble) => {
        expect(await hiddenCorners(bubble), `${await bubble.textContent()} at ${JSON.stringify(await bubble.boundingBox())}`).toBe(0)
      })
    })
  }
})
