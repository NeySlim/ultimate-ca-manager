import { test, expect, createCA, issueCert, uid, strongPassword, type Api } from './support/fixtures'
import type { Page } from '@playwright/test'

// A permission limited to some CAs (#464). The role editor and the session are the server's own;
// the certificate and CA routes answer as their CA-scoped versions do (only the scope's objects,
// 404 outside it), from the administrator's real records.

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

/** The certificate and CA reads of a limited account, as the scoped routes answer them. */
async function answerAsScoped(page: Page, api: Api, mine: { ca: Record<string, unknown>, cert: Record<string, unknown> }, other: { cert: { id: number } }) {
  const cert = await api.get(`/certificates/${mine.cert.id}`)
  await page.route(/\/api\/v2\/cas\?for=/, route => route.fulfill({ json: { data: [mine.ca] } }))
  await page.route(/\/api\/v2\/certificates\/stats/, route => route.fulfill({ json: { data: { valid: 1, expiring: 0, expired: 0, revoked: 0, total: 1 } } }))
  await page.route(/\/api\/v2\/certificates(\?.*)?$/, route => route.fulfill({ json: { data: [cert], meta: { total: 1, page: 1, per_page: 25 } } }))
  await page.route(new RegExp(`/api/v2/certificates/${other.cert.id}$`), route => route.fulfill({
    status: 404, contentType: 'application/problem+json',
    json: { type: 'about:blank', title: 'Not Found', status: 404, detail: 'Certificate not found' },
  }))
  return cert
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

  await answerAsScoped(page, api, { ca: caMine, cert: certMine }, { cert: certOther })
  await page.goto('/certificates')
  const main = page.getByRole('main')
  await expect(main.getByText(certMine.common_name).first()).toBeVisible()
  await expect(main.getByText(certOther.common_name)).toHaveCount(0)

  // Issue shows on a write held on one CA; the form offers that CA only
  await page.getByRole('button', { name: 'Issue', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Issue a certificate' })
  const authority = dialog.getByLabel('Authority')
  await expect(authority.locator('option:not([value=""])')).toHaveCount(1)
  await expect(authority.locator(`option[value="${caMine.id}"]`)).toHaveCount(1)
  await dialog.getByRole('button', { name: 'Cancel' }).first().click()

  // A link to a certificate of another CA: the server answers 404, the dock says it no longer exists
  await page.goto(`/certificates?item=${certOther.id}`)
  await expect(page.getByText(`Item #${certOther.id} no longer exists.`)).toBeVisible()
})
