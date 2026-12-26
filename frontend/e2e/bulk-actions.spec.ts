import { test, expect, uid, createCA, issueCert } from './support/fixtures'

// The selection bars of the Certificates and Authorities lists (#486): the bulk routes of
// Operations, each refusal reported by name with the server's reason.

test('two certificates deleted together: the valid one is refused with its reason, the revoked one goes', async ({ page, api }) => {
  const ca = await createCA(api)
  const tag = uid('bulk')
  const valid = await issueCert(api, ca.id, { cn: `${tag}-valid.example.com` })
  const revoked = await issueCert(api, ca.id, { cn: `${tag}-revoked.example.com` })
  await api.post(`/certificates/${revoked.id}/revoke`, { reason: 'superseded' })

  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(tag)
  const main = page.getByRole('main')
  await expect(main.getByRole('button', { name: `${tag}-valid.example.com`, exact: true })).toBeVisible()
  await expect(main.getByRole('button', { name: `${tag}-revoked.example.com`, exact: true })).toBeVisible()
  await main.getByRole('checkbox', { name: `Select ${tag}-valid.example.com` }).check()
  await main.getByRole('checkbox', { name: `Select ${tag}-revoked.example.com` }).check()

  const bar = main.getByRole('group', { name: 'Selection' })
  await bar.getByRole('button', { name: 'Delete', exact: true }).click()
  const confirm = page.getByRole('dialog', { name: 'Delete 2 certificates?' })
  await expect(confirm).toContainText('1 is still valid')
  await expect(confirm).toContainText(`${tag}-valid.example.com`)
  await confirm.getByRole('button', { name: 'Delete', exact: true }).click()

  // The CA holds its key, so it publishes: a valid certificate is revoked before it is deleted
  const report = page.getByRole('dialog', { name: 'Some items were refused' })
  await expect(report).toContainText('Delete: 1 done, 1 refused.')
  await expect(report.locator(`[data-refused="${valid.id}"]`)).toContainText(`${tag}-valid.example.com`)
  await expect(report.locator(`[data-refused="${valid.id}"]`)).toContainText('Cannot delete a valid certificate: revoke it first')
  await report.getByRole('button', { name: 'Close', exact: true }).last().click()

  // The list is read again without the deleted one, and the selection is gone
  await expect(main.getByRole('button', { name: `${tag}-revoked.example.com`, exact: true })).toHaveCount(0)
  await expect(main.getByRole('button', { name: `${tag}-valid.example.com`, exact: true })).toBeVisible()
  await expect(bar).toHaveCount(0)
  expect((await api.status('GET', `/certificates/${revoked.id}`))).toBe(404)
  expect((await api.status('GET', `/certificates/${valid.id}`))).toBe(200)
})

test('an intermediate and its root selected together are deleted, the intermediate first', async ({ page, api }) => {
  const tag = uid('pair')
  const root = await createCA(api, { commonName: `${tag}-a-root` })
  const inter = await createCA(api, { parentCAId: root.id, commonName: `${tag}-b-int` })
  // The server lists the newest first, the child before its parent: reversed here, the root comes
  // first, so only the order the page sends puts the child before it
  await page.route(/\/api\/v2\/cas$/, async (route) => {
    if (route.request().method() !== 'GET') return route.continue()
    const response = await route.fetch()
    const body = await response.json()
    if (Array.isArray(body?.data)) body.data.reverse()
    await route.fulfill({ response, json: body })
  })

  await page.goto('/cas')
  await page.getByRole('group', { name: 'Display' }).getByRole('button', { name: 'List' }).click()
  await page.getByRole('searchbox', { name: 'Search the authorities' }).fill(tag)
  const table = page.locator('#ca-list-scroll')
  // The root ticked first
  await table.getByRole('checkbox', { name: `Select ${root.common_name}` }).check()
  await table.getByRole('checkbox', { name: `Select ${inter.common_name}` }).check()
  await page.getByRole('group', { name: 'Selection' }).getByRole('button', { name: 'Delete', exact: true }).click()
  await page.getByRole('dialog', { name: 'Delete 2 CAs?' }).getByRole('button', { name: 'Delete', exact: true }).click()

  await expect(table.getByRole('row', { name: new RegExp(tag) })).toHaveCount(0)
  await expect(page.getByRole('dialog', { name: 'Some items were refused' })).toHaveCount(0)
  expect(await api.status('GET', `/cas/${root.id}`)).toBe(404)
  expect(await api.status('GET', `/cas/${inter.id}`)).toBe(404)
  // A list read still in the route when the test ends must not fail the run outside the test
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})
