import { test, expect, createCA } from './support/fixtures'
import {
  CN_ONLY_CSR, CN_ONLY_DNS, IP_FIRST_CSR, ISSUE_462_CN, ISSUE_462_CSR, NO_SUBJECT_CSR, NO_SUBJECT_DNS,
} from '../src/test/issue462Csr.js'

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
  await expect(review.locator('[data-row="sans"] dd')).toHaveText(`DNS : ${ISSUE_462_CN}`)
  await expect(review).not.toContainText('[object Object]')
  await review.getByRole('button', { name: 'Sign the CSR' }).click()

  const result = page.getByRole('dialog', { name: 'Issuance complete' })
  await expect(result.getByRole('heading', { name: 'Certificate issued' })).toBeVisible()
  const data = await api.get(`/certificates?search=${encodeURIComponent(ISSUE_462_CN)}&per_page=100`)
  const certs = ((Array.isArray(data) ? data : data.items || data.certificates) as any[])
    .filter((c) => c.common_name === ISSUE_462_CN && c.issuer === `CN=${ca.common_name}`)
  expect(certs).toHaveLength(1)
})

// A name added in the dialog joins the CSR's own: the review lists both, as the certificate carries them
test('the review of a CSR lists its names, then one added in the dialog, as signed (#462)', async ({ page, api }) => {
  const ca = await createCA(api)
  await page.goto('/certificates')
  await page.getByRole('button', { name: 'Issue', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Issue a certificate' })
  await dialog.getByLabel('Authority').selectOption(String(ca.id))
  await dialog.getByRole('radio', { name: /Provide a CSR/ }).check()
  await dialog.getByLabel('Certificate signing request (PEM)').fill(ISSUE_462_CSR)
  await dialog.getByLabel('Value of alternative name 1').fill('extra.home.arpa')
  await dialog.getByRole('button', { name: 'Review the request' }).click()

  const review = page.getByRole('dialog', { name: 'Review the request' })
  const lines = review.locator('[data-row="sans"] dd')
  await expect(lines).toContainText('extra.home.arpa')
  expect(await lines.evaluate((dd) => [...dd.childNodes].map((n) => n.textContent).filter(Boolean)))
    .toEqual([`DNS : ${ISSUE_462_CN}`, 'DNS : extra.home.arpa'])
  await review.getByRole('button', { name: 'Sign the CSR' }).click()

  const result = page.getByRole('dialog', { name: 'Issuance complete' })
  await expect(result.getByRole('heading', { name: 'Certificate issued' })).toBeVisible()
  const data = await api.get(`/certificates?ca_id=${ca.id}&per_page=100`)
  const certs = (Array.isArray(data) ? data : data.items || data.certificates) as any[]
  expect(certs.map((c) => JSON.parse(c.san_dns || '[]'))).toEqual([[ISSUE_462_CN, 'extra.home.arpa']])
})

// A CSR with a CN and no SAN: the review shows the DNS name its certificate is signed with
test('the review of a CSR naming only a CN shows the DNS name the certificate carries', async ({ page, api }) => {
  const ca = await createCA(api)
  await page.goto('/certificates')
  await page.getByRole('button', { name: 'Issue', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Issue a certificate' })
  await dialog.getByLabel('Authority').selectOption(String(ca.id))
  await dialog.getByRole('radio', { name: /Provide a CSR/ }).check()
  await dialog.getByLabel('Certificate signing request (PEM)').fill(CN_ONLY_CSR)
  await dialog.getByRole('button', { name: 'Review the request' }).click()

  const review = page.getByRole('dialog', { name: 'Review the request' })
  await expect(review.locator('[data-row="sans"] dd')).toHaveText(`DNS : ${CN_ONLY_DNS}`)
  await review.getByRole('button', { name: 'Sign the CSR' }).click()

  const result = page.getByRole('dialog', { name: 'Issuance complete' })
  await expect(result.getByRole('heading', { name: 'Certificate issued' })).toBeVisible()
  const data = await api.get(`/certificates?ca_id=${ca.id}&per_page=100`)
  const certs = (Array.isArray(data) ? data : data.items || data.certificates) as any[]
  expect(certs.map((c) => JSON.parse(c.san_dns || '[]'))).toEqual([[CN_ONLY_DNS]])
})

// decode-csr gives the SANs a CSR asks for: one without subject is reviewed under the name it is issued with
for (const [label, csr, name] of [['its first DNS name', NO_SUBJECT_CSR, NO_SUBJECT_DNS], ['a first IP name', IP_FIRST_CSR, '192.0.2.1']]) {
  test(`a CSR without subject is reviewed and issued under ${label} (#462)`, async ({ page, api }) => {
    const ca = await createCA(api)
    await page.goto('/certificates')
    await page.getByRole('button', { name: 'Issue', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Issue a certificate' })
    await dialog.getByLabel('Authority').selectOption(String(ca.id))
    await dialog.getByRole('radio', { name: /Provide a CSR/ }).check()
    await dialog.getByLabel('Certificate signing request (PEM)').fill(csr)
    await dialog.getByRole('button', { name: 'Review the request' }).click()

    const review = page.getByRole('dialog', { name: 'Review the request' })
    await expect(review.getByRole('heading', { name })).toBeVisible()
    await expect(review.locator('[data-row="key"] dd')).toHaveText('ECDSA P-256')
    await review.getByRole('button', { name: 'Sign the CSR' }).click()

    const result = page.getByRole('dialog', { name: 'Issuance complete' })
    await expect(result.getByRole('heading', { name: 'Certificate issued' })).toBeVisible()
    const data = await api.get(`/certificates?ca_id=${ca.id}&per_page=100`)
    const certs = (Array.isArray(data) ? data : data.items || data.certificates) as any[]
    expect(certs.map((c) => [c.common_name, JSON.parse(c.san_dns || '[]')])).toEqual([[name, [NO_SUBJECT_DNS]]])
  })
}
