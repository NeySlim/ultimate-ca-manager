import { readFileSync } from 'node:fs'
import { test, expect, createCA, issueCert, derHasSerial, pemBody } from './support/fixtures'

// A CA opens its detail from its name in the list (the mockup's module list and dock)
const openCa = async (page, ca) => {
  // The console may still be writing the address of the page left, which aborts this navigation
  await expect(() => page.goto('/crl-ocsp')).toPass({ timeout: 15000 })
  await page.getByRole('searchbox').fill(ca.common_name)
  await page.getByRole('main').getByRole('button', { name: new RegExp(`^${ca.common_name}$`) }).first().click()
  return page.getByRole('complementary').filter({ hasText: ca.common_name })
}

test('a CRL generated on screen is published for the CA', async ({ page, api }) => {
  const ca = await createCA(api)
  expect(await api.get(`/crl/${ca.id}`)).toBeFalsy()
  const panel = await openCa(page, ca)
  await panel.getByRole('button', { name: 'Regenerate CRL' }).click()

  await expect.poll(async () => (await api.get(`/crl/${ca.id}`))?.crl_number).toBe(1)
  await expect(panel.getByText(/No CRL/)).toHaveCount(0)
})

test('OCSP switched on for a CA on screen is stored', async ({ page, api }) => {
  const ca = await createCA(api)
  expect(ca.ocsp_enabled).toBe(false)
  const panel = await openCa(page, ca)
  await panel.getByRole('tab', { name: 'OCSP' }).click()
  await panel.getByRole('checkbox', { name: 'Answer OCSP for this authority' }).click()
  await expect.poll(async () => (await api.get(`/cas/${ca.id}`)).ocsp_enabled).toBe(true)
})

test('a certificate revoked on screen is counted by the CRL regenerated on screen, and that CRL downloads', async ({ page, api }) => {
  const ca = await createCA(api)
  const cert = await issueCert(api, ca.id)
  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(cert.common_name)
  await page.getByRole('main').getByRole('button', { name: cert.common_name, exact: true }).click()
  const inspector = page.locator('#inspector')
  await inspector.getByRole('button', { name: `Other actions for ${cert.common_name}` }).click()
  await page.getByTestId('action-menu').getByRole('menuitem', { name: 'Revoke the certificate…', exact: true }).click()
  const revoke = page.getByRole('dialog', { name: 'Revoke this certificate?' })
  await revoke.getByRole('button', { name: 'Revoke', exact: true }).click()
  await expect(revoke).toBeHidden()
  await expect.poll(async () => (await api.get(`/certificates/${cert.id}`)).revoked).toBe(true)

  // The CRL the screen regenerates is the next one, and the panel says what it lists
  const before = (await api.get(`/crl/${ca.id}`))?.crl_number || 0
  const panel = await openCa(page, ca)
  await panel.getByRole('button', { name: 'Regenerate CRL' }).click()
  await expect.poll(async () => (await api.get(`/crl/${ca.id}`))?.crl_number).toBe(before + 1)
  const crl = await api.get(`/crl/${ca.id}`)
  expect(crl.revoked_count).toBe(1)
  await expect(panel.getByText(`CRL no. ${crl.crl_number} lists 1 revoked certificate.`)).toBeVisible()
  await expect(panel.locator('.row', { has: page.locator('dt', { hasText: /^Revoked Certificates$/ }) }).locator('dd')).toHaveText('1')

  // The file downloaded is that CRL, the revoked serial in it
  const download = page.waitForEvent('download')
  await panel.getByRole('button', { name: 'Download', exact: true }).click()
  const file = await download
  expect(file.suggestedFilename()).toMatch(/\.crl$/)
  const text = readFileSync(await file.path(), 'utf8')
  expect(pemBody(text)).toEqual(pemBody(crl.crl_pem))
  expect(derHasSerial(pemBody(text), BigInt(cert.serial_number).toString(16))).toBe(true)
})
