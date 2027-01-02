import { request as requests, type APIRequestContext, type Page } from '@playwright/test'
import { test, expect, uid, createCA, createUser, issueCert, type Api } from './support/fixtures'

// What `osslsigncode extract-data -h sha256` writes for a PE file, around its 32 octets of digest
const signingRequest = (digest: string) => Buffer.from(
  '30819306092a864886f70d010702a0818530818202010131003079060a2b060104018237020104a06b30693034060a2b06010401823702010f302603020780a020a21e801c003c003c003c004f00620073006f006c006500740065003e003e003e3031300d060960864801650304020105000420'
  + `${digest}3100`, 'hex').toString('base64')

const dock = (page: Page) => page.locator('#inspector')
const dialog = (page: Page) => page.locator('dialog[open]').last()

/** A certificate in force is revoked before it is deleted. */
async function dropCertificate(api: Api, id: number) {
  await api.post(`/certificates/${id}/revoke`, { reason: 'superseded' })
  await api.del(`/certificates/${id}`)
}

/** The time-stamping service of the instance, turned on with its own certificate; returns how to put it back. */
async function enableTimestamps(api: Api, caId: number) {
  const before = await api.get('/tsa/config')
  const issued = await api.post('/tsa/signer-certificate', { ca_id: caId, select: true })
  await api.patch('/tsa/config', { enabled: true })
  return async () => {
    await api.patch('/tsa/config', { enabled: before.enabled, signer_cert_refid: before.signer_cert_refid || null })
    await dropCertificate(api, issued.certificate.id)
  }
}

// One after the other: both turn on the one time-stamping service of the instance
test.describe.configure({ mode: 'default' })

// The form offers what the server accepts, in the spelling of its key types
for (const [label, keyOf] of [['RSA 3072', { key_type: 'RSA', key_size: 3072 }], ['ECDSA P-256', { key_type: 'ECDSA', key_size: 256 }]] as const) {
  test(`${label}: a profile, its key, a signature, the journal, then the emergency stop (#537)`, async ({ api, signIn, baseURL }) => {
    const ca = await createCA(api)
    const undo: (() => Promise<unknown>)[] = [() => api.del(`/cas/${ca.id}`)]
    let ci: APIRequestContext | undefined
    try {
      const certificate = await issueCert(api, ca.id, { cn: uid('Acme Software'), cert_type: 'code_signing', ...keyOf })
      undo.push(() => dropCertificate(api, certificate.id))
      undo.push(await enableTimestamps(api, ca.id))
      const account = await createUser(api, 'admin')
      undo.push(() => api.del(`/users/${account.id}`))
      const { page } = await signIn(account.username, account.password)
      const name = uid('release')

      // The profile, from the page
      await page.goto('/code-signing')
      await page.getByRole('button', { name: /^(New profile|Create a profile)$/ }).click()
      await dialog(page).getByLabel('Name', { exact: true }).fill(name)
      await expect(dialog(page).locator(`#cs-certificate option[value="${certificate.refid}"]`)).toContainText(label)
      await dialog(page).locator('#cs-certificate').selectOption(certificate.refid)
      await dialog(page).getByRole('button', { name: 'Create the profile' }).click()
      await expect(dock(page).getByRole('heading', { name })).toBeVisible()
      await expect(page).toHaveURL(/\?item=\d+/)
      const id = new URL(page.url()).searchParams.get('item')
      undo.push(async () => { if (await api.status('GET', `/code-signing/profiles/${id}`) === 200) await api.del(`/code-signing/profiles/${id}`) })
      await expect(dock(page).getByText('Active', { exact: true })).toBeVisible()

      // Its key, shown once
      await dock(page).getByRole('button', { name: 'New key' }).click()
      await dialog(page).getByLabel('Key Name').fill('Release pipeline')
      await dialog(page).getByRole('button', { name: 'Create Key' }).click()
      await dialog(page).locator('input[type="password"]').fill(account.password)
      await dialog(page).getByRole('button', { name: 'Confirm' }).click()
      const key = await page.locator('#cs-key-value').inputValue()
      expect(key.length).toBeGreaterThan(20)
      await expect(page.getByTestId('code-signing-ci-step')).toContainText(`${baseURL}/api/v2/code-signing/sign`)
      await page.keyboard.press('Escape')
      await expect(page.locator('#cs-key-value')).toHaveCount(0)
      await expect(dock(page).getByText('Release pipeline')).toBeVisible()

      // The CI signs with that key alone
      ci = await requests.newContext({ baseURL, ignoreHTTPSErrors: true })
      const digest = [...crypto.getRandomValues(new Uint8Array(32))].map((b) => b.toString(16).padStart(2, '0')).join('')
      const sign = () => ci!.post('/api/v2/code-signing/sign', { headers: { 'X-API-Key': key }, data: { profile: name, request: signingRequest(digest), file_name: 'setup.exe' } })
      const signed = await sign()
      expect(signed.status(), await signed.text()).toBe(200)

      // The journal, found by the digest of the file
      await page.goto('/code-signing?tab=signatures')
      await page.getByLabel('Search by file digest').fill(digest.toUpperCase())
      const line = page.getByRole('row').filter({ hasText: 'setup.exe' })
      await expect(line).toHaveCount(1)
      await expect(line).toContainText(name)
      await expect(line).toContainText('Signed')
      await line.getByRole('button', { name: 'setup.exe', exact: true }).click()
      await expect(dock(page).getByText('Given by the CI, not verified')).toBeVisible()

      const reference = await dock(page).locator('.code-value .val').filter({ hasText: /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/ }).innerText()

      // The key names itself by the same reference, and its link finds that line
      await page.goto(`/code-signing?item=${id}`)
      await expect(dock(page).getByText(reference)).toBeVisible()
      await dock(page).getByRole('link', { name: 'Signatures of Release pipeline' }).click()
      await expect(page).toHaveURL(new RegExp(`key=${reference}`))
      await expect(line).toHaveCount(1)

      // The certificate says it, and its key is not offered
      await page.goto(`/certificates/${certificate.id}`)
      await expect(page.getByRole('link', { name, exact: true })).toBeVisible()
      await expect(page.getByRole('link', { name: '1 file signed' })).toBeVisible()

      // The emergency stop: one gesture, and the same key signs nothing more
      await page.goto(`/code-signing?item=${id}`)
      await dock(page).getByRole('button', { name: 'Disable', exact: true }).click()
      await expect(dock(page).getByText('Disabled', { exact: true })).toBeVisible()
      const refused = await sign()
      expect(refused.status()).toBe(403)
      expect((await refused.json()).details.reason).toBe('profile_disabled')
    } finally {
      await ci?.dispose()
      for (const step of undo.reverse()) await step()
    }
  })
}

test('an auditor reads the profiles and the journal, and is offered no action (#537)', async ({ api, signIn }) => {
  const account = await createUser(api, 'auditor')
  try {
    const { page } = await signIn(account.username, account.password)
    await page.goto('/code-signing')
    await expect(page.getByRole('heading', { level: 1, name: 'Code Signing' })).toBeVisible()
    await expect(page.getByRole('button', { name: /New profile|Create a profile/ })).toHaveCount(0)
    await page.getByRole('tab', { name: 'Signatures' }).or(page.getByRole('button', { name: 'Signatures' })).first().click()
    await expect(page).toHaveURL(/tab=signatures/)
    await expect(page.getByLabel('Search by file digest')).toBeVisible()
  } finally {
    await api.del(`/users/${account.id}`)
  }
})
