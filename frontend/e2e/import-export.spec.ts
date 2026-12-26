import { readFileSync } from 'node:fs'
import { gzipSync } from 'node:zlib'
import type { Page } from '@playwright/test'
import { test, expect, createCA, issueCert, strongPassword, uid, pemBody, type Api } from './support/fixtures'
import { readPkcs12 } from './support/pkcs12'
import { externalLeaf, p521Root } from './support/pki'
import { recordToasts } from './support/toasts'

// Smart Import and the export dialog against the real server: the objects come from the API
// (issued, exported, then removed), the dialog reads them back in, the API says what was stored.

const items = (data) => (Array.isArray(data) ? data : data?.items || data?.certificates || []) as any[]

async function findCerts(api: Api, cn: string) {
  return items(await api.get(`/certificates?search=${encodeURIComponent(cn)}&per_page=100`)).filter((c) => c.common_name === cn)
}

async function openSmartImport(page: Page, path: string) {
  await page.goto(path)
  // A button of the head where it is the second action, else an item of the head's menu
  const button = page.locator('.page-head').getByRole('button', { name: 'Import', exact: true })
  const more = page.locator('.page-head').getByRole('button', { name: 'Other actions' })
  await expect(button.or(more).first()).toBeVisible()
  if (!(await button.isVisible())) await more.click()
  await button.or(page.getByRole('menuitem', { name: 'Import', exact: true })).click()
  return page.getByRole('dialog', { name: 'Smart Import' })
}

test('a PEM certificate pasted in Smart Import is stored and opens in the inspector', async ({ page, api }) => {
  const cn = `${uid('pem-import')}.example.com`
  const made = externalLeaf(cn, strongPassword())

  const dialog = await openSmartImport(page, '/certificates')
  await dialog.getByRole('textbox').fill(made.certPem)
  await dialog.getByRole('button', { name: 'Analyze' }).click()
  await expect(dialog.getByText(`CN=${cn}`).first()).toBeVisible()
  await dialog.getByRole('button', { name: /^Import 1 object/ }).click()
  await expect(dialog.getByText('Import Complete')).toBeVisible()
  await dialog.getByRole('button', { name: 'Done' }).click()

  // The sole object imported opens in the inspector; the server holds the same certificate, without key
  await expect(page.locator('#inspector').getByRole('heading', { name: cn })).toBeVisible()
  const [cert] = await findCerts(api, cn)
  expect(cert).toMatchObject({ serial_number: made.serial, has_private_key: false })
  expect(pemBody((await api.get(`/certificates/${cert.id}`)).pem)).toEqual(pemBody(made.certPem))
})

test('a PKCS#12 file chosen in Smart Import is opened with its password, key included', async ({ page, api }) => {
  const cn = `${uid('p12-import')}.example.com`
  const password = strongPassword()
  const made = externalLeaf(cn, password)

  const dialog = await openSmartImport(page, '/certificates')
  await dialog.locator('input[type="file"]').setInputFiles({ name: 'service.p12', mimeType: 'application/x-pkcs12', buffer: made.p12 })
  await dialog.getByLabel('Password of service.p12').fill(password)
  await dialog.getByRole('button', { name: 'Analyze' }).click()
  await expect(dialog.getByText('Has matching key').first()).toBeVisible()
  await dialog.getByRole('button', { name: /^Import \d+ objects?/ }).click()
  await expect(dialog.getByText('Import Complete')).toBeVisible()
  await dialog.getByRole('button', { name: 'Done' }).click()

  const panel = page.locator('#inspector')
  await expect(panel.getByRole('heading', { name: cn })).toBeVisible()
  await expect(panel.getByText('Held in UCM').first()).toBeVisible()
  const [cert] = await findCerts(api, cn)
  expect(cert).toMatchObject({ serial_number: made.serial, has_private_key: true })
})

test('a CA imported on the authorities page from its PKCS#12 keeps its key and opens beside the tree', async ({ page, api }) => {
  const cn = uid('imported-root')
  const made = await createCA(api, { commonName: cn })
  const password = strongPassword()
  const p12 = await api.bytes('POST', `/cas/${made.id}/export`, { format: 'pkcs12', include_key: true, password })
  await api.del(`/cas/${made.id}`)
  expect(items(await api.get(`/cas?search=${encodeURIComponent(cn)}`)).filter((c) => c.common_name === cn)).toHaveLength(0)

  const dialog = await openSmartImport(page, '/cas')
  await dialog.locator('input[type="file"]').setInputFiles({ name: 'root.p12', mimeType: 'application/x-pkcs12', buffer: p12 })
  await dialog.getByLabel('Password of root.p12').fill(password)
  await dialog.getByRole('button', { name: 'Analyze' }).click()
  await expect(dialog.getByText('CA Certificate').first()).toBeVisible()
  await dialog.getByRole('button', { name: /^Import \d+ objects?/ }).click()
  await expect(dialog.getByText('Import Complete')).toBeVisible()
  await dialog.getByRole('button', { name: 'Done' }).click()

  await expect(page.getByRole('complementary', { name: cn })).toBeVisible()
  const [ca] = items(await api.get(`/cas?search=${encodeURIComponent(cn)}`)).filter((c) => c.common_name === cn)
  // A new row, never the id of the one removed, the key imported with it
  expect(ca).toMatchObject({ has_private_key: true })
  expect(ca.id).not.toBe(made.id)
})

test('a P-521 root whose file starts with a line of text is read with its key; a file it cannot read is named (#482)', async ({ page, api }) => {
  const cn = uid('p521-root')
  const made = p521Root(cn)
  // The socket of this tab delivers no event: the notices of tests beside would take the toast line
  await page.routeWebSocket(/socket\.io/, ws => {
    const server = ws.connectToServer()
    ws.onMessage(message => server.send(message))
    server.onMessage(message => { if (!String(message).startsWith('42["event"')) ws.send(message) })
  })

  const dialog = await openSmartImport(page, '/cas')
  // The toast also feeds the dialog's screen-reader announcer: the visible toast line alone is recorded
  const toasts = await recordToasts(page)
  await dialog.locator('input[type="file"]').setInputFiles([
    { name: 'note.pem', mimeType: 'text/plain', buffer: Buffer.from('just a note, no certificate') },
  ])
  await expect.poll(toasts).toContainEqual(expect.stringContaining('note.pem is neither PEM text nor a DER or PKCS#12 file: it was not added'))
  await dialog.locator('input[type="file"]').setInputFiles([
    { name: 'root.crt', mimeType: 'application/x-x509-ca-cert', buffer: Buffer.from(`\ufeffsubject=CN=${cn}\nissuer=CN=${cn}\n${made.certPem}`) },
    { name: 'root.key', mimeType: 'application/octet-stream', buffer: Buffer.from(made.keyPem) },
    { name: 'broken.cer', mimeType: 'application/pkix-cert', buffer: Buffer.from([0x30, 0x03, 0x02, 0x01, 0x01]) },
  ])
  await expect(dialog.getByText('note.pem')).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Analyze' }).click()
  await expect(dialog.getByText('CA Certificate').first()).toBeVisible()
  await expect(dialog.getByText('Has matching key').first()).toBeVisible()
  await expect(dialog.getByText('broken.cer could not be read: not a certificate, private key, CSR, PKCS#7 or PKCS#12')).toBeVisible()
  await dialog.getByRole('button', { name: /^Import 2 objects/ }).click()
  await expect(dialog.getByText('Import Complete')).toBeVisible()

  const [ca] = items(await api.get(`/cas?search=${encodeURIComponent(cn)}`)).filter((c) => c.common_name === cn)
  expect(ca).toMatchObject({ has_private_key: true })
  await api.del(`/cas/${ca.id}`)
})

test('a PKCS#12 exported from the inspector opens with the password typed, certificate and key', async ({ page, api }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(cert.common_name)
  await page.getByRole('main').getByRole('button', { name: cert.common_name, exact: true }).click()
  const panel = page.locator('#inspector')
  await expect(panel.getByRole('heading', { name: cert.common_name })).toBeVisible()
  await panel.getByRole('button', { name: 'Export', exact: true }).click()

  const dialog = page.getByRole('dialog', { name: 'Export the certificate' })
  await dialog.getByRole('radio', { name: /^PKCS#12/ }).check()
  const password = strongPassword()
  await dialog.getByLabel(/^Password/).fill(password)
  const download = page.waitForEvent('download')
  await dialog.getByRole('button', { name: 'Download' }).click()
  const file = await download
  expect(file.suggestedFilename()).toMatch(/\.p12$/)
  const der = readFileSync(await file.path())

  // The server opens the file with the password typed, and only with it
  const read = await readPkcs12(api, der, password)
  expect(read.keys).toBe(1)
  expect(read.subjects.some((s) => s.includes(`CN=${cert.common_name}`))).toBe(true)
  expect((await readPkcs12(api, der, `${password}x`)).keys).toBe(0)
})

test('a CA exported as PKCS#12 from its actions carries its certificate and its key', async ({ page, api }) => {
  const ca = await createCA(api)
  await page.goto(`/cas?authority=${ca.id}`)
  const side = page.getByRole('complementary', { name: ca.common_name })
  await side.getByRole('button', { name: 'Other actions' }).click()
  await page.getByTestId('action-menu').getByRole('menuitem', { name: /Export/ }).click()

  const dialog = page.getByRole('dialog', { name: 'Export the CA' })
  await dialog.getByRole('radio', { name: /^PKCS#12/ }).check()
  const password = strongPassword()
  await dialog.getByLabel(/^Password/).fill(password)
  const download = page.waitForEvent('download')
  await dialog.getByRole('button', { name: 'Download' }).click()
  const der = readFileSync(await (await download).path())

  const read = await readPkcs12(api, der, password)
  expect(read.keys).toBe(1)
  expect(read.subjects.some((s) => s.includes(`CN=${ca.common_name}`))).toBe(true)
})

/** One ustar archive, gzipped, of text files. */
function tarGz(files: Record<string, string>) {
  const blocks = Object.entries(files).flatMap(([name, text]) => {
    const data = Buffer.from(text)
    const head = Buffer.alloc(512)
    head.write(name, 0)
    head.write('0000600\0', 100)
    head.write('0000000\0', 108)
    head.write('0000000\0', 116)
    head.write(`${data.length.toString(8).padStart(11, '0')}\0`, 124)
    head.write('00000000000\0', 136)
    head.write('        ', 148)
    head.write('0', 156)
    head.write('ustar\u000000', 257)
    head.write(`${head.reduce((sum, byte) => sum + byte, 0).toString(8).padStart(6, '0')}\0 `, 148)
    return [head, data, Buffer.alloc((512 - (data.length % 512)) % 512)]
  })
  return gzipSync(Buffer.concat([...blocks, Buffer.alloc(1024)]))
}

test('a TAR.GZ chosen in Smart Import gives its certificate and key, and names the file it does not read (#502)', async ({ page, api }) => {
  const cn = `${uid('archive-import')}.example.com`
  const made = externalLeaf(cn, strongPassword())

  const dialog = await openSmartImport(page, '/certificates')
  await dialog.locator('input[type="file"]').setInputFiles({ name: 'site.tar.gz', mimeType: 'application/gzip', buffer: tarGz({
    'site/server.crt': made.certPem, 'site/server.key': made.keyPem, 'site/readme.md': 'notes' }) })
  await expect(dialog.getByText('site.tar.gz').first()).toBeVisible()
  await dialog.getByRole('button', { name: 'Analyze' }).click()
  await expect(dialog.getByText('Has matching key').first()).toBeVisible()
  await expect(dialog.getByText(/site\/readme\.md/).first()).toBeVisible()
  await dialog.getByRole('button', { name: /^Import \d+ objects?/ }).click()
  await expect(dialog.getByText('Import Complete')).toBeVisible()
  await dialog.getByRole('button', { name: 'Done' }).click()

  const [cert] = await findCerts(api, cn)
  expect(cert).toMatchObject({ serial_number: made.serial, has_private_key: true })
})
