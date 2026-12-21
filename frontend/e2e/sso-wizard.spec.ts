import { test, expect } from './support/fixtures'

// RFC 5737 TEST-NET-1: accepted as an IdP address, answers nothing, so the reachability test fails
const IDP = 'https://192.0.2.1'

const row = (page, name: string) => page.locator('#set-sec-sso li').filter({ hasText: name })

test('OIDC custom: step 2 creates a disabled provider, the test on a non-routable literal IP offers Continue anyway, closing then reopening resumes at step 2', async ({ page, api }) => {
  await page.goto('/settings?tab=sso')
  await row(page, 'OAuth2 / OIDC').getByRole('button', { name: 'Configure' }).click()
  const wizard = page.getByTestId('sso-wizard')
  const title = wizard.locator('#sso-wizard-step-title')
  await expect(title).toHaveText('Type')
  await wizard.locator('#sso-wizard-next').click()

  await expect(title).toHaveText('Exchange')
  await wizard.locator('#sso-oauth2-client-id').fill('ucm-e2e')
  await wizard.locator('#sso-oauth2-client-secret').fill('e2e-secret-Zq81')
  await wizard.locator('#sso-oauth2-auth-url').fill(`${IDP}/authorize`)
  await wizard.locator('#sso-oauth2-token-url').fill(`${IDP}/token`)
  await wizard.locator('#sso-wizard-next').click()

  const problem = wizard.getByTestId('sso-wizard-problem')
  // The reason is said: an address that answers nothing is a timeout
  await expect(problem).toContainText('The server did not answer in time', { timeout: 30_000 })
  await expect(problem.getByRole('button', { name: 'Continue anyway' })).toBeVisible()
  const saved = (await api.get('/sso/providers')).find((p) => p.provider_type === 'oauth2')
  expect(saved).toMatchObject({ enabled: false, oauth2_client_id: 'ucm-e2e', oauth2_auth_url: `${IDP}/authorize` })

  try {
    await wizard.getByRole('button', { name: 'Close', exact: true }).click()
    await expect(wizard).toBeHidden()
    await row(page, 'OAuth2 / OIDC').getByRole('button', { name: 'Resume setup' }).click()
    await expect(title).toHaveText('Exchange')
    await expect(wizard.locator('#sso-oauth2-client-id')).toHaveValue('ucm-e2e')

    // Saved again in place, then on past the failed test
    await wizard.locator('#sso-wizard-next').click()
    await problem.getByRole('button', { name: 'Continue anyway' }).click({ timeout: 30_000 })
    await expect(title).toHaveText('Trial')
    const listed = (await api.get('/sso/providers')).filter((p) => p.provider_type === 'oauth2')
    expect(listed).toHaveLength(1)
    expect(listed[0]).toMatchObject({ id: saved.id, enabled: false })
  } finally {
    await api.del(`/sso/providers/${saved.id}`)
  }
})

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('the step bar stays on one line at phone width', async ({ page, api }) => {
    void api // signs the page in
    await page.goto('/settings?tab=sso')
    await row(page, 'SAML 2.0').getByRole('button', { name: 'Configure' }).click()
    const steps = page.getByTestId('sso-wizard').locator('ol.steps')
    await expect(steps).toBeVisible()
    const tops = await steps.locator(':scope > li').evaluateAll((items) => items.map((li) => Math.round(li.getBoundingClientRect().top)))
    expect(tops).toHaveLength(5)
    expect(new Set(tops).size).toBe(1)
    const [bar, dialog] = await Promise.all([steps.boundingBox(), page.getByTestId('sso-wizard').boundingBox()])
    expect(bar!.x + bar!.width).toBeLessThanOrEqual(dialog!.x + dialog!.width + 1)
  })
})
