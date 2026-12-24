import type { APIRequestContext, Page } from '@playwright/test'
import { test, expect, createUser, strongPassword, totp, Api, ApiError } from './support/fixtures'

test('a password changed on screen is the one that signs in', async ({ api, signIn, request }) => {
  const user = await createUser(api, 'viewer')
  const { page } = await signIn(user.username, user.password)
  const next = strongPassword()
  await page.goto('/account')
  await page.getByRole('navigation', { name: 'Account sections' }).getByRole('link', { name: 'Security', exact: true }).click()
  await page.getByRole('button', { name: 'Change Password' }).click()
  const dialog = page.getByRole('dialog', { name: 'Change Password' })
  await dialog.getByLabel('Current Password').fill(user.password)
  await dialog.getByLabel('New Password', { exact: false }).first().fill(next)
  await dialog.getByLabel('Confirm New Password').fill(next)
  await dialog.getByRole('button', { name: 'Change Password' }).click()
  await expect(dialog).toBeHidden()

  await Api.login(request, user.username, next)
  await expect(Api.login(request, user.username, user.password)).rejects.toBeInstanceOf(ApiError)
})

test('TOTP enrolled on screen is asked at the next sign-in', async ({ api, signIn, request }) => {
  const user = await createUser(api, 'viewer')
  const { page } = await signIn(user.username, user.password)
  await page.goto('/account')
  await page.getByRole('navigation', { name: 'Account sections' }).getByRole('link', { name: 'Security', exact: true }).click()
  const enrolment = page.waitForResponse(r => r.url().endsWith('/api/v2/account/2fa/enable'))
  await page.getByRole('button', { name: 'Enable 2FA' }).click()
  const { data } = await (await enrolment).json()
  const dialog = page.getByRole('dialog')
  // The key under the QR code is the one the app needs
  const shown = await dialog.getByLabel('Or enter this key in the app:').inputValue()
  expect(shown).toBe(data.secret)
  await dialog.getByPlaceholder(/\d{6}|code/i).fill(totp(shown))
  const confirmation = page.waitForResponse(r => r.url().endsWith('/api/v2/account/2fa/confirm'))
  await dialog.getByRole('button', { name: 'Verify & Enable' }).click()
  const confirmed = await confirmation
  expect(confirmed.status()).toBe(200)
  const codes: string[] = (await confirmed.json()).data.backup_codes
  expect(codes.length).toBeGreaterThan(0)

  const first = await request.post('/api/v2/auth/login', { data: { username: user.username, password: user.password } })
  expect((await first.json()).data).toMatchObject({ requires_2fa: true })
  expect((await request.post('/api/v2/auth/login/2fa', { data: { code: codes[0] } })).status()).toBe(200)
})

test('a user with TOTP signs in on the sign-in screen with the code of the moment', async ({ page, api, signIn }) => {
  const user = await createUser(api, 'viewer')
  const { api: own } = await signIn(user.username, user.password)
  const { secret } = await own.post('/account/2fa/enable')
  // Confirmed with the previous step's code: a code is taken once, the sign-in gives the current one
  await own.post('/account/2fa/confirm', { code: totp(secret, Date.now() - 30_000) })

  await page.context().clearCookies()
  await page.goto('/login')
  await page.getByLabel('Username', { exact: true }).fill(user.username)
  await page.getByLabel('Password', { exact: true }).fill(user.password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Two-factor authentication' })).toBeVisible()
  await page.getByLabel('Verification code').fill(totp(secret))
  await page.getByRole('button', { name: 'Verify', exact: true }).click()

  await expect(page.getByRole('heading', { level: 1, name: 'Overview' })).toBeVisible()
  const verify = await (await page.request.get('/api/v2/auth/verify')).json()
  expect(verify.data).toMatchObject({ authenticated: true, user: { username: user.username } })
})

test('a user with TOTP signs in on the sign-in screen with a backup code', async ({ page, api, signIn }) => {
  const user = await createUser(api, 'viewer')
  const { api: own } = await signIn(user.username, user.password)
  const { secret } = await own.post('/account/2fa/enable')
  const { backup_codes } = await own.post('/account/2fa/confirm', { code: totp(secret) })

  await page.context().clearCookies()
  await page.goto('/login')
  await page.getByLabel('Username', { exact: true }).fill(user.username)
  await page.getByLabel('Password', { exact: true }).fill(user.password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await page.getByRole('button', { name: 'Use a backup code' }).click()
  // Typed key by key, lower case and without dashes: the field takes letters and leaves them alone
  const typed = String(backup_codes[0]).replaceAll('-', '').toLowerCase()
  const field = page.getByLabel('Backup code', { exact: true })
  await field.pressSequentially(typed)
  await expect(field).toHaveValue(typed)
  await page.getByRole('button', { name: 'Verify', exact: true }).click()

  await expect(page.getByRole('heading', { level: 1, name: 'Overview' })).toBeVisible()
})

// The server never takes back an identifier it replaced (session fixation): a request the page
// sent with it is refused, and the page checks its current session and sends that request again.
async function stalePageRequest(page: Page, request: APIRequestContext, renew: () => Promise<unknown>) {
  await page.goto('/account')
  await expect(page.getByRole('region', { name: 'Security', exact: true })).toBeVisible()
  const before = (await page.context().cookies()).find(c => c.name === 'session')!.value
  await renew()
  const after = (await page.context().cookies()).find(c => c.name === 'session')!.value
  expect(after).not.toBe(before)

  const statuses: number[] = []
  page.on('response', r => { if (r.url().endsWith('/api/v2/account/profile')) statuses.push(r.status()) })
  // The first profile request of the next page carries the replaced identifier
  await page.route('**/api/v2/account/profile', async route => {
    const stale = await request.get(route.request().url(), { headers: { Cookie: `session=${before}` } })
    await route.fulfill({ response: stale })
  }, { times: 1 })
  await page.reload()
  await expect(page.getByRole('region', { name: 'Security', exact: true })).toBeVisible()
  await expect.poll(() => statuses).toEqual([401, 200])
  await expect(page).toHaveURL(url => url.pathname.startsWith('/account'))
  expect((await (await page.request.get('/api/v2/auth/verify')).json()).data.authenticated).toBe(true)
}

test('a request still carrying the identifier a TOTP confirmation replaced keeps the page signed in', async ({ api, signIn, request }) => {
  const user = await createUser(api, 'viewer')
  const { page, api: own } = await signIn(user.username, user.password)
  await stalePageRequest(page, request, async () => {
    const { secret } = await own.post('/account/2fa/enable')
    await own.post('/account/2fa/confirm', { code: totp(secret) })
  })
})

test('a request still carrying the identifier a password change replaced keeps the page signed in', async ({ api, signIn, request }) => {
  const user = await createUser(api, 'viewer')
  const { page, api: own } = await signIn(user.username, user.password)
  await stalePageRequest(page, request, () =>
    own.post('/account/password', { current_password: user.password, new_password: strongPassword() }))
})

test('a request still carrying the identifier closing the other sessions replaced keeps the page signed in', async ({ api, signIn, request }) => {
  const user = await createUser(api, 'viewer')
  const { page, api: own } = await signIn(user.username, user.password)
  await stalePageRequest(page, request, () => own.post('/account/sessions/revoke-all'))
})

test('the account menu writes the end of the session in the session\'s value, under its delay', async ({ api, signIn }) => {
  const user = await createUser(api, 'viewer')
  const { page } = await signIn(user.username, user.password)
  await page.goto('/certificates')
  await page.getByRole('button', { name: /^Account: / }).click()
  const menu = page.locator('#user-menu')
  const session = menu.locator('.user-facts .row', { has: page.locator('dt', { hasText: 'Session' }) })
  const value = session.locator('dd.v')
  const ends = value.locator('.sub')
  await expect(ends).toHaveText(/^Ends /)
  const dt = (await session.locator('dt').boundingBox())!
  const v = (await value.boundingBox())!
  const e = (await ends.boundingBox())!
  const m = (await menu.boundingBox())!
  // In the value's own cell: its left edge, under the delay and under the term, inside the menu
  expect(Math.abs(e.x - v.x)).toBeLessThanOrEqual(1)
  expect(e.y).toBeGreaterThanOrEqual(dt.y + dt.height - 1)
  expect(e.x + e.width).toBeLessThanOrEqual(m.x + m.width)
  // One term, one value: no dd of its own falls in the term column
  await expect(session.locator(':scope > dd')).toHaveCount(1)
})
