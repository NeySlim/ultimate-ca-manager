import { test, expect, uid, createCA } from './support/fixtures'

// #515: the devices allowed to enroll by attestation, their settings and their list. With
// UCM_E2E_SHOTS naming a folder, pictures are written there; none in the suite.
const SHOTS = process.env.UCM_E2E_SHOTS
const shoot = async (page, name: string) => {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, scale: 'css' })
}

test('the service is turned on, a device is added, imported, disabled and removed', async ({ page, api }) => {
  const ca = await createCA(api)
  const label = uid('devices')
  await page.goto('/acme?tab=devices')
  await expect(page.getByTestId('acme-device-directory')).toHaveText(/^https:\/\/.+\/acme\/device\/directory$/)
  await shoot(page, 'empty')

  await page.locator('#acme-device-settings').click()
  const settings = page.getByTestId('acme-device-settings-dialog')
  await settings.locator('#acme-device-payload-toggle').click()
  await shoot(page, 'settings')
  await settings.getByLabel('Enroll Apple devices by attestation').check()
  await settings.getByRole('button', { name: 'Save' }).click()
  await expect(settings.getByText('Choose the CA that issues the device certificates')).toBeVisible()
  await settings.getByLabel('Issuing CA').selectOption(String(ca.id))
  await settings.getByRole('button', { name: 'Save' }).click()
  await expect(settings).toHaveCount(0)
  expect((await api.get('/acme/devices/settings')).enabled).toBe(true)

  // On a phone, the line of the settings wraps and keeps its button in reach
  await page.setViewportSize({ width: 390, height: 844 })
  const button = await page.locator('#acme-device-settings').boundingBox()
  expect(button.x + button.width).toBeLessThanOrEqual(390)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await shoot(page, 'phone')
  await page.setViewportSize({ width: 1440, height: 900 })

  // An empty list offers the addition in its own block
  await page.locator('#empty-acme-devices').getByRole('button', { name: 'Add a device' }).click()
  const dialog = page.getByTestId('acme-device-dialog')
  await dialog.getByLabel('Serial number or UDID').fill(`C02${label}`)
  await dialog.getByLabel('Name', { exact: true }).fill(`${label}-alice`)
  await dialog.getByLabel('Email addresses (SAN)').fill('alice@example.com')
  await shoot(page, 'add')
  await dialog.getByRole('button', { name: 'Add a device' }).click()
  await expect(dialog).toHaveCount(0)

  await page.locator('#acme-device-import').click()
  const importing = page.getByTestId('acme-device-import-dialog')
  await importing.getByLabel('CSV file').setInputFiles({
    name: 'devices.csv', mimeType: 'text/csv',
    buffer: Buffer.from(`identifier,name\nF17${label},${label}-bob\nC02${label},again\n`),
  })
  await shoot(page, 'import')
  await importing.getByRole('button', { name: 'Import a CSV' }).click()
  await expect(importing.getByText('1 device imported')).toBeVisible()
  await expect(importing.getByText('Line 3: This device is already on the list')).toBeVisible()
  await shoot(page, 'imported')
  await importing.getByRole('button', { name: 'Close' }).last().click()

  await page.getByLabel('Search a name or a number').fill(label)
  await page.getByRole('button', { name: `${label}-alice` }).first().click()
  await expect(page.getByText('This device holds no valid certificate.')).toBeVisible()
  await shoot(page, 'list')
  await page.locator('.dock-heading [aria-haspopup="menu"]').click()
  await page.getByTestId('action-menu').locator('[data-action="toggle"]').click()
  const listed = async () => (await api.get(`/acme/devices?search=${label}`)).items
  await expect.poll(async () => (await listed()).find((d) => d.name === `${label}-alice`).enabled).toBe(false)

  await page.locator('.dock-heading [aria-haspopup="menu"]').click()
  await page.getByTestId('action-menu').locator('[data-action="remove"]').click()
  const removal = page.getByTestId('acme-device-remove-dialog')
  await shoot(page, 'remove')
  await removal.getByRole('button', { name: 'Remove the device' }).click()
  await expect.poll(async () => (await listed()).map((d) => d.name)).toEqual([`${label}-bob`])

  // The instance is shared: the CA is released and the list emptied
  await api.patch('/acme/devices/settings', { enabled: false, issuing_ca_id: null })
  for (const d of await listed()) await api.del(`/acme/devices/${d.id}`)
})
