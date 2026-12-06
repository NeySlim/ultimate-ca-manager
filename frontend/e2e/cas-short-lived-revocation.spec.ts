import { test, expect, createCA } from './support/fixtures'

// #477, decision D3: a CA made in 3.7 issues short certificates without revocation pointers until
// its exemption is set in its details; the switch is the API's shortLivedRevocation
test('the exemption of short certificates is read and switched in the CA details', async ({ page, api }) => {
  const ca = await createCA(api)
  expect((await api.get(`/cas/${ca.id}`)).short_lived_revocation).toBe(false)
  await page.goto(`/cas?authority=${ca.id}`)
  const side = page.getByRole('complementary', { name: ca.common_name })
  const row = side.locator('.row', { has: page.locator('dt', { hasText: /^Revocation of short certificates$/ }) })
  await expect(row).toContainText('None under 7 days')

  await row.getByRole('button', { name: 'Keep pointers' }).click()
  await expect(row).toContainText('Kept (exemption)')
  expect((await api.get(`/cas/${ca.id}`)).short_lived_revocation).toBe(true)

  await row.getByRole('button', { name: 'End the exemption' }).click()
  await expect(row).toContainText('None under 7 days')
  expect((await api.get(`/cas/${ca.id}`)).short_lived_revocation).toBe(false)
})
