import { test, expect, createCA } from './support/fixtures'
import type { Page, Route } from '@playwright/test'

// #483: the CA/Browser Forum mode is turned on from the CA panel through its preflight. The
// server's preflight downloads the Debian weak key lists (130 MB from the network), so here the
// preflight and the activation answer in the server's shapes; the server side has its own tests.
const BLOCKER = {
  severity: 'blocker', section: '4.2.2.1', code: 'cabf.caa_identity_missing',
  message: 'no CAA issuer domain name is configured (acme_caa_identifiers or acme_public_vhost)',
}
const DUTIES = { severity: 'warning', section: '1.1', code: 'cabf.operator_duties', message: 'Domain validation outside ACME remains the operator\'s duty' }
const preflight = (id: number, blocked: boolean) => ({
  data: {
    ca_id: id, cabf_mode: false, br_version: '2.3.2', can_enable: !blocked,
    findings: blocked ? [BLOCKER, DUTIES] : [DUTIES],
    issued_before_activation: { active: 0, checked: 0, nonconform: 0, nonconform_ids: [], truncated: false },
  },
})

// After the activation, every read of the CA says it is in the mode, as the server would
async function inMode(page: Page, id: number, on: { at: string | null }) {
  const patch = (ca: any) => (ca?.id === id && on.at ? { ...ca, cabf_mode: true, cabf_validation_type: 'dv', cabf_enabled_at: on.at } : ca)
  await page.route(/\/api\/v2\/cas(\/\d+)?(\?.*)?$/, async (route: Route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    try {
      const response = await route.fetch()
      const body = await response.json()
      const data = Array.isArray(body?.data) ? body.data.map(patch) : patch(body?.data)
      await route.fulfill({ response, json: { ...body, data } })
    } catch { /* the page went on while the read was out */ }
  })
}

test('the mode is turned on through its preflight: blocked, then on', async ({ page, api }) => {
  const ca = await createCA(api)
  let blocked = true
  const on = { at: null as string | null }
  let sent: any = null
  await page.route(`**/api/v2/cas/${ca.id}/cabf-preflight`, (route) => route.fulfill({ json: preflight(ca.id, blocked) }))
  await page.route(`**/api/v2/cas/${ca.id}`, async (route) => {
    if (route.request().method() !== 'PATCH') return route.fallback()
    sent = route.request().postDataJSON()
    on.at = new Date().toISOString()
    const current = await api.get(`/cas/${ca.id}`)
    await route.fulfill({ json: { data: { ...current, cabf_mode: true, cabf_validation_type: sent.cabfValidationType, cabf_enabled_at: on.at } } })
  })
  await inMode(page, ca.id, on)

  await page.goto(`/cas?authority=${ca.id}`)
  const side = page.getByRole('complementary', { name: ca.common_name })
  const section = side.getByTestId('cabf-mode')
  await expect(section.getByRole('heading', { name: 'CA/Browser Forum mode' })).toBeVisible()
  await expect(section.locator('.row', { has: page.locator('dt', { hasText: /^State/ }) })).toContainText('Off')
  await expect(side.locator('[data-mark="cabf"]')).toHaveCount(0)

  // Blocked: each finding with its section, the setting that corrects it, and no confirmation
  await section.getByRole('button', { name: 'Turn on' }).click()
  let dialog = page.getByTestId('cabf-activate-dialog')
  await expect(dialog.getByTestId('cabf-verdict')).toContainText('Blocked')
  const row = dialog.locator('li', { hasText: BLOCKER.message })
  await expect(row).toContainText('BR 4.2.2.1')
  await expect(row).toContainText('cabf.caa_identity_missing')
  await expect(dialog.getByTestId('cabf-confirm')).toBeDisabled()
  await row.getByRole('button', { name: 'CAA identity' }).click()
  await expect(page).toHaveURL(/\/acme\?tab=config/)

  // Corrected: the preflight lets it through, the type is chosen, the mode is on
  blocked = false
  await page.goto(`/cas?authority=${ca.id}`)
  await section.getByRole('button', { name: 'Turn on' }).click()
  dialog = page.getByTestId('cabf-activate-dialog')
  await expect(dialog.getByTestId('cabf-verdict')).toContainText('Ready')
  await dialog.getByLabel('Default validation type').selectOption('dv')
  await dialog.getByTestId('cabf-confirm').click()
  await expect(dialog).toBeHidden()
  expect(sent).toEqual({ cabfMode: true, cabfValidationType: 'dv' })
  const state = section.locator('.row', { has: page.locator('dt', { hasText: /^State/ }) })
  await expect(state).toContainText('On')
  await expect(section).toContainText('DV')
  await expect(side.locator('[data-mark="cabf"]').first()).toHaveText('CA/B')
  await expect(section.getByRole('button', { name: 'Turn off' })).toBeVisible()
  // Reads still out when the test ends are left alone
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test('Create CA under a parent in the mode sends the serverAuth EKU it requires', async ({ page, api }) => {
  const root = await createCA(api)
  await inMode(page, root.id, { at: new Date().toISOString() })
  let sent: any = null
  await page.route(/\/api\/v2\/cas(\?.*)?$/, async (route: Route) => {
    if (route.request().method() !== 'POST') return route.fallback()
    sent = route.request().postDataJSON()
    // Answered as the server refuses a subordinate without EKU (BR 7.1.2.6), so the test reads the payload
    await route.fulfill({ status: 400, json: { type: 'urn:ucm:problem:cabf-refused', title: 'Refused', status: 400,
      detail: 'stop', details: { br_version: '2.3.2', violations: [] } } })
  })
  await page.goto('/cas')
  await page.getByRole('button', { name: 'Create CA', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Create a certificate authority' })
  await dialog.getByLabel('Common Name (CN)').fill('CABF subordinate')
  await dialog.getByLabel('Type', { exact: true }).selectOption('intermediate')
  const parent = dialog.getByLabel('Parent CA')
  await parent.selectOption({ label: (await parent.locator('option', { hasText: root.common_name }).first().textContent()) || root.common_name })
  await expect(dialog.getByTestId('cabf-inherited')).toBeVisible()
  await dialog.getByRole('button', { name: 'Create CA' }).click()
  await expect.poll(() => sent).not.toBeNull()
  expect(sent.extendedKeyUsage).toEqual(['serverAuth'])
  expect(String(sent.parentCAId)).toBe(String(root.id))
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})
