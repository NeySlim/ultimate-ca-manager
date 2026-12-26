import { test, expect } from './support/fixtures'
import type { Page } from '@playwright/test'

// On a phone the Ko-fi card never floats over a page's bottom bar: the overview alone shows it, in its flow
test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })

// The card shown: the account reads as not having seen this version; nothing is written to it
async function showSupportCard(page: Page) {
  const unseen = (prefs) => ({ ...(prefs || {}), kofi_seen_version: '0' })
  await page.route('**/api/v2/account/preferences', async (route) => {
    if (route.request().method() !== 'GET') return route.fulfill({ status: 200, contentType: 'application/json', body: '{"data":{}}' })
    const response = await route.fetch()
    const body = await response.json()
    body.data = unseen(body.data)
    return route.fulfill({ response, json: body })
  })
  await page.route('**/api/v2/auth/verify', async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    if (body?.data) body.data.preferences = unseen(body.data.preferences)
    return route.fulfill({ response, json: body })
  })
}

test('on a phone the settings save button is not under the Ko-fi card', async ({ page, api }) => {
  void api
  await showSupportCard(page)
  await page.goto('/settings?tab=security')
  const general = page.getByRole('region', { name: 'Security', exact: true })
  const field = general.getByLabel('Sign-out after inactivity (minutes)')
  const before = await field.inputValue()
  await field.fill(before === '45' ? '46' : '45')
  const save = page.locator('#settings-savebar').getByRole('button', { name: 'Save', exact: true })
  await save.scrollIntoViewIfNeeded()
  await expect(save).toBeEnabled()
  await expect(page.locator('.kofi-card')).toHaveCount(0)
  // A trial click checks that the button itself receives the pointer; nothing is sent
  await save.click({ trial: true })
  await page.locator('#settings-savebar').getByRole('button', { name: 'Undo changes' }).click()
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test('on a phone the overview shows the Ko-fi card in its flow', async ({ page, api }) => {
  void api
  await showSupportCard(page)
  await page.goto('/')
  const card = page.locator('.kofi-card')
  await expect(card).toHaveCount(1)
  await expect(card).toHaveClass(/kofi-inline/)
  await card.scrollIntoViewIfNeeded()
  await expect(card).toBeVisible()
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})
