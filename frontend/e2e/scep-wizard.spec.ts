import type { Locator } from '@playwright/test'
import { test, expect, createCA, uid, type Api } from './support/fixtures'
import { scepRequest } from './support/pki'

// The SCEP setup on the real server: a device profile made through the assistant, its generated
// challenge read on the screen, then a PKCSReq carrying it that the profile issues without approval

async function issued(api: Api, cn: string) {
  const data = await api.get(`/certificates?search=${encodeURIComponent(cn)}&per_page=100`)
  return ((Array.isArray(data) ? data : data.items || data.certificates) as any[]).filter((c) => c.common_name === cn)
}

async function deviceProfile(page, api: Api) {
  const ca = await createCA(api)
  const name = uid('Routers')
  await page.goto('/scep-config')
  // The head's button (the assistant leads while nothing is set up), in the menu of the actions on a phone
  await expect(page.locator('.page-head .btn:visible, #empty-scep').first()).toBeVisible()
  await expect(page.getByRole('tabpanel').locator('.sk')).toHaveCount(0)
  const menu = page.locator('.page-head [data-action="page-more"]').filter({ visible: true })
  if (await menu.count()) {
    await menu.click()
    await page.locator('[data-testid="action-menu"] [data-action="setup"]').click()
  } else await page.getByRole('button', { name: 'SCEP setup' }).filter({ visible: true }).first().click()
  const dialog = page.getByTestId('scep-wizard')
  await dialog.getByRole('radio', { name: 'Network device or SCEP client' }).check()
  await dialog.getByRole('button', { name: 'Next' }).click()
  await expect(dialog.locator('#scep-wizard-step-title')).toHaveText('Profile')
  await dialog.locator('#scep-wizard-name').fill(name)
  await dialog.locator('#scep-wizard-ca').selectOption(String(ca.id))
  await dialog.getByRole('button', { name: 'Create the profile' }).click()
  await expect(dialog.locator('#scep-wizard-step-title')).toHaveText('Values to report')
  return { ca, dialog }
}

test('device profile through the wizard enrolls with its challenge', async ({ page, api, request }) => {
  const { ca, dialog } = await deviceProfile(page, api)
  const challenge = (await dialog.getByTestId('scep-wizard-challenge-value').textContent())!.trim()
  expect(challenge.length).toBeGreaterThan(20)
  const url = (await dialog.getByTestId('scep-wizard-url-device').textContent())!.trim()
  const path = new URL(url).pathname
  expect(path).toMatch(/^\/scep\/[a-z0-9-]+\/pkiclient\.exe$/)

  const caPem = (await api.bytes('POST', `/cas/${ca.id}/export`, { format: 'pem' })).toString('utf8')
  const cn = `${uid('scep-wizard-device')}.example.com`
  // Without the challenge the profile refuses: the one shown is the one it checks
  const bare = scepRequest(caPem, `nochallenge-${cn}`)
  await request.post(`${path}?operation=PKIOperation`, { headers: { 'Content-Type': 'application/x-pki-message' }, data: bare.message })
  expect(await issued(api, `nochallenge-${cn}`)).toHaveLength(0)

  const { message } = scepRequest(caPem, cn, challenge)
  const r = await request.post(`${path}?operation=PKIOperation`, { headers: { 'Content-Type': 'application/x-pki-message' }, data: message })
  expect(r.status(), await r.text()).toBe(200)
  await expect.poll(async () => (await issued(api, cn)).length).toBe(1)
  const [cert] = await issued(api, cn)
  expect(cert).toMatchObject({ source: 'scep', issuer: `CN=${ca.common_name}` })

  await dialog.getByRole('button', { name: 'Finish' }).click()
  await expect(dialog).toBeHidden()
  await expect(page.locator('#inspector')).toBeVisible()
})

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('the step bar stays on one line and no address nor thumbprint overflows', async ({ page, api }) => {
    const { dialog } = await deviceProfile(page, api)
    const bar = dialog.locator('ol.steps')
    // One line: every step's middle at the same height, give or take a few pixels
    const middles = await bar.locator('li').evaluateAll((items) => items.map((li) => { const r = li.getBoundingClientRect(); return r.top + r.height / 2 }))
    expect(Math.max(...middles) - Math.min(...middles)).toBeLessThan(6)
    const overflowing = async (box: Locator) => box.evaluateAll((nodes) => nodes
      .filter((n) => {
        const r = n.getBoundingClientRect()
        return r.right > window.innerWidth + 1 || n.scrollWidth > n.clientWidth + 1
      }).map((n) => n.textContent))
    // The thumbprints themselves, not their labels, before anything is measured
    await expect(dialog.getByTestId('scep-wizard-facts-device')).toContainText(/[0-9A-F]{2}(?::?[0-9A-F]{2}){19}/i)
    expect(await overflowing(dialog.locator('[data-testid^="scep-wizard-url-"], [data-testid="scep-wizard-challenge-value"]'))).toEqual([])
    expect(await overflowing(dialog.locator('[data-testid="scep-wizard-facts-device"] dd'))).toEqual([])
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  })
})
