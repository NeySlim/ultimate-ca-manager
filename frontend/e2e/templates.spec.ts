import { test, expect, uid, createCA } from './support/fixtures'

test('a template created on screen is stored with its settings', async ({ page, api }) => {
  const name = uid('tpl')
  await page.goto('/templates')
  await page.getByRole('main').getByRole('button', { name: 'Create Template', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Create Template' })
  await dialog.getByLabel('Template Name').fill(name)
  // A duration is an amount and its unit, days by default (#477)
  await dialog.getByLabel('Default Validity', { exact: true }).fill('200')
  await expect(dialog.getByLabel('Unit', { exact: true })).toHaveValue('days')
  await dialog.getByLabel('Organization (O)', { exact: true }).fill('E2E Org')
  await dialog.getByRole('button', { name: 'Create', exact: true }).click()
  await expect(dialog).toBeHidden()

  // The list pages by 25: the search brings the new row onto the first page
  await page.getByRole('main').getByRole('searchbox').fill(name)
  await expect(page.getByRole('main').getByText(name).first()).toBeVisible()
  const data = await api.get('/templates?per_page=500')
  const list = (Array.isArray(data) ? data : data.items || data.templates) as any[]
  const tpl = list.find(t => t.name === name)
  expect(tpl).toBeTruthy()
  expect(tpl.validity_days ?? tpl.default_validity_days).toBe(200)
  expect(JSON.stringify(tpl)).toContain('E2E Org')
})

test('a certificate issued on screen with a template takes its validity and its organization', async ({ page, api }) => {
  const ca = await createCA(api)
  const org = `Org ${uid('o')}`
  const tpl = await api.post('/templates', { name: uid('tpl'), template_type: 'web_server', validity_days: 123, dn_template: { O: org } })
  const cn = `${uid('tpl-cert')}.example.com`
  await page.goto('/certificates')
  await page.getByRole('button', { name: 'Issue', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Issue a certificate' })
  await dialog.getByLabel('Authority').selectOption(String(ca.id))
  await dialog.getByLabel('Template').selectOption(String(tpl.id))
  // The template fills the form: its validity and its subject
  await expect(dialog.getByLabel('Validity', { exact: true })).toHaveValue('123')
  await expect(dialog.getByLabel('Unit', { exact: true })).toHaveValue('days')
  await dialog.getByLabel('Common name (CN)').fill(cn)
  await dialog.getByRole('button', { name: 'Review the request' }).click()
  const review = page.getByRole('dialog', { name: 'Review the request' })
  await expect(review.getByRole('heading', { name: cn })).toBeVisible()
  await review.getByRole('button', { name: 'Issue the certificate' }).click()
  const result = page.getByRole('dialog', { name: 'Issuance complete' })
  await expect(result.getByRole('heading', { name: 'Certificate issued' })).toBeVisible()
  await result.getByRole('button', { name: 'View the certificate' }).click()

  // The server issued it under the template, with its values; the inspector names the template
  const panel = page.locator('#inspector')
  await expect(panel.getByRole('heading', { name: cn })).toBeVisible()
  await expect(panel.getByText(new RegExp(`/ ${tpl.name}$`)).first()).toBeVisible()
  const data = await api.get(`/certificates?search=${encodeURIComponent(cn)}&per_page=100`)
  const [cert] = ((Array.isArray(data) ? data : data.items) as any[]).filter((c) => c.common_name === cn)
  expect(cert).toMatchObject({ template_id: tpl.id, organization: org })
  const days = (Date.parse(cert.valid_to) - Date.parse(cert.valid_from)) / 864e5
  expect(Math.round(days)).toBe(123)
})
