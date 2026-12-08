import { readFileSync } from 'node:fs'
import { test, expect, uid } from './support/fixtures'
import { fullchain } from './support/pki'

// Tools (#480): the Certificate Decoder reads a pasted fullchain whole and saves or imports what it
// decoded; the SSL Checker takes a list of hosts, each checked by the route of a single host.

test('the decoder reads a fullchain pasted out of order, downloads it and imports the certificate', async ({ page, api: _api }) => {
  const cn = `${uid('fullchain')}.example.com`
  const chain = fullchain(cn)
  await page.goto('/tools?tab=cert-decoder')
  await page.locator('#tool-cert').fill(chain.rootPem + chain.leafPem + chain.interPem)
  await page.locator('#test-cert-decoder').click()

  const read = page.getByRole('list', { name: 'Certificates read' })
  await expect(read.locator('li strong')).toHaveText([cn, `${cn} intermediate`, `${cn} root`])
  await expect(read.locator('li').first()).toContainText('Decoded certificate')
  await expect(page.getByText('Will be imported as a certificate.')).toBeVisible()

  await page.getByLabel('Include the chain').check({ force: true })
  const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: /^Download / }).click()])
  expect(download.suggestedFilename()).toBe(`${cn}-fullchain.pem`)
  expect(readFileSync(await download.path(), 'utf8')).toBe(chain.leafPem + chain.interPem)

  await page.getByRole('button', { name: 'Import into UCM' }).click()
  const results = page.getByRole('list', { name: 'Import results' })
  await expect(results.locator('li')).toHaveCount(3)
  await expect(results.locator('li').first()).toContainText(cn)
  await expect(results.locator('li').first()).toContainText('Imported')
})

test('the decoder announces a CA certificate and imports it among the CAs', async ({ page, api }) => {
  const cn = `${uid('ca-only')}.example.com`
  const chain = fullchain(cn)
  await page.goto('/tools?tab=cert-decoder')
  await page.locator('#tool-cert').fill(chain.interPem + chain.rootPem)
  await page.locator('#test-cert-decoder').click()
  await expect(page.getByText(/Will be imported as a CA, among the Certificate Authorities, without a private key\./)).toBeVisible()
  await page.getByRole('button', { name: 'Import into UCM' }).click()
  const results = page.getByRole('list', { name: 'Import results' })
  await expect(results.locator('li').first()).toContainText('Certificate Authorities')
  await expect(results.locator('li').first()).toContainText('Imported')
  const cas = await api.get(`/cas?search=${encodeURIComponent(`${cn} intermediate`)}`)
  expect(JSON.stringify(cas)).toContain(`${cn} intermediate`)
})

test('the SSL checker names the lines it cannot check, then checks a list one host after the other', async ({ page, api: _api }) => {
  await page.goto('/tools?tab=ssl-checker')
  await page.locator('#tool-hostname').fill('127.0.0.1\nhttp://plain.example.com')
  await page.locator('#test-ssl-checker').click()
  await expect(page.locator('.notice.bad')).toContainText('Line 2 (http://plain.example.com): only https URLs can be checked')
  await expect(page.getByRole('region', { name: 'Hosts checked' })).toHaveCount(0)

  // Loopback is refused by the address checks of each call: the list runs through the same route
  await page.locator('#tool-hostname').fill('127.0.0.1\n[::1]:8443\n127.0.0.1:443')
  await page.locator('#test-ssl-checker').click()
  const rows = page.getByRole('region', { name: 'Hosts checked' }).locator('tbody > tr[data-host]')
  await expect(rows).toHaveCount(2)
  await expect(page.getByText('1 repeated line removed.')).toBeVisible()
  await expect(page.locator('#test-result-ssl-checker')).toContainText('2 of 2 checked · 2 failed · 0 with issues')
  await expect(rows.nth(0)).toContainText('Access to this address is blocked')
  await expect(rows.nth(1)).toHaveAttribute('data-host', '[::1]:8443')
})
