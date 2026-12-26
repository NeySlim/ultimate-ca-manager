import { test, expect, createUser } from './support/fixtures'

// WebAuthn takes a domain for its relying party, never an address: the instance is reached as localhost
test.use({ baseURL: process.env.UCM_E2E_BASE_URL?.replace('//127.0.0.1:', '//localhost:') })

test('a security key registered on screen is asked as the second factor of the next sign-in', async ({ api, signIn }) => {
  const user = await createUser(api, 'viewer')
  const { page, api: own } = await signIn(user.username, user.password)
  // Chromium's virtual authenticator answers the browser's WebAuthn calls, its user present and verified
  const cdp = await page.context().newCDPSession(page)
  await cdp.send('WebAuthn.enable')
  await cdp.send('WebAuthn.addVirtualAuthenticator', { options: {
    protocol: 'ctap2', transport: 'usb', hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true,
  } })

  await page.goto('/account')
  await page.getByRole('navigation', { name: 'Account sections' }).getByRole('link', { name: 'Security', exact: true }).click()
  await page.getByRole('button', { name: 'Add Key' }).click()
  const dialog = page.getByRole('dialog', { name: 'Register Security Key' })
  await dialog.getByLabel('Key Name').fill('E2E virtual key')
  await dialog.getByRole('button', { name: 'Register Key' }).click()
  const proof = page.getByRole('dialog', { name: 'Confirm it is you' })
  await proof.locator('input[type="password"]').fill(user.password)
  await proof.getByRole('button', { name: 'Confirm', exact: true }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByText('E2E virtual key')).toBeVisible()
  const keys = await own.get('/webauthn/credentials')
  expect((Array.isArray(keys) ? keys : keys.items || keys.credentials).map((k) => k.name)).toEqual(['E2E virtual key'])

  // Turning the key on renews the session: the page shows it on, the sign-in below proves the server asks for it
  await page.getByRole('button', { name: 'Turn on' }).click()
  await expect(page.getByRole('button', { name: 'Turn off' })).toBeVisible()

  // Signed out from the account menu, the password leads to the key, and the key to the console
  await page.getByRole('button', { name: new RegExp(`^Account: ${user.username}, `) }).click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in', exact: true })).toBeVisible()
  await page.getByLabel('Username', { exact: true }).fill(user.username)
  await page.getByLabel('Password', { exact: true }).fill(user.password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Two-factor authentication' })).toBeVisible()
  await page.getByRole('button', { name: 'Use a security key' }).click()
  // Signed in again, back on the page left
  await expect(page.getByRole('button', { name: new RegExp(`^Account: ${user.username}, `) })).toBeVisible()
  await expect(page).not.toHaveURL(/\/login/)
  const verify = await (await page.request.get('/api/v2/auth/verify')).json()
  expect(verify.data).toMatchObject({ authenticated: true, user: { username: user.username } })
})

test('a key refused is said under its button in the same words, account known or not', async ({ page }) => {
  await page.context().clearCookies()
  const cdp = await page.context().newCDPSession(page)
  await cdp.send('WebAuthn.enable')
  // An authenticator that holds no key of these accounts: the browser answers as it does for a cancelled request
  await cdp.send('WebAuthn.addVirtualAuthenticator', { options: {
    protocol: 'ctap2', transport: 'usb', hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true,
  } })
  await page.goto('/login')
  const key = page.getByRole('button', { name: /^Sign in with a security key/ })
  await expect(key).toContainText('Enter your username first')
  const said: string[] = []
  for (const name of ['admin', `ghost-${Date.now()}`]) {
    await page.getByLabel('Username', { exact: true }).fill(name)
    await expect(key).toContainText(`For the account "${name}"`)
    await key.click()
    const refusal = page.locator('#login-key-error')
    await expect(refusal).toContainText(`"${name}"`, { timeout: 20_000 })
    said.push((await refusal.innerText()).replace(name, 'NAME'))
    const b = (await key.boundingBox())!
    const r = (await refusal.boundingBox())!
    // Right under the button, within its width
    expect(r.y - (b.y + b.height)).toBeGreaterThanOrEqual(0)
    expect(r.y - (b.y + b.height)).toBeLessThanOrEqual(16)
    expect(r.x).toBeGreaterThanOrEqual(b.x - 1)
    expect(r.x + r.width).toBeLessThanOrEqual(b.x + b.width + 1)
  }
  expect(said[0]).toBe('No security key was accepted for "NAME". The key may belong to another account, or the request was cancelled.')
  expect(said[1]).toBe(said[0])
})
