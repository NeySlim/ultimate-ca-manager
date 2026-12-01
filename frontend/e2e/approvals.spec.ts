import { test, expect, createCA, createUser, uid, type Api } from './support/fixtures'

async function issued(api: Api, cn: string) {
  const data = await api.get(`/certificates?search=${encodeURIComponent(cn)}&per_page=100`)
  return ((Array.isArray(data) ? data : data.items || data.certificates) as any[]).filter((c) => c.common_name === cn)
}

// A request a policy holds, decided on the Approvals page against the real server: no queue is routed
test('an issuance a policy holds is approved on the Approvals page, and the certificate is issued', async ({ page, api, signIn }) => {
  const ca = await createCA(api)
  // Scoped to this CA: the issuances of the other tests are not held
  await api.post('/policies', { name: uid('approval'), ca_id: ca.id, requires_approval: true, min_approvers: 1, operations: ['issuance'] })
  const operator = await createUser(api, 'operator')
  const { api: own } = await signIn(operator.username, operator.password)
  const cn = `${uid('held')}.example.com`
  const held = await own.post('/certificates', { cn, ca_id: ca.id, validity_days: 90 })
  expect(held).toMatchObject({ approval_required: true, status: 'pending_approval' })
  expect(await issued(api, cn)).toHaveLength(0)

  await page.goto('/approvals')
  const name = new RegExp(`^Approve .*${cn.replace(/\./g, '\\.')}$`)
  await page.getByRole('main').getByRole('button', { name }).click()
  const dialog = page.getByRole('dialog', { name: 'Approve the request' })
  await expect(dialog.getByTestId('decision-list')).toContainText(`#${held.approval_id}`)
  await dialog.getByLabel(/^Reason/).fill('Checked by the end-to-end suite')
  await dialog.getByRole('button', { name: 'Approve', exact: true }).click()
  await expect(dialog).toBeHidden()

  // The request leaves the queue; the server approved it and issued the certificate it held
  await expect(page.getByRole('main').getByRole('button', { name })).toHaveCount(0)
  await expect.poll(async () => (await api.get(`/approvals/${held.approval_id}`)).status).toBe('approved')
  const certs = await issued(api, cn)
  expect(certs).toHaveLength(1)
  expect(certs[0]).toMatchObject({ issuer: `CN=${ca.common_name}`, revoked: false })
})
