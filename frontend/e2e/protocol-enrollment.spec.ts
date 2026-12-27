import type { APIRequestContext, Page } from '@playwright/test'
import { test, expect, createCA, seedOnce, uid, type Api } from './support/fixtures'
import { AcmeClient } from './support/acme'
import { csrDer, scepRequest } from './support/pki'

// ACME, EST and SCEP enrolments made by a client against the real server, then read where the
// interface shows them: the protocol's own lists and the certificate's inspector

async function openCertificate(page: Page, cn: string) {
  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(cn)
  await page.getByRole('main').getByRole('button', { name: cn, exact: true }).click()
  const panel = page.locator('#inspector')
  await expect(panel.getByRole('heading', { name: cn })).toBeVisible()
  return panel
}

const origin = (panel) => panel.locator('.row', { has: panel.page().locator('dt', { hasText: /^Origin \/ template$/ }) }).locator('dd')

async function issued(api: Api, cn: string) {
  const data = await api.get(`/certificates?search=${encodeURIComponent(cn)}&per_page=100`)
  return ((Array.isArray(data) ? data : data.items || data.certificates) as any[]).filter((c) => c.common_name === cn)
}

test('ACME: an order finalized by a client shows in the local orders and accounts, and its certificate as ACME', async ({ page, api, request, baseURL }) => {
  const ca = await createCA(api)
  // A local domain of its own, auto-approved: its orders are ready without a challenge (#69)
  const zone = `${uid('acme')}.test`
  await api.post('/acme/local-domains', { domain: zone, issuing_ca_id: ca.id, auto_approve: true })
  const domain = `www.${zone}`
  const email = `${uid('acme-contact')}@example.com`
  const { accountUrl } = await new AcmeClient(request, baseURL!).issue(domain, email, csrDer(domain))

  await page.goto('/acme?tab=localorders')
  const row = page.getByRole('main').getByRole('row').filter({ hasText: domain })
  await expect(row).toContainText('Valid')
  await row.getByRole('button', { name: domain, exact: true }).click()
  const dock = page.locator('#inspector')
  await expect(dock.getByRole('heading', { name: domain })).toBeVisible()
  await expect(dock).toContainText(accountUrl.split('/').pop()!)

  await page.goto('/acme')
  await page.getByRole('main').getByRole('searchbox').fill(email)
  await expect(page.getByRole('main').getByRole('row').filter({ hasText: email })).toHaveCount(1)

  const [cert] = await issued(api, domain)
  expect(cert).toMatchObject({ source: 'acme', issuer: `CN=${ca.common_name}` })
  await expect(origin(await openCertificate(page, domain))).toHaveText(/^Local ACME/)
})

const EST_USER = 'e2e-est-client'
const EST_PASSWORD = 'E2e!est!client!Qz9'

async function estEnroll(api: Api, request: APIRequestContext, csr: Buffer) {
  const ca = await seedOnce('est-ca', () => createCA(api))
  await api.patch('/est/config', { enabled: true, ca_id: ca.id, username: EST_USER, password: EST_PASSWORD })
  return request.post('/.well-known/est/simpleenroll', {
    headers: {
      Authorization: `Basic ${Buffer.from(`${EST_USER}:${EST_PASSWORD}`).toString('base64')}`,
      'Content-Type': 'application/pkcs10', 'Content-Transfer-Encoding': 'base64',
    },
    data: csr.toString('base64'),
  })
}

// The EST server has one configuration, its credentials included: the only two tests that write
// them run one after the other in this file, so neither changes them under the other
test.describe('EST, the one server configuration', () => {
  test.describe.configure({ mode: 'serial' })

  test('EST: a configuration saved on screen is read back', async ({ page, api }) => {
    await page.goto('/est-config')
    await page.getByRole('tablist', { name: 'View' }).getByRole('tab', { name: 'Settings' }).click()
    const enable = page.getByRole('checkbox', { name: /Enable EST Server/ })
    if (!(await enable.isChecked())) await enable.click()
    const user = uid('est').replace(/-/g, '')
    await page.getByLabel('Username').fill(user)
    // A Basic username is saved with its password (3.11)
    await page.getByLabel('Password', { exact: true }).fill('e2e-est-Pw81')
    await page.locator('#settings-save').click()
    await expect.poll(async () => JSON.stringify(await api.get('/est/config'))).toContain(user)

    await page.reload()
    await expect(page.getByLabel('Username')).toHaveValue(user)
  })

  test('EST: a certificate enrolled by a client is listed with its EST origin', async ({ page, api, request }) => {
    const cn = `${uid('est')}.example.com`
    const r = await estEnroll(api, request, csrDer(cn))
    expect(r.status(), await r.text()).toBe(200)
    expect(r.headers()['content-type']).toContain('application/pkcs7-mime')

    const [cert] = await issued(api, cn)
    expect(cert).toMatchObject({ source: 'est' })
    await expect(origin(await openCertificate(page, cn))).toHaveText(/^EST/)
  })
})

test('SCEP: a request without challenge waits in the requests, is approved there, and its certificate is issued', async ({ page, api, request }) => {
  const ca = await createCA(api)
  const slug = uid('scep').toLowerCase()
  // A profile of its own: no challenge and no automatic approval, so the request waits for an operator
  await api.post('/scep/profiles', { name: slug, url_slug: slug, ca_id: ca.id, auto_approve: false })
  const caPem = (await api.bytes('POST', `/cas/${ca.id}/export`, { format: 'pem' })).toString('utf8')
  const cn = `${uid('scep-device')}.example.com`
  const { message, transactionId } = scepRequest(caPem, cn)
  const r = await request.post(`/scep/${slug}/pkiclient.exe?operation=PKIOperation`, {
    headers: { 'Content-Type': 'application/x-pki-message' }, data: message,
  })
  expect(r.status(), await r.text()).toBe(200)

  await page.goto('/scep-config?tab=requests')
  await page.getByRole('main').getByRole('searchbox').fill(cn)
  const row = page.getByRole('main').getByRole('row').filter({ hasText: cn })
  await expect(row).toContainText('Pending')
  await row.getByRole('button').first().click()
  const dock = page.locator('#inspector')
  await expect(dock).toContainText(transactionId)
  await dock.getByRole('button', { name: 'Approve', exact: true }).click()
  await expect(row).toContainText('Approved')

  const [cert] = await issued(api, cn)
  expect(cert).toMatchObject({ source: 'scep', issuer: `CN=${ca.common_name}` })
  await expect(origin(await openCertificate(page, cn))).toHaveText(/^SCEP/)
})

test('SCEP: a request a policy holds shows its names and that policy in the requests', async ({ page, api, request }) => {
  const ca = await createCA(api)
  const [slug, zone] = [uid('scep').toLowerCase(), `${uid('zone').toLowerCase()}.test`]
  await api.post('/scep/profiles', { name: slug, url_slug: slug, ca_id: ca.id, auto_approve: false })
  const policy = await api.post('/policies', {
    name: uid('scep-policy'), ca_id: ca.id, requires_approval: true, min_approvers: 1, operations: ['issuance'],
    rules: { san_restrictions: { dns_pattern: `*.${zone}` } },
  })
  const caPem = (await api.bytes('POST', `/cas/${ca.id}/export`, { format: 'pem' })).toString('utf8')
  const cn = `device.${zone}`
  const r = await request.post(`/scep/${slug}/pkiclient.exe?operation=PKIOperation`, {
    headers: { 'Content-Type': 'application/x-pki-message' }, data: scepRequest(caPem, cn).message,
  })
  expect(r.status(), await r.text()).toBe(200)

  await page.goto('/scep-config?tab=requests')
  await page.getByRole('main').getByRole('searchbox').fill(cn)
  const row = page.getByRole('main').getByRole('row').filter({ hasText: cn })
  await row.getByRole('button').first().click()
  const dock = page.locator('#inspector')
  await expect(dock.getByRole('list', { name: /^Names \(/ }).getByRole('listitem').first()).toContainText(`CN: ${cn}`)
  await expect(dock.getByRole('list', { name: /^Names \(/ })).toContainText('Covered by the policy')
  await expect(dock.getByTestId('approval-names-note')).toContainText(policy.name)
  await dock.getByRole('button', { name: 'Approve', exact: true }).click()
  await expect(row).toContainText('Approved')
  expect(await issued(api, cn)).toHaveLength(1)
})
