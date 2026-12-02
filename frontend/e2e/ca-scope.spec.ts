import { test, expect, createCA, issueCert, uid, strongPassword, type Api } from './support/fixtures'

// A permission limited to some CAs (#464): two CAs made through the API, a role limited to one,
// and the limited account signed in; every answer is the server's own.

async function scopedRole(api: Api, caId: number) {
  return api.post('/rbac/roles', {
    name: uid('scoped-desk'), description: 'Desk of one CA', permissions: ['read:templates'],
    scoped_permissions: ['read:certificates', 'write:certificates'], ca_ids: [caId],
  })
}

async function limitedAccount(api: Api, roleId: number) {
  const username = uid('desk').replace(/-/g, '_')
  const password = strongPassword()
  await api.post('/users', { username, password, email: `${username}@example.test`, role: 'none', custom_role_id: roleId })
  return { username, password }
}

test('the role editor limits a permission to the CAs it checks', async ({ page, api }) => {
  const ca = await createCA(api)
  const role = await api.post('/rbac/roles', { name: uid('editor-role'), description: '', permissions: [] })
  await page.goto(`/rbac?item=${role.id}&section=permissions`)
  const dock = page.getByRole('complementary')
  await dock.getByRole('checkbox', { name: 'Read: Certificates', exact: true }).check()
  await dock.getByRole('button', { name: 'Read: Certificates: selected CAs only' }).click()
  await expect(dock.getByRole('button', { name: 'Read: Certificates: selected CAs only' })).toHaveAttribute('aria-pressed', 'true')
  await dock.getByRole('tab', { name: 'Scope: CA' }).click()
  await dock.getByRole('group', { name: 'CAs of the scope' }).getByRole('checkbox', { name: ca.descr || ca.common_name, exact: true }).check()
  await dock.getByRole('button', { name: 'Save Changes' }).click()
  await expect.poll(async () => {
    const saved = await api.get(`/rbac/roles/${role.id}`)
    return [saved.scoped_permissions, saved.ca_ids, saved.permissions]
  }).toEqual([['read:certificates'], [ca.id], []])
})

test('a No access account is flagged until a role or a group grants it something', async ({ page, api }) => {
  const username = uid('nobody').replace(/-/g, '_')
  await api.post('/users', { username, password: strongPassword(), email: `${username}@example.test`, role: 'none' })
  await page.goto('/users')
  await page.getByRole('main').getByRole('searchbox').fill(username)
  await page.getByRole('main').getByRole('button', { name: username, exact: true }).click()
  await expect(page.getByRole('complementary').getByText('This account has no access: no custom role and no group grants it a permission.')).toBeVisible()
})

test('an account limited to one CA: its certificates, its CA to issue from, and a link outside it', async ({ api, signIn }) => {
  const caMine = await createCA(api)
  const caOther = await createCA(api)
  const certMine = await issueCert(api, caMine.id)
  const certOther = await issueCert(api, caOther.id)
  const role = await scopedRole(api, caMine.id)
  const desk = await limitedAccount(api, role.id)
  const { page, api: own } = await signIn(desk.username, desk.password)

  // The session the server opens carries the scope
  const session = await own.get('/auth/verify')
  expect(session.role).toBe('none')
  expect(session.ca_scopes).toEqual({ 'read:certificates': [caMine.id], 'write:certificates': [caMine.id] })

  // The role has no read:cas: the CA lists come from /cas?for=, which needs none
  await page.goto('/certificates')
  const main = page.getByRole('main')
  await expect(main.getByText(certMine.common_name).first()).toBeVisible()
  await expect(main.getByText(certOther.common_name)).toHaveCount(0)

  // Issue shows on a write held on one CA, and its form offers that CA only; Import (Smart
  // Import) needs the write on every CA
  const issue = page.getByRole('button', { name: 'Issue', exact: true })
  await expect(issue).toBeVisible()
  await expect(page.getByRole('button', { name: 'Import', exact: true })).toHaveCount(0)
  await issue.click()
  const dialog = page.getByRole('dialog', { name: 'Issue a certificate' })
  const authority = dialog.getByLabel('Authority')
  await expect(authority.locator('option:not([value=""])')).toHaveCount(1)
  await expect(authority.locator(`option[value="${caMine.id}"]`)).toHaveCount(1)
  await dialog.getByRole('button', { name: 'Cancel' }).first().click()

  // A link to a certificate of another CA: the server answers 404, the dock says it no longer exists
  await page.goto(`/certificates?item=${certOther.id}`)
  await expect(page.getByText(`Item #${certOther.id} no longer exists.`)).toBeVisible()
})
