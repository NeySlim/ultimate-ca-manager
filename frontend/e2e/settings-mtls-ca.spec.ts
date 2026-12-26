import { test, expect, uid } from './support/fixtures'

// A CA named by a setting can be released on screen. Saving mTLS settings reloads the TLS listener,
// and the services are switched off here: this file runs alone (playwright.config.ts)
test.describe.configure({ mode: 'serial' })

test('a CA left as mTLS trusted CA is cleared on screen, then deleted (#522)', async ({ page, api }) => {
  const ca = await api.post('/cas', { commonName: uid('mtls-ca'), keyType: 'RSA', keySize: 2048, validityYears: 1, type: 'root' })
  const settings = async () => api.get('/mtls/settings')
  // The listener reloads after each save: wait for it to answer again
  const save = async (body: object) => {
    await api.put('/mtls/settings', body)
    await expect(async () => { await settings() }).toPass()
  }
  try {
    await save({ enabled: true, required: false, trusted_ca_id: ca.refid })
    await save({ enabled: false })

    await page.goto('/settings?tab=security')
    const field = page.locator('#set-mtls_trusted_ca_id')
    await expect(field).toHaveValue(ca.refid)
    await page.getByRole('button', { name: /^mTLS Authentication/ }).click()
    await field.selectOption({ label: 'None' })
    await page.locator('#settings-savebar').getByRole('button', { name: 'Save', exact: true }).click()
    await expect.poll(async () => (await settings().catch(() => ({ trusted_ca_id: 'reloading' }))).trusted_ca_id).toBeNull()
    await expect(field).toHaveCount(0)

    await api.del(`/cas/${ca.id}`)
    expect((await api.call('GET', `/cas/${ca.id}`, undefined, false)).status).toBe(404)
  } finally {
    const now = await settings()
    if (now.enabled || now.trusted_ca_id) await save({ enabled: false, required: false, trusted_ca_id: null })
    if ((await api.call('GET', `/cas/${ca.id}`, undefined, false)).status === 200) await api.del(`/cas/${ca.id}`)
  }
})

// The same trap on the protocol pages: the CA field was greyed with its service off
const SERVICES = [
  { name: 'EST', config: '/est/config', page: '/est-config?tab=config', field: '#set-ca_id', key: 'ca_id', by: 'id' },
  { name: 'TSA', config: '/tsa/config', page: '/tsa-config?tab=config', field: '#set-ca_refid', key: 'ca_refid', by: 'refid' },
  { name: 'ACME', config: '/acme/settings', page: '/acme?tab=config', field: '#set-issuing_ca_id', key: 'issuing_ca_id', by: 'id' },
] as const

for (const service of SERVICES) {
  test(`the CA of ${service.name} is cleared on screen with the service off, then deleted (#522)`, async ({ page, api }) => {
    const ca = await api.post('/cas', { commonName: uid('off-ca'), keyType: 'RSA', keySize: 2048, validityYears: 1, type: 'root' })
    const before = await api.get(service.config)
    try {
      await api.patch(service.config, { enabled: false, [service.key]: ca[service.by] })
      await page.goto(service.page)
      const field = page.locator(service.field)
      await expect(field).toHaveValue(String(ca[service.by]))
      await field.selectOption('')
      await page.getByRole('button', { name: 'Save', exact: true }).click()
      await expect.poll(async () => (await api.get(service.config))[service.key] || null).toBeNull()
      await expect(field).toBeDisabled()
      await api.del(`/cas/${ca.id}`)
    } finally {
      await api.patch(service.config, { enabled: before.enabled })
      if ((await api.call('GET', `/cas/${ca.id}`, undefined, false)).status === 200) {
        await api.patch(service.config, { [service.key]: null })
        await api.del(`/cas/${ca.id}`)
      }
    }
  })
}
