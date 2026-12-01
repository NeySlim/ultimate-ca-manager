import { test, expect, createCA } from './support/fixtures'
import { ISSUE_462_CN, ISSUE_462_CSR } from '../src/test/issue462Csr.js'

// The CSR of #462 (an HPE iLO): decode-csr gives its subject as a dict, the dialog reads it and signs
test('a CSR pasted in the issue dialog is reviewed under its CN and signed (#462)', async ({ page, api }) => {
  const ca = await createCA(api)
  await page.goto('/certificates')
  await page.getByRole('button', { name: 'Issue', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Issue a certificate' })
  await dialog.getByLabel('Authority').selectOption(String(ca.id))
  await dialog.getByRole('radio', { name: /Provide a CSR/ }).check()
  await dialog.getByLabel('Certificate signing request (PEM)').fill(ISSUE_462_CSR)
  await dialog.getByRole('button', { name: 'Review the request' }).click()

  const review = page.getByRole('dialog', { name: 'Review the request' })
  await expect(review.getByRole('heading', { name: ISSUE_462_CN })).toBeVisible()
  await expect(review.locator('[data-row="key"] dd')).toHaveText('RSA 2048')
  await expect(review).not.toContainText('[object Object]')
  await review.getByRole('button', { name: 'Issue the certificate' }).click()

  const result = page.getByRole('dialog', { name: 'Issuance complete' })
  await expect(result.getByRole('heading', { name: 'Certificate issued' })).toBeVisible()
  const data = await api.get(`/certificates?search=${encodeURIComponent(ISSUE_462_CN)}&per_page=100`)
  const certs = ((Array.isArray(data) ? data : data.items || data.certificates) as any[])
    .filter((c) => c.common_name === ISSUE_462_CN && c.issuer === `CN=${ca.common_name}`)
  expect(certs).toHaveLength(1)
})
