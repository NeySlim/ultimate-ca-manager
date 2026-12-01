import { test, expect } from './support/fixtures'

// The instance under test serves TLS itself: a quick scan of its own address finds its certificate
test('a quick scan of a TLS host lists its certificate under its reverse DNS name', async ({ page, api, baseURL }) => {
  const { hostname, port } = new URL(baseURL!)
  const target = `${hostname}:${port}`
  const before = (await api.get('/discovery/runs?limit=1')).items[0]?.id || 0
  await page.goto('/discovery?tab=discovered')
  await page.getByRole('button', { name: 'Quick scan…' }).first().click()
  const dialog = page.getByRole('dialog', { name: 'Quick scan' })
  await dialog.getByLabel('Range').fill(target)
  await dialog.getByLabel('Ports', { exact: true }).fill(port)
  await dialog.getByRole('checkbox', { name: /reverse DNS/ }).check()
  await dialog.getByRole('button', { name: 'Start Scan' }).click()
  await expect(dialog).toBeHidden()

  // The server scans in the background; its run says when the host was read
  await expect.poll(async () => (await api.get('/discovery/runs?limit=20')).items.find((r) => r.id > before)?.status,
    { timeout: 30_000 }).toBe('completed')
  const found = (await api.get(`/discovery?search=${encodeURIComponent(hostname)}&per_page=200`)).items
    .find((c) => c.target === hostname && c.port === Number(port))
  expect(found.scan_error).toBeFalsy()
  expect(found.dns_hostname).toBeTruthy()

  // The list names the host by its reverse DNS name above its address; its panel has the name too
  await page.reload()
  await page.getByRole('main').getByRole('searchbox').fill(hostname)
  const row = page.getByRole('main').getByRole('row').filter({ hasText: target })
  await expect(row.locator('.host-name')).toHaveText(found.dns_hostname)
  await row.getByRole('button').first().click()
  const dock = page.locator('#inspector')
  await expect(dock.locator('.row', { has: page.locator('dt', { hasText: /^Reverse DNS name$/ }) }).locator('dd')).toHaveText(found.dns_hostname)
})
