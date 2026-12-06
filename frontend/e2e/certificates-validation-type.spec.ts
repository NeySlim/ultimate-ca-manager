import { test, expect, createCA, issueCert, uid } from './support/fixtures'

// The list filters on the CA/Browser Forum type the certificate carries, and marks it after the name (#477)
test('the list filtered by DV keeps the DV certificate, marked, and leaves the others out', async ({ page, api }) => {
  const ca = await createCA(api)
  const tpl = await api.post('/templates', {
    name: uid('dv-tpl'), template_type: 'web_server', validity_days: 90,
    extensions_template: { certificate_policies: ['2.23.140.1.2.1'] },
  })
  const prefix = uid('vt')
  const dv = await issueCert(api, ca.id, { cn: `${prefix}-dv.example.com`, template_id: tpl.id })
  const plain = await issueCert(api, ca.id, { cn: `${prefix}-plain.example.com` })
  const listed = await api.get(`/certificates?search=${prefix}&validation_type=dv&per_page=100`)
  expect((listed as any[]).map((c) => c.id)).toEqual([dv.id])

  await page.goto('/certificates')
  const main = page.getByRole('main')
  await main.getByRole('searchbox').fill(prefix)
  const table = page.getByRole('region', { name: 'Certificates table' })
  await expect(table.getByRole('button', { name: plain.common_name, exact: true })).toBeVisible()
  await main.getByRole('combobox', { name: 'Filter by validation type' }).selectOption('dv')
  await expect(page).toHaveURL(/[?&]validation=dv/)
  await expect(table.getByRole('button', { name: plain.common_name, exact: true })).toBeHidden()
  const row = table.getByRole('row').filter({ has: page.getByRole('button', { name: dv.common_name, exact: true }) })
  await expect(row.getByTestId('validation-type-badge')).toHaveText(/^DV/)
  await expect(row.getByTestId('validation-type-badge')).toHaveAttribute('title', 'DV: domain validated, policy OID 2.23.140.1.2.1')
})
