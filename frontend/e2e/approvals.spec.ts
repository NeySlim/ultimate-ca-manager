import type { Page } from '@playwright/test'
import { test, expect, createCA, createUser, issueCert, uid, type Api } from './support/fixtures'
import { recordToasts } from './support/toasts'

// The serial as the pages show it
const serialHex = (serial: string) => {
  let hex = BigInt(serial).toString(16).toUpperCase()
  if (hex.length % 2) hex = `0${hex}`
  return hex.match(/../g)!.join(':')
}

async function issued(api: Api, cn: string) {
  const data = await api.get(`/certificates?search=${encodeURIComponent(cn)}&per_page=100`)
  return ((Array.isArray(data) ? data : data.items || data.certificates) as any[]).filter((c) => c.common_name === cn)
}

// A request a policy holds, decided on the Approvals page against the real server: no queue is routed
test('an issuance a policy holds is approved on the Approvals page, and the certificate is issued', async ({ page, api, signIn }) => {
  const ca = await createCA(api)
  // Scoped to this CA: the issuances of the other tests are not held
  await api.post('/policies', { name: uid('approval'), ca_id: ca.id, requires_approval: true, min_approvers: 1, operations: ['issuance'] })
  const operator = await createUser(api, 'operator')
  const { api: own } = await signIn(operator.username, operator.password)
  const cn = `${uid('held')}.example.com`
  const held = await own.post('/certificates', { cn, ca_id: ca.id, validity_days: 90 })
  expect(held).toMatchObject({ approval_required: true, status: 'pending_approval' })
  expect(await issued(api, cn)).toHaveLength(0)

  await page.goto('/approvals')
  const name = new RegExp(`^Approve .*${cn.replace(/\./g, '\\.')}$`)
  await page.getByRole('main').getByRole('button', { name }).click()
  const dialog = page.getByRole('dialog', { name: 'Approve the request' })
  await expect(dialog.getByTestId('decision-list')).toContainText(`#${held.approval_id}`)
  await dialog.getByLabel(/^Reason/).fill('Checked by the end-to-end suite')
  await dialog.getByRole('button', { name: 'Approve', exact: true }).click()
  await expect(dialog).toBeHidden()

  // The request leaves the queue; the server approved it and issued the certificate it held
  await expect(page.getByRole('main').getByRole('button', { name })).toHaveCount(0)
  await expect.poll(async () => (await api.get(`/approvals/${held.approval_id}`)).status).toBe('approved')
  const certs = await issued(api, cn)
  expect(certs).toHaveLength(1)
  expect(certs[0]).toMatchObject({ issuer: `CN=${ca.common_name}`, revoked: false })
})

// The approver reads what will be issued: every name, the one that brought the policy first, whatever the body claims
test('a held request shows every name asked for, and the one its policy covers', async ({ page, api, signIn }) => {
  const ca = await createCA(api)
  const zone = `${uid('prod')}.test`
  const policy = await api.post('/policies', {
    name: uid('names'), ca_id: ca.id, requires_approval: true, min_approvers: 1, operations: ['issuance'],
    rules: { san_restrictions: { dns_pattern: `*.${zone}` } },
  })
  const operator = await createUser(api, 'operator')
  const { api: own } = await signIn(operator.username, operator.password)
  const cn = `${uid('bob')}.sandbox.test`
  const others = Array.from({ length: 1000 }, (_, i) => `n${i}.sandbox.test`)
  const held = await own.post('/certificates', {
    cn, ca_id: ca.id, validity_days: 90, san_dns: [...others, `db.${zone}`], san_ip: ['192.0.2.7'], san_email: ['ops@example.test'],
    organization: 'Example', key_type: 'EC', key_size: '384', override_unique_subject: true,
    common_names: ['harmless.example', 'other.example'], protocol: 'acme', identity: 'harmless', requested_by: 'harmless',
  })

  for (const [width, height] of [[1440, 900], [390, 844]]) {
    await page.setViewportSize({ width, height })
    await page.goto(`/approvals?request=${held.approval_id}`)
    const names = page.getByRole('list', { name: 'Names (1005)' })
    await expect(names.getByRole('listitem')).toHaveCount(100)
    await expect(names.getByRole('listitem').first()).toContainText(`DNS: db.${zone}`)
    await expect(names.getByRole('listitem').first()).toContainText('Covered by the policy')
    await expect(page.getByTestId('approval-names-note')).toContainText(policy.name)
    await expect(page.getByRole('heading', { level: 2 }).filter({ hasText: `${cn}, db.${zone} +1002` })).toBeVisible()
    const object = page.locator('#inspector')
    for (const fact of ['Example', 'EC-P384', 'Exemption requested']) await expect(object).toContainText(fact)
    await expect(page.locator('body')).not.toContainText('harmless')
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  }
})

// Two policies whose approvals do not combine: the form says which names to separate, in the page's words
test('names under two approval groups are refused with both ways out', async ({ api, signIn }) => {
  const ca = await createCA(api)
  const zone = `${uid('zone')}.test`
  const names = []
  for (const [priority, rules] of [[1, { san_restrictions: { dns_pattern: `*.${zone}` } }], [2, {}]] as const) {
    const group = await api.post('/groups', { name: uid('approvers') })
    names.push((await api.post('/policies', {
      name: uid('split'), ca_id: ca.id, requires_approval: true, min_approvers: 1, approval_group_id: group.id, priority, rules, operations: ['issuance'],
    })).name)
  }
  const operator = await createUser(api, 'operator')
  const { page } = await signIn(operator.username, operator.password)
  // What the authority applies (the Key usage row) arrives after the refusal, and pushes it down
  await page.route(/\/api\/v2\/(templates|policies\/effective)\?ca_id=/, async (route) => { await new Promise((done) => setTimeout(done, 2500)); await route.continue() })
  await page.goto('/certificates')
  await page.getByRole('button', { name: 'Issue', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Issue a certificate' })
  await dialog.getByLabel('Authority').selectOption(String(ca.id))
  await dialog.getByLabel('Common name').fill(zone)
  await dialog.getByLabel('Value of alternative name 1').fill(`www.${zone}`)
  await dialog.getByRole('button', { name: 'Review the request' }).click()
  const review = page.getByRole('dialog', { name: 'Review the request' })
  for (const [width, height] of [[1440, 900], [390, 844]]) {
    await page.setViewportSize({ width, height })
    await review.locator('h3').evaluate((title) => title.scrollIntoView())
    await review.getByRole('button', { name: 'Issue the certificate' }).click()
    const refusal = review.getByTestId('issue-error')
    await expect(refusal).toContainText(`(${names[0]}: www.${zone}; ${names[1]}: ${zone})`)
    await expect(refusal).toContainText('or widen a pattern')
    await expect(review.getByTestId('issue-review')).toContainText('keyEncipherment')
    // Read whole without scrolling, above the buttons that stay at the foot
    await expect.poll(async () => {
      const [text, foot] = [await refusal.boundingBox(), await review.locator('.modal-actions').boundingBox()]
      return text!.y >= 0 && text!.y + text!.height <= foot!.y
    }, { message: `the refusal at ${width}px` }).toBe(true)
  }
})

// A fact without a space (the transaction of a SCEP request) keeps to its column beside the open dock
test('a long identifier never runs under the date and the buttons', async ({ page, api, signIn }) => {
  const ca = await createCA(api)
  const policy = await api.post('/policies', {
    name: `${uid('long')}${'x'.repeat(70)}`, ca_id: ca.id, requires_approval: true, min_approvers: 1, operations: ['issuance'] })
  const operator = await createUser(api, 'operator')
  const { api: own } = await signIn(operator.username, operator.password)
  const held = await own.post('/certificates', { cn: `${uid('held')}.example.com`, ca_id: ca.id, validity_days: 90 })
  for (const [width, height] of [[1440, 900], [390, 844]]) {
    await page.setViewportSize({ width, height })
    await page.goto(width === 390 ? '/approvals' : `/approvals?request=${held.approval_id}`)
    const row = page.locator(`[data-work-row="${held.approval_id}"]`)
    await expect(row).toContainText(policy.name)
    const overflow = await row.locator('.work-main').evaluate((el) => {
      const text = document.createRange()
      text.selectNodeContents(el)
      return text.getBoundingClientRect().right - el.getBoundingClientRect().right
    })
    expect(overflow).toBeLessThanOrEqual(1)
  }
})

// PKCS#10, EC P-256: www.test asking for serverAuth, OCSPSigning and codeSigning with ocsp-nocheck; "Terms Sub CA" for the CA bits,
// a path length of 0, the names of corp.test only, OCSPSigning, a policy and a CRL address
const OCSP_CSR = `-----BEGIN CERTIFICATE REQUEST-----
MIIBLzCB1QIBADATMREwDwYDVQQDDAh3d3cudGVzdDBZMBMGByqGSM49AgEGCCqG
SM49AwEHA0IABPiUkgJnaqfk1X8tv2Q9MVnzApA9ZpdgFP52KpahZmsqajzobZXJ
GcsmsUYGzVCy9x0q2irGY8rRZbjKAOQup6mgYDBeBgkqhkiG9w0BCQ4xUTBPMCcG
A1UdJQQgMB4GCCsGAQUFBwMBBggrBgEFBQcDCQYIKwYBBQUHAwMwDwYJKwYBBQUH
MAEFBAIFADATBgNVHREEDDAKggh3d3cudGVzdDAKBggqhkjOPQQDAgNJADBGAiEA
wfSMqWiGq6pkNz2FrdUC/AT+Wlmtw3ON8x8Mxxmi48oCIQDt9FGTlR4EKmQWVYON
oz/49Pyq8j6kFsRZljbWV1sKdw==
-----END CERTIFICATE REQUEST-----`
const CA_CSR = `-----BEGIN CERTIFICATE REQUEST-----
MIIBbzCCARYCAQAwFzEVMBMGA1UEAwwMVGVybXMgU3ViIENBMFkwEwYHKoZIzj0C
AQYIKoZIzj0DAQcDQgAE5CktdXO8evElGiPWZtFBJjOcfevNjuWqT9msN7Ue8rnM
8Hc6h49fco6TUNdfclUi/BbwtdMncN2MO5bdl5qJB6CBnDCBmQYJKoZIhvcNAQkO
MYGLMIGIMBIGA1UdEwEB/wQIMAYBAf8CAQAwEwYDVR0lBAwwCgYIKwYBBQUHAwkw
GwYDVR0eAQH/BBEwD6ANMAuCCWNvcnAudGVzdDAWBgNVHSAEDzANMAsGCSsGAQQB
ho0fAjAoBgNVHR8EITAfMB2gG6AZhhdodHRwOi8vdGhlaXIudGVzdC94LmNybDAK
BggqhkjOPQQDAgNHADBEAiA8obgG+2225t6lE/cgx/0kaYNSKn8eNnzHraYka3c2
nwIgNZ4xM7vIcAYyQXiF1/xAelphtF0kVQivhgECFscZmmQ=
-----END CERTIFICATE REQUEST-----`

// The approver reads what will be issued, from the issuance itself, in the panel and again in the decision window
for (const [kind, csr, body] of [
  ['ocsp', OCSP_CSR, { cert_type: 'server' }], ['ca', CA_CSR, { cert_type: 'intermediate_ca' }],
] as const) {
  test(`a held CSR tells its approver what will be issued (${kind})`, async ({ page, api, signIn }) => {
    const ca = await createCA(api)
    await api.post('/policies', { name: uid('terms'), ca_id: ca.id, requires_approval: true, min_approvers: 1, operations: ['issuance'] })
    const operator = await createUser(api, 'operator')
    const { api: own } = await signIn(operator.username, operator.password)
    const stored = await own.post('/csrs/upload', { name: uid('terms'), pem: csr })
    const held = await own.post(`/csrs/${stored.id}/sign`, { ca_id: ca.id, validity_days: 90, ...body })
    const shots = process.env.UCM_E2E_CAPTURES

    for (const [width, height] of [[1440, 900], [390, 844]]) {
      await page.setViewportSize({ width, height })
      await page.goto(`/approvals?request=${held.approval_id}`)
      const panel = page.locator('#inspector')
      await expect(panel.getByRole('heading', { name: 'What will be issued' })).toBeVisible()
      await expect(panel.locator('.badge.warn', { hasText: 'OCSP response signing' })).toBeVisible()
      if (kind === 'ca') {
        await expect(panel.getByTestId('terms-ca')).toContainText('This request is for an intermediate CA certificate.')
        for (const fact of ['None: end-entity certificates only', 'corp.test', '1.3.6.1.4.1.99999.2', 'http://their.test/x.crl']) await expect(panel).toContainText(fact)
      } else {
        await expect(panel.locator('.badge.warn', { hasText: 'Code signing' })).toBeVisible()
        await expect(panel).toContainText('Clients will not check it (ocsp-nocheck)')
        await expect(panel.getByTestId('terms-ca')).toHaveCount(0)
      }
      if (shots) await page.screenshot({ path: `${shots}/${kind}-panel-${width}.png` })
      await panel.getByRole('button', { name: /^Approve / }).click()
      const dialog = page.getByRole('dialog', { name: 'Approve the request' })
      const terms = dialog.getByTestId('decision-terms')
      await expect(terms).toContainText(ca.common_name)
      await expect(terms).toContainText('OCSP response signing')
      await expect(dialog.getByTestId('decision-names')).toContainText('Names (')
      await expect(dialog.getByTestId('decision-confirm')).toBeEnabled()
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
      if (shots) await page.screenshot({ path: `${shots}/${kind}-window-${width}.png` })
      await dialog.getByRole('button', { name: 'Cancel' }).click()
    }

    await page.locator('#inspector').getByRole('button', { name: /^Approve / }).click()
    const answered = page.waitForResponse((r) => r.url().endsWith(`/approvals/${held.approval_id}/approve`))
    await page.getByRole('dialog', { name: 'Approve the request' }).getByTestId('decision-confirm').click()
    expect((await (await answered).json()).data.certificate_issued).toBe(true)
    const { request_summary: decided } = await api.get(`/approvals/${held.approval_id}`)
    expect(decided.terms.kind).toBe(kind === 'ca' ? 'ca' : 'leaf')
  })
}

test('a grouped decision warns of each request, with its names', async ({ page, api, signIn }) => {
  const ca = await createCA(api)
  await api.post('/policies', { name: uid('group'), ca_id: ca.id, requires_approval: true, min_approvers: 1, operations: ['issuance'] })
  const operator = await createUser(api, 'operator')
  const { api: own } = await signIn(operator.username, operator.password)
  const held = []
  for (const [csr, body] of [[OCSP_CSR, { cert_type: 'server' }], [CA_CSR, { cert_type: 'intermediate_ca' }]] as const) {
    const stored = await own.post('/csrs/upload', { name: uid('group'), pem: csr })
    held.push((await own.post(`/csrs/${stored.id}/sign`, { ca_id: ca.id, validity_days: 90, ...body })).approval_id)
  }
  const shots = process.env.UCM_E2E_CAPTURES
  for (const [width, height] of [[1440, 900], [390, 844]]) {
    await page.setViewportSize({ width, height })
    await page.goto('/approvals')
    for (const id of held) await page.locator(`#work-sel-${id}`).check()
    await page.getByRole('group', { name: 'Bulk actions' }).getByRole('button', { name: /Approve/ }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByTestId('decision-confirm')).toBeEnabled()
    await expect(dialog.getByTestId('terms-ca')).toHaveCount(1)
    await expect(dialog.getByTestId('decision-names')).toHaveCount(2)
    if (shots) await page.screenshot({ path: `${shots}/group-window-${width}.png` })
    await dialog.getByRole('button', { name: 'Cancel' }).click()
  }
})

// The queue drawn from a stored answer: no device enrols here
test('a waiting SCEP request says what it will issue', async ({ page, api }) => {
  await api.get('/approvals/stats') // signs the page in
  const row = { id: 5, status: 'pending', subject: 'CN=device.test', transaction_id: '8F2C11D09A7B4410', created_at: '2026-12-27T10:00:00Z',
    ca_refid: 'x', profile_id: null, held_by: null, names: ['CN:device.test', 'DNS:device.test', 'DNS:other.test'] }
  const terms = { digest: 'd1', kind: 'leaf', cert_type: null, subject: 'CN=device.test', names: row.names, key_type: 'EC-P256', signature_algorithm: 'sha256_rsa',
    key_usage: [], key_usage_as_usual: true, extensions: [], critical: [], validity_seconds: 365 * 86400, no_expiry: false, ends_with_ca: false, fixed_end: false,
    extended_key_usage: [{ oid: '1.3.6.1.5.5.7.3.2', name: 'clientAuth', sensitive: false }, { oid: '1.3.6.1.5.5.7.3.3', name: 'codeSigning', sensitive: true }] }
  await page.route(/\/api\/v2\/scep\/requests(\?|$)/, (route) => route.fulfill({ json: { data: [row], meta: { total: 1 } } }))
  await page.route(/\/api\/v2\/scep\/requests\/5$/, (route) => route.fulfill({ json: { data: { ...row, terms, terms_error: null } } }))
  const shots = process.env.UCM_E2E_CAPTURES
  for (const [width, height] of [[1440, 900], [390, 844]]) {
    await page.setViewportSize({ width, height })
    await page.goto('/scep-config?tab=requests&item=5')
    const panel = page.locator('#inspector')
    await expect(panel.getByTestId('scep-terms')).toContainText('TLS client')
    await expect(panel.locator('.badge.warn', { hasText: 'Code signing' })).toBeVisible()
    await expect(panel.getByRole('button', { name: 'Approve' })).toBeEnabled()
    if (shots) await page.screenshot({ path: `${shots}/scep-panel-${width}.png` })
  }
})

// A sub-CA and a cross-certificate are issuances of the CA that signs: held, read, then made by the decision
test('a sub-CA and a cross-certificate wait for approval, and exist once approved', async ({ page, api, signIn }) => {
  test.slow()
  const ca = await createCA(api)
  const other = await createCA(api)
  const policy = await api.post('/policies', { name: uid('sub-ca'), ca_id: ca.id, requires_approval: true, min_approvers: 1, operations: ['issuance'] })
  const operator = await createUser(api, 'operator')
  const { page: own } = await signIn(operator.username, operator.password)
  const shots = process.env.UCM_E2E_CAPTURES
  const captured = async (from: Page, name: string) => {
    for (const [width, height] of [[390, 844], [1440, 900]]) {
      await from.setViewportSize({ width, height })
      expect(await from.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
      if (shots) await from.screenshot({ path: `${shots}/${name}-${width}.png` })
    }
  }
  const sub = uid('sub')

  await own.goto('/cas')
  await own.getByRole('button', { name: 'Create CA', exact: true }).click()
  let dialog = own.getByTestId('create-ca-dialog')
  await dialog.getByLabel('Common name (CN)').fill(sub)
  await dialog.getByLabel('Type', { exact: true }).selectOption('intermediate')
  await dialog.getByLabel('Parent CA').selectOption(String(ca.id))
  await dialog.getByRole('button', { name: 'Create CA' }).click()
  // A passing message is drawn in the open dialog too, with the same role
  await expect(dialog.locator('.result-copy')).toContainText(policy.name)
  await captured(own, 'create-ca-held')
  const listed = async () => { const l = await api.get('/cas'); return ((Array.isArray(l) ? l : l.items || l.cas) as any[]).filter((c) => c.common_name === sub) }
  expect(await listed()).toHaveLength(0)
  await dialog.getByRole('button', { name: 'View the request' }).click()
  await expect(own).toHaveURL(/\/approvals\?id=\d+/)
  await expect(own.locator('#inspector').getByTestId('terms-ca')).toBeVisible()
  const creation = Number(new URL(own.url()).searchParams.get('id'))

  await own.goto(`/cas?authority=${other.id}`)
  await own.getByRole('button', { name: 'Cross-sign', exact: true }).click()
  dialog = own.getByTestId('cross-sign-dialog')
  await dialog.getByRole('combobox').selectOption(String(ca.id))
  await dialog.getByRole('button', { name: 'Cross-sign', exact: true }).click()
  await expect(dialog.locator('.result-copy')).toContainText(policy.name)
  await captured(own, 'cross-sign-held')

  // The assistant stops on the issuing CA, with the way to its request
  await own.goto('/cas')
  await own.getByRole('button', { name: 'Set up a PKI' }).click()
  dialog = own.getByRole('dialog', { name: 'Set up a PKI' })
  await dialog.getByRole('button', { name: 'Next' }).click()
  await dialog.getByRole('combobox').first().selectOption(String(ca.id))
  await dialog.getByRole('button', { name: 'Update the CA' }).click()
  await dialog.getByLabel('Common name (CN)').fill(uid('issuing'))
  await dialog.getByRole('button', { name: 'Create the issuing CA' }).click()
  await expect(dialog.getByTestId('pki-wizard-held')).toContainText(policy.name)
  await expect(dialog.getByTestId('pki-wizard-held').getByRole('link')).toHaveAttribute('href', /approvals\?id=/)
  await captured(own, 'wizard-held')

  await page.goto(`/approvals?request=${creation}`)
  const panel = page.locator('#inspector')
  await expect(panel.getByTestId('terms-ca')).toContainText('intermediate CA certificate')
  await expect(panel).toContainText(sub)
  await captured(page, 'request-sub-ca')
  await panel.getByRole('button', { name: 'Approve' }).click()
  const decision = page.getByRole('dialog', { name: 'Approve the request' })
  await decision.getByLabel(/^Reason/).fill('Checked by the end-to-end suite')
  await captured(page, 'decide-sub-ca')
  await decision.getByRole('button', { name: 'Approve', exact: true }).click()
  await expect(decision).toBeHidden()
  await expect.poll(async () => (await listed()).map((c) => c.issuer)).toEqual([`CN=${ca.common_name}`])

  const cross = (await api.get('/approvals?status=pending')).find((r: any) => r.request_type === 'cross_signing' && r.policy_name === policy.name)
  await page.goto(`/approvals?request=${cross.id}`)
  await expect(panel.getByTestId('issued-terms')).toContainText(/Fingerprint of the certified key/)
  await captured(page, 'request-cross')
})

// The account is deleted: its open request is cancelled with the reason, its decided one still reads
test('the requests of a deleted account stay readable', async ({ page, api, signIn }) => {
  const ca = await createCA(api)
  const policy = await api.post('/policies', { name: uid('evidence'), ca_id: ca.id, requires_approval: true, min_approvers: 1, operations: ['issuance'] })
  const operator = await createUser(api, 'operator')
  const { api: own } = await signIn(operator.username, operator.password)
  const [decided, open] = [
    await own.post('/certificates', { cn: `${uid('decided')}.example.com`, ca_id: ca.id, validity_days: 30 }),
    await own.post('/certificates', { cn: `${uid('open')}.example.com`, ca_id: ca.id, validity_days: 30 })]
  await api.post(`/approvals/${decided.approval_id}/approve`, { comment: 'Checked by the suite' })
  await page.goto('/users')
  const shots = process.env.UCM_E2E_CAPTURES
  // The list shows 25 accounts a page, by name: the one of this test may be on the next
  await page.getByPlaceholder('Name, username, email…').fill(operator.username)
  await page.getByText(operator.username, { exact: true }).first().click()
  await page.locator('#inspector').getByRole('button', { name: /^Other actions/ }).click()
  await page.getByRole('menuitem', { name: 'Delete' }).click()
  const dialog = page.getByRole('dialog').or(page.getByRole('alertdialog')).last()
  await expect(dialog).toContainText('Its open approval requests are cancelled')
  if (shots) await page.screenshot({ path: `${shots}/delete-user-1440.png` })
  await dialog.getByRole('button', { name: 'Delete' }).click()
  await expect.poll(async () => (await api.get(`/approvals/${open.approval_id}`)).status).toBe('cancelled')
  for (const id of [decided.approval_id, open.approval_id]) {
    await page.goto(`/approvals?request=${id}`)
    await expect(page.locator('#inspector')).toContainText(operator.username)
    await expect(page.locator('#inspector')).toContainText(policy.name)
  }
  await page.locator('#inspector').getByRole('button', { name: 'Log', exact: true }).or(page.locator('#inspector').getByRole('tab', { name: 'Log' })).first().click()
  await expect(page.locator('#inspector')).toContainText('The account that made this request was deleted')
  for (const [width, height] of [[390, 844], [1440, 900]]) {
    await page.setViewportSize({ width, height })
    if (shots) await page.screenshot({ path: `${shots}/cancelled-request-${width}.png` })
  }
})

// A renewed certificate whose revocation a policy holds: neither the renewal nor the request goes round the approver
test('the previous versions of a certificate fall with the revocation its approver read', async ({ page, api, signIn }) => {
  const ca = await createCA(api)
  const cert = await issueCert(api, ca.id)
  await api.post(`/certificates/${cert.id}/renew`, { old_certificate: 'keep' })
  const policy = await api.post('/policies', { name: uid('two-eyes'), ca_id: ca.id, requires_approval: true, min_approvers: 1, operations: ['revocation'] })
  const operator = await createUser(api, 'operator')
  const { page: theirs } = await signIn(operator.username, operator.password)
  const shot = async (where: Page, name: string) => {
    if (process.env.UCM_E2E_SHOTS) await where.screenshot({ path: `${process.env.UCM_E2E_SHOTS}/${name}-${where.viewportSize()?.width}.png`, scale: 'css' })
  }
  const old = serialHex(cert.serial_number)

  for (const [width, height] of [[390, 844], [1440, 900]]) {
    await theirs.setViewportSize({ width, height })
    await theirs.goto(`/certificates?item=${cert.id}`)
    const dock = theirs.locator('#inspector')
    await dock.getByRole('button', { name: 'Renew', exact: true }).click()
    const renewal = theirs.getByRole('dialog', { name: `Renew ${cert.common_name}` })
    await expect(renewal.getByLabel('Previous version')).toBeDisabled()
    await expect(renewal.getByTestId('old-certificate-effect')).toContainText(`Policy ${policy.name} submits revocations to approval`)
    await shot(theirs, 'renew-held')
    // An exposed key: from there to its revocation, the reason already chosen
    await renewal.getByRole('button', { name: 'Revoke it instead' }).click()
    const revocation = theirs.getByTestId('revoke-dialog')
    await expect(revocation.getByTestId('revoke-reason')).toHaveValue('keyCompromise')
    const box = revocation.getByRole('checkbox', { name: /previous version/ })
    await expect(box).toBeChecked()
    await expect(box).toBeDisabled()
    await shot(theirs, 'revoke-held')
  }
  await theirs.getByTestId('revoke-dialog').getByTestId('revoke-reason').selectOption('superseded')
  await theirs.getByTestId('revoke-dialog').locator('[data-confirm-revoke]').click()
  await expect(theirs.getByTestId('revoke-dialog')).toBeHidden()
  let held: any
  await expect.poll(async () => {
    held = (await api.get('/approvals?status=pending')).find((r: any) => r.request_summary?.certificate_id === cert.id || r.certificate_id === cert.id)
    return held?.request_type
  }).toBe('revocation')

  for (const [width, height] of [[390, 844], [1440, 900]]) {
    await page.setViewportSize({ width, height })
    await page.goto(`/approvals?request=${held.id}`)
    await expect(page.locator('#inspector').getByTestId('approval-previous-versions')).toContainText(old)
    await shot(page, 'approval-previous')
    await page.locator('#inspector').getByRole('button', { name: /^Approve / }).click()
    await expect(page.getByRole('dialog', { name: 'Approve the request' }).getByTestId('approval-previous-versions')).toContainText(old)
    await shot(page, 'decision-previous')
  }
  const toasts = await recordToasts(page)
  await page.getByRole('dialog', { name: 'Approve the request' }).getByRole('button', { name: 'Approve', exact: true }).click()
  await expect.poll(async () => (await toasts()).join('\n')).toContain(`Previous versions revoked with it: ${old}`)
  expect((await api.get(`/certificates/${cert.id}/versions`))[0]).toMatchObject({ revoked: true, revoke_reason: 'superseded' })
})
