import { readFileSync } from 'node:fs'
import { createServer, type Server } from 'node:tls'
import type { AddressInfo } from 'node:net'
import { test, expect, createCA, issueCert, uid, type Api } from './support/fixtures'

// A certificate that ended on 1 January 2021, served by a local TLS endpoint the discovery scans
const FIXTURES = new URL('../../backend/tests/fixtures/discovery/', import.meta.url)
const EXPIRED_CN = 'expired.e2e.test'

async function revokedCert(api: Api) {
  const ca = await createCA(api)
  const cn = `${uid('revoked')}.example.com`
  const cert = await issueCert(api, ca.id, { cn })
  await api.post(`/certificates/${cert.id}/revoke`, { reason: 'superseded' })
  return { id: cert.id as number, cn }
}

const count = async (text: Promise<string | null>) => Number((await text)?.replace(/\D/g, '') || 'NaN')

test('discovery: the Expired view lists a found certificate past its end date, the export asks for the same', async ({ page, api }) => {
  const server: Server = createServer({
    key: readFileSync(new URL('expired-key.pem', FIXTURES)), cert: readFileSync(new URL('expired-cert.pem', FIXTURES)),
  }, (socket) => socket.end())
  await new Promise<void>((done) => server.listen(0, '127.0.0.1', done))
  const port = (server.address() as AddressInfo).port
  let foundId: number | undefined
  try {
    const run = await api.post('/discovery/scan', { targets: ['127.0.0.1'], ports: [port], timeout: 5 })
    await expect.poll(async () => (await api.get(`/discovery/runs/${run.scan_run_id}`))?.status, { timeout: 60_000 }).toBe('completed')
    const found = await api.get(`/discovery?search=${EXPIRED_CN}&expiry=expired`)
    foundId = found.items.find((c: { port: number }) => c.port === port)?.id
    expect(foundId, 'the scan recorded the expired certificate').toBeTruthy()

    await page.goto('/discovery?tab=discovered')
    const expired = page.locator('.views [data-status="expired"]')
    await expect(expired).toBeVisible()
    await expect.poll(() => count(expired.locator('.counter').textContent())).toBeGreaterThanOrEqual(1)
    const listed = page.waitForRequest((r) => r.url().includes('/api/v2/discovery?') && r.url().includes('expiry=expired'))
    await expired.click()
    await listed
    await expect(page.getByText(EXPIRED_CN).first()).toBeVisible()

    const exported = page.waitForRequest((r) => r.url().includes('/api/v2/discovery/export') && r.url().includes('expiry=expired'))
    await page.locator('#found-export').click()
    await exported

    await page.locator('.views [data-status="expiring"]').click()
    await expect(page.locator('.views [data-status="expiring"]')).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByText(EXPIRED_CN)).toHaveCount(0)
  } finally {
    if (foundId) await api.del(`/discovery/${foundId}`)
    await new Promise((done) => server.close(done))
  }
})

test('search: a revoked certificate found carries the Revoked badge', async ({ page, api }) => {
  const cert = await revokedCert(api)
  await page.goto('/')
  await page.locator('#shell-search').click()
  await page.locator('#command-search').fill(cert.cn)
  const row = page.locator('.command-result', { hasText: cert.cn })
  await expect(row.locator('.badge')).toHaveText('Revoked')
})

test('overview: the pending requests, revoked and SSH certificates are counted under the figures, each opening its list', async ({ page, api }) => {
  await api.post('/csrs', { cn: `${uid('pending')}.example.com`, key_type: 'RSA 2048' })
  await revokedCert(api)
  const sshCa = await api.post('/ssh/cas', { descr: uid('ssh-ca'), ca_type: 'user', key_type: 'ed25519', allowed_principals: [], allow_any_principal: true })
  await api.post('/ssh/certificates/generate', { ca_id: sshCa.id, cert_type: 'user', principals: ['e2e'], key_type: 'ed25519', validity_seconds: 3600 })

  await page.goto('/')
  for (const id of ['pending_csrs', 'revoked', 'ssh_certificates']) {
    await expect.poll(() => count(page.locator(`.metric-more [data-metric="${id}"] b`).textContent()), { message: id }).toBeGreaterThanOrEqual(1)
  }
  await expect(page.locator('.metric-more [data-metric="pending_csrs"]')).toHaveAttribute('href', '/csrs?tab=pending')
  await expect(page.locator('.metric-more [data-metric="ssh_certificates"]')).toHaveAttribute('href', '/ssh/certificates')
  await page.locator('.metric-more [data-metric="revoked"]').click()
  await expect(page).toHaveURL(/\/certificates\?status=revoked$/)
})

test('overview: the Revocations per day card counts a revocation on its UTC day', async ({ page, api }) => {
  await revokedCert(api)
  const today = new Date().toISOString().slice(0, 10)
  await page.goto('/')
  await expect(page.locator('.sk-card, .sk-metric')).toHaveCount(0)
  // A statistic: folded until asked for
  const unfold = page.locator('#card-unfold-revocations')
  if (await unfold.count()) await unfold.click()
  const card = page.getByRole('region', { name: 'Revocations per day' })
  const revoked = card.getByRole('link', { name: 'Revoked certificates' })
  await expect(revoked).toBeVisible()
  // A card loading above moves the others between press and release: every card has loaded first
  await expect(page.locator('.sk-card, .sk-metric')).toHaveCount(0)
  await expect.poll(() => count(card.locator('.flow-head .fig').textContent())).toBeGreaterThanOrEqual(1)
  await expect.poll(async () => Number(await card.locator(`g[data-day="${today}"]`).getAttribute('data-revoked'))).toBeGreaterThanOrEqual(1)
  await revoked.click()
  await expect(page).toHaveURL(/\/certificates\?status=revoked$/)
})
