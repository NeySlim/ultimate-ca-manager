import { test, expect, uid } from './support/fixtures'

test('a setting saved on screen is read back, its bar there only while a change waits', async ({ page, api }) => {
  const stored = (await api.get('/settings/general')).lockout_duration
  const field = page.locator('#set-lockout_duration')
  const bar = page.locator('#settings-savebar')
  try {
    await page.goto('/settings?tab=security')
    await expect(field).toBeVisible()
    await expect(bar).toHaveCount(0)
    const value = (await field.inputValue()) === '17' ? '18' : '17'
    await field.fill(value)
    await bar.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(bar).toHaveCount(0)
    await page.reload()
    await expect(field).toHaveValue(value)
  } finally {
    await api.patch('/settings/general', { lockout_duration: stored })
  }
})

test('a checkbox of a dialog form sits beside its words', async ({ page, api }) => {
  // Configure opens the setup wizard: the full form is Edit's, on a provider made through the API
  const made = (await api.get('/sso/providers')).some((p) => p.provider_type === 'ldap') ? null
    : await api.post('/sso/providers', { name: uid('ldap'), provider_type: 'ldap', enabled: false,
      ldap_server: 'ldap.example.test', ldap_base_dn: 'dc=example,dc=test' })
  try {
    await page.goto('/settings?tab=sso')
    await page.locator('#set-sec-sso li').filter({ hasText: 'LDAP / Active Directory' }).getByRole('button', { name: /^Other actions for/ }).click()
    await page.getByRole('menuitem', { name: 'Edit', exact: true }).click()
    const box = page.locator('dialog[open]').getByRole('checkbox', { name: 'Enable provider' })
    await expect(box).toBeVisible()
    const [b, l] = await box.evaluate((el) => [el.getBoundingClientRect().toJSON(), el.closest('label')!.getBoundingClientRect().toJSON()])
    // One line: the box on the label's row, the words to its right
    expect(l.height).toBeLessThan(44)
    expect(b.left - l.left).toBeLessThan(2)
    expect(b.top + b.height / 2).toBeGreaterThan(l.top)
    expect(b.top + b.height / 2).toBeLessThan(l.bottom)
  } finally {
    if (made) await api.del(`/sso/providers/${made.id}`)
  }
})
