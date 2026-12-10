import { test, expect, createCA, uid } from './support/fixtures'

// #492: the CA lists say Root or Intermediate with the level, and the parent of same-named CAs.
// With SHOTS on, the pictures go to stdout (base64) between markers; off in the suite.
const SHOTS = false
const shoot = async (page, name: string, select) => {
  if (!SHOTS) return
  await select.evaluate((el: HTMLSelectElement) => { el.size = el.options.length; el.style.height = 'auto' })
  const png = (await page.screenshot({ scale: 'css' })).toString('base64')
  console.log(`SHOT-BEGIN ${name}\n${png}\nSHOT-END ${name}`)
}

test('the parent, issuing and ACME CA lists show levels and tell same-named CAs apart', async ({ page, api }) => {
  const name = uid('lvl')
  const root = await createCA(api, { commonName: name })
  const mid = await createCA(api, { commonName: name, parentCAId: root.id })
  const leaf = await createCA(api, { commonName: uid('leaf'), parentCAId: mid.id })
  const texts = async (sel) => (await sel.locator('option').allTextContents()).map((s) => s.trim())

  await page.goto('/cas')
  await page.getByRole('button', { name: 'Create CA', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Create a certificate authority' })
  await dialog.getByLabel('Type', { exact: true }).selectOption('intermediate')
  const parent = dialog.getByLabel('Parent CA')
  await expect(parent.locator('option', { hasText: name }).first()).toBeAttached()
  let list = await texts(parent)
  expect(list).toContain(`${name} (Root)`)
  expect(list).toContain(`${name} (Intermediate, level 1, parent: ${name})`)
  expect(list.some((s) => s.startsWith(leaf.common_name) && s.endsWith('(Intermediate, level 2)'))).toBe(true)
  await shoot(page, 'create-ca-parent', parent)

  await page.goto('/certificates?action=create')
  const issue = page.getByRole('dialog', { name: 'Issue a certificate' })
  const authority = issue.getByLabel('Authority')
  await expect(authority.locator('option', { hasText: name }).first()).toBeAttached()
  list = await texts(authority)
  expect(list).toContain(`${name} (Root)`)
  expect(list).toContain(`${name} (Intermediate, level 1, parent: ${name})`)
  await shoot(page, 'issue-ca', authority)

  await page.goto('/acme?tab=config')
  const acme = page.getByRole('combobox', { name: 'Default Issuing CA' })
  await expect(acme.locator('option', { hasText: name }).first()).toBeAttached()
  list = await texts(acme)
  expect(list).toContain(`${name} (Root)`)
  expect(list).toContain(`${name} (Intermediate, level 1, parent: ${name})`)
  await shoot(page, 'acme-default-ca', acme)
})
