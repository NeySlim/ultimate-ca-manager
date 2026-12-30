import { test, expect } from './support/fixtures'

// The tables that have no list of their own for a phone: they stay there, scrolled sideways
// inside their frame, and the page stays as wide as the screen.

test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })

const wider = () => document.documentElement.scrollWidth - innerWidth

test('the hosts checked by the SSL checker show on a phone', async ({ page, api: _api }) => {
  await page.goto('/tools?tab=ssl-checker')
  // Loopback is refused by the address checks: two rows without a TLS host
  await page.locator('#tool-hostname').fill('127.0.0.1\n[::1]:8443')
  await page.locator('#test-ssl-checker').click()
  const table = page.getByRole('region', { name: 'Hosts checked' })
  await expect(table.locator('tbody > tr[data-host]')).toHaveCount(2)
  await expect(table.getByText('127.0.0.1:443')).toBeVisible()
  const error = table.getByText('Access to this address is blocked').first()
  await error.scrollIntoViewIfNeeded()
  await expect(error).toBeInViewport()
  expect(await page.evaluate(wider)).toBeLessThanOrEqual(0)
})

test('the preview of a report shows on a phone', async ({ page, api: _api }) => {
  await page.goto('/reports?item=audit_summary&section=preview')
  await page.getByRole('button', { name: 'Generate', exact: true }).click()
  const table = page.locator('.module-detail .table-scroll').first()
  await expect(table.locator('tbody tr').first()).toBeVisible()
  expect(await page.evaluate(wider)).toBeLessThanOrEqual(0)
})
