import { test, expect, uid, createCA } from './support/fixtures'

// #474: Duplicate of an intermediate CA opens Create CA prefilled from it, its common name empty
test('an intermediate duplicated on screen is a new CA under the same parent, with a new key', async ({ page, api }) => {
  const root = await createCA(api)
  const source = await createCA(api, { parentCAId: root.id, organization: 'Example', organizationalUnit: 'PKI', country: 'FR', pathLength: 0 })
  await page.goto(`/cas?authority=${source.id}`)

  const side = page.getByRole('complementary', { name: source.common_name })
  await side.getByRole('button', { name: 'Other actions' }).click()
  await page.getByTestId('ca-actions-dialog').getByRole('button', { name: 'Duplicate' }).click()

  const dialog = page.getByRole('dialog', { name: 'Create a certificate authority' })
  await expect(dialog.getByTestId('duplicate-ca-note')).toContainText('The common name is left empty')
  const cn = dialog.getByLabel('Common Name (CN)')
  await expect(cn).toHaveValue('')
  await expect(cn).toBeFocused()
  await expect(dialog.getByLabel('Type', { exact: true })).toHaveValue('intermediate')
  await expect(dialog.getByLabel('Parent CA')).toHaveValue(String(root.id))
  await expect(dialog.getByLabel('Organization (O)')).toHaveValue('Example')
  await expect(dialog.getByLabel('Path Length Constraint')).toHaveValue('0')

  const name = uid('dup')
  await cn.fill(name)
  await dialog.getByRole('button', { name: 'Create CA' }).click()
  await expect(dialog).toBeHidden()
  // The new authority is the one the side panel shows
  await expect(page.getByRole('complementary', { name })).toBeVisible()

  const list = await api.get('/cas?per_page=500')
  const cas = (Array.isArray(list) ? list : list.items || list.cas) as any[]
  const copy = cas.find((c) => c.common_name === name)
  expect(copy.caref).toBe(root.refid)
  const [before, after] = [await api.get(`/cas/${source.id}`), await api.get(`/cas/${copy.id}`)]
  expect(after.organization).toBe('Example')
  expect(after.organizational_unit).toBe('PKI')
  expect(after.path_length).toBe(0)
  expect(after.key_type).toBe(before.key_type)
  // A new key: its identifier differs, as does the serial number
  expect(after.ski).toBeTruthy()
  expect(after.ski).not.toBe(before.ski)
  expect(after.serial_number).not.toBe(before.serial_number)
})
