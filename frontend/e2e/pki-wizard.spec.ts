import { test, expect, uid } from './support/fixtures'

// The instance is shared between specs: the address is written in an equivalent form (port 80 spelt
// out), so the effective URL other specs build their pointers on never changes, and it is put back
const ADDRESS_SAME = 'http://ucm-e2e.test:80'

test.describe('Set up a PKI', () => {
  let before: string | undefined

  test.beforeEach(async ({ api }) => {
    before = (await api.get('/settings/general'))?.protocol_base_url
  })
  test.afterEach(async ({ api }) => {
    await api.patch('/settings/general', { protocol_base_url: before ?? '' })
  })

  test('sets the address, creates a root and an issuing CA, and shows the pointers its certificate carries', async ({ page, api }) => {
    await page.goto('/cas')
    await page.getByRole('button', { name: 'Set up a PKI' }).click()
    const dialog = page.getByRole('dialog', { name: 'Set up a PKI' })

    // 1. The address, changed in the step itself
    await dialog.getByRole('button', { name: 'Change the address' }).click()
    await dialog.getByLabel('Protocol address (http://)').fill(ADDRESS_SAME)
    // The server stores the address normalized: the request the step sent is what proves the write
    const saved = page.waitForRequest((r) => r.method() === 'PATCH' && r.url().endsWith('/api/v2/settings/general'))
    await dialog.getByRole('button', { name: 'Save the address' }).click()
    expect((await saved).postDataJSON()).toEqual({ protocol_base_url: ADDRESS_SAME })
    await expect(dialog.locator('#pki-wizard-step-title')).toHaveText('Root')

    // 2. A new root (other specs' roots may be listed)
    const rootName = uid('pki-root')
    const create = dialog.getByRole('radio', { name: 'Create a root' })
    if (await create.count()) await create.check()
    await dialog.getByLabel('Common name (CN)').fill(rootName)
    await dialog.getByLabel('Organization (O)').fill('Example')
    await dialog.getByLabel('Country (C)').fill('fr')
    await dialog.getByLabel('Key Algorithm').selectOption('EC-P256')
    await dialog.getByRole('button', { name: 'Create the root CA' }).click()
    await expect(dialog.locator('#pki-wizard-step-title')).toHaveText('Issuing CA', { timeout: 30_000 })

    // 3. The issuing CA under it
    const issuingName = uid('pki-issuing')
    await expect(dialog.getByLabel('Organization (O)')).toHaveValue('Example')
    await dialog.getByLabel('Common name (CN)').fill(issuingName)
    await dialog.getByRole('button', { name: 'Create the issuing CA' }).click()
    await expect(dialog.locator('#pki-wizard-step-title')).toHaveText('Check', { timeout: 30_000 })

    // 4. Read from the certificate the server parsed
    for (const p of ['cdp', 'ocsp', 'aia']) {
      await expect(dialog.getByTestId(`pki-wizard-report-${p}`)).toHaveAttribute('data-state', 'present')
    }
    await expect(dialog.getByTestId('pki-wizard-report-ocsp')).toContainText('http://ucm-e2e.test/ocsp')
    await expect(dialog.getByTestId('pki-wizard-report-aia')).toContainText('http://ucm-e2e.test/ca/')
    await expect(dialog.getByTestId('pki-wizard-report-cdp')).toContainText('http://ucm-e2e.test/cdp/')

    await dialog.getByRole('button', { name: 'Finish' }).click()
    await expect(dialog).toBeHidden()
    await expect(page.getByRole('complementary', { name: issuingName })).toBeVisible()

    const list = await api.get('/cas')
    const cas = (Array.isArray(list) ? list : list.items || list.cas) as any[]
    const root = cas.find((c) => c.common_name === rootName)
    expect(root.ocsp_enabled && root.aia_ca_issuers_enabled && root.cdp_enabled).toBeTruthy()
    expect(root.country).toBe('FR')
    // The issuing CA took the root's organization and country
    const issuing = cas.find((c) => c.common_name === issuingName)
    expect([issuing.parent_id, issuing.organization, issuing.country]).toEqual([root.id, 'Example', 'FR'])
  })

  test.describe('on a phone', () => {
    test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })

    test('keeps the step bar on one line and every URL inside the dialog', async ({ page, api }) => {
      // The hierarchy made through the API: the check step of a reopening shows it
      const root = await api.post('/cas', { type: 'root', commonName: uid('pki-phone-root'), keyAlgo: 'ECDSA', keySize: 'prime256v1', validityYears: 10 })
      await api.patch(`/cas/${root.id}`, { cdp_enabled: true, ocsp_enabled: true, aia_ca_issuers_enabled: true })
      await api.post('/cas', { type: 'intermediate', parentCAId: root.id, commonName: uid('pki-phone-issuing'), keyAlgo: 'ECDSA', keySize: 'prime256v1', validityYears: 5 })
      await page.goto('/cas?action=setup-pki')
      const dialog = page.getByRole('dialog', { name: 'Set up a PKI' })
      await expect(dialog.getByTestId('pki-wizard-forms')).toBeVisible()
      // The messages of the CAs other tests make pass over the foot of the dialog: kept out of the taps
      await page.addStyleTag({ content: '#toast { display: none !important }' })

      const fit = async () => dialog.evaluate((d) => {
        // One line: every step overlaps the first one vertically (a step done is a taller button)
        const steps = [...d.querySelectorAll('ol.steps > li')].map((li) => li.getBoundingClientRect())
        const first = steps[0]
        const box = d.getBoundingClientRect()
        const urls = [...d.querySelectorAll('.wizard-url, pre.code-preview')].map((u) => u.getBoundingClientRect())
        return {
          lines: steps.every((r) => r.top < first.bottom && r.bottom > first.top) ? 1 : 2,
          overflow: d.scrollWidth - d.clientWidth,
          outside: urls.filter((r) => r.left < box.left - 0.5 || r.right > box.right + 0.5 || r.right > innerWidth + 0.5).length,
        }
      })
      expect(await fit()).toEqual({ lines: 1, overflow: 0, outside: 0 })

      await dialog.locator('#pki-wizard-next').click()
      await expect(dialog.locator('#pki-wizard-step-title')).toHaveText('Root')
      // Other specs may have made a newer root meanwhile: this one is chosen by its id
      await dialog.getByLabel('Root', { exact: true }).selectOption(String(root.id))
      expect((await fit()).lines).toBe(1)
      await dialog.locator('#pki-wizard-next').click()
      await expect(dialog.locator('#pki-wizard-step-title')).toHaveText('Issuing CA')
      await dialog.locator('#pki-wizard-next').click()
      await expect(dialog.locator('#pki-wizard-step-title')).toHaveText('Check', { timeout: 30_000 })
      await expect(dialog.getByTestId('pki-wizard-report-ocsp')).toHaveAttribute('data-state', 'present')
      expect(await fit()).toEqual({ lines: 1, overflow: 0, outside: 0 })
    })
  })
})
