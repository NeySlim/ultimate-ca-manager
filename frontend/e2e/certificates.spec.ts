import { test, expect, createCA, issueCert, uid, derHasSerial, pemBody } from './support/fixtures'
import { readFileSync } from 'node:fs'

async function findCerts(api, cn: string) {
  const data = await api.get(`/certificates?search=${encodeURIComponent(cn)}&per_page=100`)
  return ((Array.isArray(data) ? data : data.items || data.certificates) as any[]).filter(c => c.common_name === cn)
}

async function openInInspector(page, cn: string) {
  await page.goto('/certificates')
  // Other tests issue certificates at the same time: the list is searched down to this one
  await page.getByRole('main').getByRole('searchbox').fill(cn)
  // The name is the button that opens the row; the row's other controls carry the name too
  await page.getByRole('main').getByRole('button', { name: cn, exact: true }).click()
  // The zone's inspector (the mockup's #inspector): its heading names the certificate
  const panel = page.locator('#inspector')
  await expect(panel.getByRole('heading', { name: cn })).toBeVisible()
  return panel
}

// Actions other than Export and Renew sit in the heading's « … » menu
async function moreAction(page, panel, cn: string, name: string) {
  await panel.getByRole('button', { name: `Other actions for ${cn}` }).click()
  await page.getByTestId('action-menu').getByRole('menuitem', { name, exact: true }).click()
}

// The inspector writes a serial number as octets in hexadecimal; the API gives it in decimal
const serialHex = (serial: string) => {
  let hex = BigInt(serial).toString(16).toUpperCase()
  if (hex.length % 2) hex = `0${hex}`
  return hex.match(/../g)!.join(':')
}

test('a certificate issued on screen is signed by the chosen CA', async ({ page, api }) => {
  const ca = await createCA(api)
  const cn = `${uid('web')}.example.com`
  await page.goto('/certificates')
  await page.getByRole('button', { name: 'Issue', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Issue a certificate' })
  await dialog.getByLabel('Authority').selectOption(String(ca.id))
  await dialog.getByLabel('Common name (CN)').fill(cn)
  // Two steps: Configure, then Review, where alone the certificate is issued
  await dialog.getByRole('button', { name: 'Review the request' }).click()
  const review = page.getByRole('dialog', { name: 'Review the request' })
  await expect(review.getByRole('heading', { name: cn })).toBeVisible()
  await review.getByRole('button', { name: 'Issue the certificate' }).click()
  // The result screen of the Atelier, then the certificate on demand
  const result = page.getByRole('dialog', { name: 'Issuance complete' })
  await expect(result.getByRole('heading', { name: 'Certificate issued' })).toBeVisible()
  await result.getByRole('button', { name: 'View the certificate' }).click()
  await expect(result).toBeHidden()

  // The certificate opens in the inspector, its tab named after it; the search finds its row in the list
  await expect(page.locator('#inspector').getByRole('heading', { name: cn })).toBeVisible()
  await page.getByRole('main').getByRole('searchbox').fill(cn)
  await expect(page.getByRole('region', { name: 'Certificates table' }).getByRole('button', { name: cn, exact: true })).toBeVisible()
  const [cert] = await findCerts(api, cn)
  expect(cert).toMatchObject({ issuer: `CN=${ca.common_name}`, revoked: false })
})

test('the inspector shows the certificate the row names', async ({ page, api }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  const panel = await openInInspector(page, cert.common_name)
  await expect(panel.getByText(serialHex(cert.serial_number), { exact: false }).first()).toBeVisible()
  await panel.getByRole('tab', { name: 'Extensions', exact: true }).click()
  await expect(panel).toContainText(new RegExp(`DNS:\\s*${cert.common_name.replace(/\./g, '\\.')}`))
})

test('a certificate chosen in the search on another page opens in the Certificates dock', async ({ page, api }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  await page.goto('/cas')
  // A Ctrl K pressed before the session is checked waits for it; the palette then opens
  await expect(page.getByRole('heading', { name: 'Authorities', level: 1 })).toBeVisible()
  await page.keyboard.press('Control+k')
  const palette = page.getByTestId('command-palette')
  await palette.getByPlaceholder('Certificate, page or action…').fill(cert.common_name)
  await palette.getByRole('button', { name: new RegExp(`^${cert.common_name.replace(/\./g, '\\.')}`) }).first().click()
  // As the mockup's openCert(): the Certificates view, its dock heading the certificate
  await expect(page).toHaveURL(url => url.pathname === '/certificates')
  await expect(page.locator('#inspector').getByRole('heading', { name: cert.common_name })).toBeVisible()
  await expect(page.locator('#inspector')).toHaveCount(1)
})

test('renewing from the inspector, on one screen, issues a new certificate for the same name', async ({ page, api }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  const panel = await openInInspector(page, cert.common_name)
  await panel.getByRole('button', { name: 'Renew', exact: true }).click()
  // One screen: before and after, the duration, one button
  const dialog = page.getByRole('dialog', { name: `Renew ${cert.common_name}` })
  await expect(dialog.getByRole('row', { name: /^Expires/ })).toBeVisible()
  await dialog.getByRole('button', { name: 'Renew the certificate' }).click()
  const result = page.getByRole('dialog', { name: 'Renewal complete' })
  await result.getByRole('button', { name: 'Close', exact: true }).click()
  await expect(result).toBeHidden()

  // A new serial for the same name
  await expect.poll(async () => (await findCerts(api, cert.common_name))
    .some(c => c.serial_number !== cert.serial_number && !c.revoked)).toBe(true)
})

test('the old certificate of a renewal stays valid, its revocation planned, cancelled and found by its serial', async ({ page, api }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  const panel = await openInInspector(page, cert.common_name)
  await panel.getByRole('button', { name: 'Renew', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: `Renew ${cert.common_name}` })
  // Without a deployment nothing proves the new one is in use: it starts on keeping the old one
  await expect(dialog.getByLabel('Previous version')).toHaveValue('keep')
  await expect(dialog.getByTestId('old-certificate-effect')).toContainText('It stays valid until')
  await dialog.getByLabel('Previous version').selectOption({ label: 'Revoke it after a number of days' })
  await dialog.getByRole('button', { name: 'Renew the certificate' }).click()
  const result = page.getByRole('dialog', { name: 'Renewal complete' })
  await expect(result.getByTestId('result-previous')).toContainText('Will be revoked on')
  await result.getByRole('button', { name: 'Close', exact: true }).click()

  const [old] = await api.get(`/certificates/${cert.id}/versions`)
  expect([old.serial_number, old.revoked, old.old_certificate_policy]).toEqual([cert.serial_number, false, 'after_days'])
  const versions = page.getByTestId('previous-versions')
  await expect(versions).toContainText('Will be revoked on')
  await versions.getByRole('button', { name: 'Keep it until its end' }).click()
  await expect(versions).toContainText('Valid until')
  expect((await api.get(`/certificates/${cert.id}/versions`))[0].planned_revocation_at).toBeNull()

  // One line for the service in the list; its old serial finds the old certificate
  const main = page.getByRole('main')
  await expect(main.getByRole('button', { name: cert.common_name, exact: true })).toHaveCount(1)
  await main.getByRole('searchbox').fill(serialHex(cert.serial_number))
  // The row left carries the name of the current one: its mark tells it apart
  await expect(main.getByText('Replaced', { exact: true })).toBeVisible()
  await main.getByRole('button', { name: cert.common_name, exact: true }).click()
  await expect(page.getByTestId('previous-version-notice')).toContainText(`Previous version of ${cert.common_name}`)
})

// The form is longer than a small window: its refusal is brought above the buttons that stay at the foot
test('a refused renewal is read without scrolling on a small window', async ({ page, api }) => {
  const ca = await createCA(api)
  const cert = await api.post('/certificates', { cn: `${uid('renew')}.example.com`, ca_id: ca.id, validity_days: 90 })
  const message = `The policy refuses this renewal: ${'the names of this certificate need separate approvals, '.repeat(4)}ask for one certificate per policy.`
  await page.route(`**/api/v2/certificates/${cert.id}/renew`, (route) => route.fulfill({ status: 409, json: { error: true, code: 409, message } }))
  for (const [width, height] of [[1366, 650], [390, 844]]) {
    await page.setViewportSize({ width, height })
    await page.goto(`/certificates/${cert.id}`)
    await page.locator('#inspector').getByRole('button', { name: 'Renew', exact: true }).click()
    const dialog = page.getByRole('dialog').filter({ has: page.getByTestId('renew-form') })
    await dialog.getByRole('button', { name: 'Renew the certificate' }).click()
    const refusal = dialog.getByTestId('issue-error')
    await expect(refusal).toContainText('ask for one certificate per policy')
    await expect.poll(async () => {
      const [text, foot] = [await refusal.boundingBox(), await dialog.locator('.modal-actions').boundingBox()]
      return text!.y >= 0 && text!.y + text!.height <= foot!.y
    }, { message: `the refusal at ${width}px` }).toBe(true)
  }
})

test('a certificate revoked from the inspector is listed by the next CRL', async ({ page, api }) => {
  const ca = await createCA(api)
  const cert = await issueCert(api, ca.id)
  const panel = await openInInspector(page, cert.common_name)
  await moreAction(page, panel, cert.common_name, 'Revoke the certificate…')
  const dialog = page.getByRole('dialog', { name: 'Revoke this certificate?' })
  await dialog.getByRole('button', { name: 'Revoke', exact: true }).click()
  await expect(dialog).toBeHidden()

  await expect.poll(async () => (await api.get(`/certificates/${cert.id}`)).revoked).toBe(true)
  await api.post(`/crl/${ca.id}/regenerate`)
  const crl = await api.get(`/crl/${ca.id}`)
  expect(crl.revoked_count).toBe(1)
  expect(derHasSerial(pemBody(crl.crl_pem), BigInt(cert.serial_number).toString(16))).toBe(true)
})

test('the PEM exported from the inspector is the certificate', async ({ page, api }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  const panel = await openInInspector(page, cert.common_name)
  await panel.getByRole('button', { name: 'Export', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Export' })
  const download = page.waitForEvent('download')
  await dialog.getByRole('button', { name: 'Download' }).click()
  const file = readFileSync(await (await download).path(), 'utf8')
  expect(file).toContain('-----BEGIN CERTIFICATE-----')
  expect(pemBody(file.split('-----END CERTIFICATE-----')[0])).toEqual(pemBody(cert.pem))
})

test('a fingerprint of « More details » copies whole, as the API gives it', async ({ page, api }) => {
  const ca = await createCA(api)
  const cert = await issueCert(api, ca.id)
  const full = await api.get(`/certificates/${cert.id}`)
  expect(full.thumbprint_sha256).toMatch(/^([0-9A-F]{2}:){31}[0-9A-F]{2}$/)
  const panel = await openInInspector(page, cert.common_name)
  await page.evaluate(() => {
    const copied: string[] = []
    ;(window as any).__copied = copied
    navigator.clipboard.writeText = (text: string) => { copied.push(text); return Promise.resolve() }
  })
  // By the keyboard: a toast of another test's activity may cover the bottom of the dock
  await panel.getByRole('button', { name: 'More details' }).press('Enter')
  const digest = panel.locator('.row', { has: page.locator('dt', { hasText: /^SHA-256$/ }) })
  // Four lines of eight bytes, each ending after a colon, none cut inside a byte
  await expect(digest.locator('.val.hex > .line')).toHaveCount(4)
  await digest.getByRole('button', { name: 'Copy SHA-256' }).press('Enter')
  await expect.poll(() => page.evaluate(() => (window as any).__copied)).toEqual([full.thumbprint_sha256])
})

test('a SHA-1 in a column of 200 px takes equal lines that fit it, and copies whole', async ({ page, api }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  const full = await api.get(`/certificates/${cert.id}`)
  expect(full.thumbprint_sha1).toMatch(/^([0-9A-F]{2}:){19}[0-9A-F]{2}$/)
  const panel = await openInInspector(page, cert.common_name)
  await page.evaluate(() => {
    const copied: string[] = []
    ;(window as any).__copied = copied
    navigator.clipboard.writeText = (text: string) => { copied.push(text); return Promise.resolve() }
  })
  await panel.getByRole('button', { name: 'More details' }).press('Enter')
  const digest = panel.locator('.row', { has: page.locator('dt', { hasText: /^SHA-1$/ }) })
  const value = digest.locator('dd.v')
  await expect(value.locator('.val.hex > .line').first()).toBeVisible()
  // The value column narrowed to 200 px: the lines follow it, equal, none past the chip's edge
  await value.evaluate((dd: HTMLElement) => { dd.style.width = '200px'; dd.style.maxWidth = '200px' })
  const lines = () => value.evaluate((dd: HTMLElement) => {
    const val = dd.querySelector('.val.hex')!.getBoundingClientRect()
    return [...dd.querySelectorAll('.val.hex > .line')].map((l) => ({
      bytes: l.textContent!.replace(/:$/, '').split(':').length,
      fits: l.getBoundingClientRect().right <= val.right + 0.5 && val.right <= dd.getBoundingClientRect().right + 0.5,
      one: l.getBoundingClientRect().height < 24,
    }))
  })
  await expect.poll(async () => (await lines()).length).toBeGreaterThan(2)
  const narrow = await lines()
  expect(new Set(narrow.map((l) => l.bytes)).size).toBe(1)
  expect(narrow.every((l) => l.fits && l.one)).toBe(true)
  await digest.getByRole('button', { name: 'Copy SHA-1' }).press('Enter')
  await expect.poll(() => page.evaluate(() => (window as any).__copied)).toEqual([full.thumbprint_sha1])
  // Given a wide room, the digest returns to two lines of ten
  await value.evaluate((dd: HTMLElement) => { dd.style.width = '400px'; dd.style.maxWidth = '400px' })
  await expect.poll(async () => (await lines()).map((l) => l.bytes)).toEqual([10, 10])
})

test('a comment written in the inspector is kept as typed and found by the list search (#454)', async ({ page, api }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  const panel = await openInInspector(page, cert.common_name)
  const token = uid('rack')
  const comment = `Rack ${token}\nOwner: PKI team`
  await panel.getByRole('button', { name: 'Add comment', exact: true }).click()
  // A certificate without a comment opens the dialog under the title of the button
  const dialog = page.getByRole('dialog', { name: 'Add comment' })
  await dialog.getByRole('textbox', { name: 'Comment' }).fill(comment)
  await expect(dialog).toContainText(`${comment.length} / 4000 characters`)
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(dialog).toBeHidden()
  // The overview shows it on its two lines; the API holds it whole
  await expect(panel.locator('.cert-comment')).toHaveText(comment)
  await expect.poll(async () => (await api.get(`/certificates/${cert.id}`)).comment).toBe(comment)
  await panel.getByRole('button', { name: 'Edit comment', exact: true }).click()
  const editing = page.getByRole('dialog', { name: 'Edit comment' })
  await expect(editing.getByRole('textbox', { name: 'Comment' })).toHaveValue(comment)
  await editing.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(editing).toBeHidden()

  // The list search reads the comment: its token alone finds the certificate
  await page.getByRole('main').getByRole('searchbox').fill(token)
  const table = page.getByRole('region', { name: 'Certificates table' })
  await expect(table.getByRole('button', { name: cert.common_name, exact: true })).toBeVisible()
  await expect(table.locator('tbody tr')).toHaveCount(1)
})
