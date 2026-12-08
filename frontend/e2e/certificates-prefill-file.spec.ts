import { test, expect, createCA, issueCert, uid } from './support/fixtures'

// #474: Prefill from a file fills the issue form from a PEM certificate, its CA found by the AKI, then issues
test('an issuance prefilled from a PEM file keeps its subject, names and CA, with a new key', async ({ page, api }) => {
  const ca = await createCA(api)
  const cn = `${uid('file')}.example.com`
  const alt = `${uid('alt')}.example.com`
  const source = await issueCert(api, ca.id, { cn, organization: 'Example', san_dns: [cn, alt] })
  const pem = await api.bytes('GET', `/certificates/${source.id}/export?format=pem`)

  await page.goto('/certificates')
  await page.getByRole('button', { name: 'Issue', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Issue a certificate' })
  await dialog.getByRole('button', { name: 'Prefill from a file' }).click()
  await dialog.getByTestId('prefill-file').locator('input[type="file"]')
    .setInputFiles({ name: 'source.pem', mimeType: 'application/x-pem-file', buffer: pem })

  await expect(dialog.getByTestId('duplicate-note')).toContainText('Prefilled from source.pem')
  await expect(dialog.getByLabel('Common name')).toHaveValue(cn)
  await expect(dialog.getByLabel('Authority')).toHaveValue(String(ca.id))

  // A new name for the new certificate; the rest stays as the file gave it
  const copy = `${uid('copy')}.example.com`
  await dialog.getByLabel('Common name').fill(copy)
  await dialog.getByRole('button', { name: 'Review the request' }).click()
  const review = page.getByRole('dialog', { name: 'Review the request' })
  await review.getByRole('button', { name: 'Issue the certificate' }).click()
  await expect(page.getByRole('dialog', { name: 'Issuance complete' }).getByRole('heading', { name: 'Certificate issued' })).toBeVisible()

  const list = await api.get(`/certificates?search=${encodeURIComponent(copy)}&per_page=100`)
  const made = ((Array.isArray(list) ? list : list.items || list.certificates) as any[]).find((c) => c.common_name === copy)
  const [before, after] = [await api.get(`/certificates/${source.id}`), await api.get(`/certificates/${made.id}`)]
  expect(after.caref).toBe(ca.refid)
  expect(after.organization).toBe('Example')
  expect(JSON.parse(after.san_dns)).toEqual(expect.arrayContaining([cn, alt]))
  expect(after.key_type).toBe(before.key_type)
  // A new key and a new serial number: nothing of the file's identity is carried
  expect(after.ski).not.toBe(before.ski)
  expect(after.serial_number).not.toBe(before.serial_number)
})
