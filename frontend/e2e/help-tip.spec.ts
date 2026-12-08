import { test, expect, createCA } from './support/fixtures'

// The « ? » of a long hint in the issue form, from the keyboard: Tab opens its bubble inside the
// dialog, the field still reads the text, Escape closes the bubble and leaves the dialog open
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
