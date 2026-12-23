import { test, expect, createCA, issueCert, uid } from './support/fixtures'

// The free tag of a CA (#499) end to end: written in the interface, inherited by a sub-authority, and the
// filter of both lists. The tag goes at the end: the other files share this instance
test('a tag written on a root sorts its branch and the certificates under it', async ({ page, api }) => {
  const root = await createCA(api)
  const leaf = await createCA(api, { parentCAId: root.id })
  const other = await createCA(api)
  const cn = `${uid('tagged')}.example.com`
  await issueCert(api, leaf.id, { cn })
  await issueCert(api, other.id, { cn: `other-${cn}` })
  const tag = `Client, ${uid('a')}`
  try {
    await page.goto(`/cas?authority=${root.id}`)
    const side = page.getByRole('complementary', { name: root.common_name })
    await side.getByRole('button', { name: 'Edit', exact: true }).first().click()
    const dialog = page.getByRole('dialog', { name: 'Name, description and tag' })
    await dialog.getByLabel('Tag', { exact: true }).fill(tag)
    await dialog.getByRole('button', { name: 'Save' }).click()
    await expect(dialog).toHaveCount(0)

    await page.getByRole('combobox', { name: 'Filter by tag' }).selectOption(tag)
    await expect(page).toHaveURL(/[?&]tag=Client/)
    const tree = page.getByRole('tree', { name: 'Trust hierarchy' })
    await expect(tree.getByRole('treeitem')).toHaveCount(2)
    await tree.getByRole('treeitem', { name: leaf.common_name, exact: true }).click()
    await expect(page.getByRole('complementary', { name: leaf.common_name })).toContainText('Inherited from a parent CA')

    // The certificates: this branch only, after a reload too
    await page.goto(`/certificates?q=${cn}`)
    await expect(page.locator('#cert-scroll tbody .entity-name')).toHaveCount(2)
    await page.getByRole('combobox', { name: 'Filter by CA tag' }).selectOption(tag)
    await expect(page.locator('#cert-scroll tbody .entity-name')).toHaveCount(1)
    await page.reload()
    await expect(page.locator('#cert-scroll tbody .entity-name')).toHaveText([new RegExp(`^${cn}`)])
    await page.getByRole('combobox', { name: 'Filter by CA tag' }).selectOption({ label: 'No tag' })
    await expect(page.locator('#cert-scroll tbody .entity-name')).toHaveText([new RegExp(`^other-${cn}`)])
  } finally {
    await api.patch(`/cas/${root.id}`, { tag: null })
  }
})
