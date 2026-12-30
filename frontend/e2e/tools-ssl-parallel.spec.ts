import { test, expect } from './support/fixtures'

// SSL Checker (#531): a list is checked 4 hosts at a time, its rows in the order given, and Stop
// starts no other. The bench has no TLS host the checker may reach (loopback is refused): the check
// is answered here, once the test says so.

const hosts = ['a', 'b', 'c', 'd', 'e', 'f'].map((name) => `${name}.parallel.example.com`)

test('the SSL checker runs 4 checks at a time, in the order of the list, until stopped', async ({ page, api: _api }) => {
  const held = new Map<string, () => Promise<void>>()
  await page.route('**/api/v2/tools/check-ssl', (route) => {
    const { hostname, port } = route.request().postDataJSON()
    held.set(hostname, () => route.fulfill({
      status: 400, json: { error: true, code: 400, message: `Connection refused by ${hostname}:${port}` },
    }))
  })
  await page.goto('/tools?tab=ssl-checker')
  await page.locator('#tool-hostname').fill(hosts.join('\n'))
  await expect(page.locator('#tool-hostname-estimate')).toContainText('6 hosts, at most ~30 s')
  await page.locator('#test-ssl-checker').click()

  const rows = page.getByRole('region', { name: 'Hosts checked' }).locator('tbody > tr[data-host]')
  await expect.poll(() => [...held.keys()].sort()).toEqual(hosts.slice(0, 4))
  await expect(rows.filter({ hasText: 'Waiting' })).toHaveCount(2)

  // The last one sent answers first: the next host starts, every row stays in its place
  await held.get(hosts[3])!()
  await expect.poll(() => held.size).toBe(5)
  await expect(rows.nth(3)).toContainText(`Connection refused by ${hosts[3]}:443`)
  expect(await rows.evaluateAll((all) => all.map((row) => row.getAttribute('data-host')))).toEqual(hosts.map((host) => `${host}:443`))

  await page.getByRole('button', { name: 'Stop', exact: true }).click()
  await expect(page.getByText('Stopping after the hosts under way: 1 of 6 done')).toBeVisible()
  for (const host of [hosts[0], hosts[1], hosts[2], hosts[4]]) await held.get(host)!()
  await expect(page.getByText('Stopped: 5 of 6 checked')).toBeVisible()
  await expect(rows.nth(5)).toContainText('Not checked')
  expect(held.has(hosts[5])).toBe(false)
})
