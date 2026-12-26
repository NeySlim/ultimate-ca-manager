import { test, expect, createCA, issueCert, createUser } from './support/fixtures'
import { panelOption } from './support/shell'

const EPS = 0.5
type Box = { x: number; y: number; width: number; height: number }
const box = async (locator): Promise<Box> => {
  const b = await locator.boundingBox()
  expect(b).not.toBeNull()
  return b as Box
}
const apart = (a: Box, b: Box) =>
  a.x + a.width <= b.x + EPS || b.x + b.width <= a.x + EPS || a.y + a.height <= b.y + EPS || b.y + b.height <= a.y + EPS

test('the dock sits in the page, beside the list then under it, down to the window\'s edge', async ({ api, signIn }) => {
  const cert = await issueCert(api, (await createCA(api)).id)
  // The dock's position is written on an account of this test's own: the shared one is read by specs running beside it
  const user = await createUser(api, 'admin')
  const { page } = await signIn(user.username, user.password)
  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(cert.common_name)
  await page.getByRole('main').getByRole('button', { name: cert.common_name, exact: true }).click()
  const dock = page.locator('#inspector')
  await expect(dock).toBeVisible()
  const view = page.viewportSize()!
  // The bar of the 2.x window manager is gone, and the dock leaves close-on-navigate to the account preferences
  await expect(page.getByText('Close on navigate')).toHaveCount(0)
  await expect(dock.getByRole('button', { name: 'Close on navigate' })).toHaveCount(0)

  const check = async () => {
    const d = await box(dock)
    const main = await box(page.getByRole('main'))
    // The list ends where the dock starts, so its last row scrolls into view
    expect(apart(await box(page.getByRole('main').locator('.table-container')), d)).toBe(true)
    expect(d.y + d.height).toBeLessThanOrEqual(main.y + main.height + EPS)
    expect(Math.abs(main.y + main.height - view.height)).toBeLessThanOrEqual(EPS)
  }
  await expect(page.locator('.atl #app')).toHaveClass(/dock-right/)
  await check()
  await panelOption(dock, 'dock-side')
  await expect(page.locator('.atl #app')).not.toHaveClass(/dock-right/)
  await check()
})
