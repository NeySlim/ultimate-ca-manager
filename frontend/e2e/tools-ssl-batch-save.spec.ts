import { readFileSync } from 'node:fs'
import { unzipSync, strFromU8 } from 'fflate'
import { test, expect, uid } from './support/fixtures'
import { fullchain } from './support/pki'

// SSL Checker (#480): a checked list saved as one ZIP built in the browser under the product's CSP,
// then imported once confirmed, a second import ending on "already stored" only. The bench has no
// TLS host the checker may reach (loopback is refused): each check answers the decoder's reading of
// a real chain, the import goes through the real routes.

test('the SSL checker saves a checked list as one ZIP and imports it once confirmed', async ({ page, api }) => {
  const hosts = [`${uid('batch-a')}.example.com`, `${uid('batch-b')}.example.com`]
  const answers: Record<string, unknown> = {}
  const chains: Record<string, { leafPem: string, interPem: string }> = {}
  for (const host of hosts) {
    const c = fullchain(host)
    chains[host] = c
    const { chain, ...leaf } = await api.post('/tools/decode-cert', { pem: c.leafPem + c.interPem + c.rootPem })
    answers[host] = { ...leaf, hostname: host, port: 443, protocol: 'tls', has_issues: false, issues: [], chain: [leaf, ...chain] }
  }
  await page.route('**/api/v2/tools/check-ssl', (route) => route.fulfill({ json: { data: answers[route.request().postDataJSON().hostname] } }))

  await page.goto('/tools?tab=ssl-checker')
  await page.locator('#tool-hostname').fill(hosts.join('\n'))
  await page.locator('#test-ssl-checker').click()
  await expect(page.locator('#test-result-ssl-checker')).toContainText('2 of 2 checked · 0 failed · 0 with issues')

  const save = page.getByRole('group', { name: 'Save the certificates of the list' })
  await save.getByLabel('Include the chain').check({ force: true })
  const [download] = await Promise.all([page.waitForEvent('download'), save.getByRole('button', { name: /^Download / }).click()])
  expect(download.suggestedFilename()).toBe('ssl-certificates.zip')
  const entries = unzipSync(readFileSync(await download.path()))
  expect(Object.keys(entries)).toEqual(hosts.map((h) => `${h}_443-fullchain.pem`))
  expect(strFromU8(entries[`${hosts[0]}_443-fullchain.pem`])).toBe(chains[hosts[0]].leafPem + chains[hosts[0]].interPem)

  await save.getByRole('button', { name: 'Import into UCM' }).click()
  const confirm = page.getByTestId('ssl-batch-import-confirm')
  await expect(confirm.getByRole('list', { name: 'CA certificates for the trust store' }).locator('li')).toHaveCount(4)
  await confirm.getByRole('button', { name: 'Import 6 certificates' }).click()
  await expect(save.getByRole('status')).toHaveText('6 imported · 0 already stored · 0 failed · 0 not sent')

  // The same list again: everything already stored, which is no failure
  await save.getByRole('button', { name: 'Import into UCM' }).click()
  await confirm.getByRole('button', { name: 'Import 6 certificates' }).click()
  await expect(save.getByRole('status')).toHaveText('0 imported · 6 already stored · 0 failed · 0 not sent')

  // Kept results: a listed host checked again stays in its own row
  await page.getByLabel('Keep the current results').check({ force: true })
  await page.locator('#tool-hostname').fill(hosts[1])
  await page.locator('#test-ssl-checker').click()
  await expect(page.locator('#test-result-ssl-checker')).toContainText('2 of 2 checked')
  await expect(page.getByRole('region', { name: 'Hosts checked' }).locator('tbody > tr[data-host]')).toHaveCount(2)
})
