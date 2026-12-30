import { test, expect } from './support/fixtures'

// One after the other: the first finds its run as the latest one, which another scan would take
test.describe.configure({ mode: 'default' })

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

test('a scan says what it did with each host, and a certificate found opens with its chain', async ({ page, api, baseURL }) => {
  const { hostname, port } = new URL(baseURL!)
  // The instance itself, and a port of it nothing listens on
  const scan = await api.post('/discovery/scan', { targets: [`${hostname}:${port}`, `${hostname}:1`], timeout: 5 })
  const run = scan.data?.scan_run_id ?? scan.scan_run_id
  await expect.poll(async () => (await api.get(`/discovery/runs/${run}`)).status, { timeout: 30_000 }).toBe('completed')

  await page.goto(`/discovery?tab=history&item=${run}`)
  const dock = page.locator('#inspector')
  const refused = dock.locator('li[data-outcome="refused"]')
  await expect(refused).toContainText(`${hostname}:1`)
  await dock.getByRole('group', { name: 'Filter by outcome' }).getByRole('button', { name: /^Refused/ }).click()
  await expect(dock.locator('li[data-outcome]')).toHaveCount(1)
  await dock.getByRole('group', { name: 'Filter by outcome' }).getByRole('button', { name: /^All/ }).click()
  await dock.getByRole('button', { name: `${hostname}:${port}`, exact: true }).first().click()

  await expect(page).toHaveURL(/tab=discovered/)
  await dock.getByRole('tab', { name: 'Chain' }).click()
  await expect(dock.getByRole('list', { name: 'Chain presented by the server' }).getByRole('listitem').first()).toContainText('Server certificate')
  await dock.getByRole('tab', { name: 'Download and import' }).click()
  await expect(dock.getByRole('button', { name: 'Import into UCM' })).toBeVisible()
})
