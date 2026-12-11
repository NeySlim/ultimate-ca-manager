import { test, expect, uid } from './support/fixtures'
import { CAN_SEED_ORDERS, seedOrder } from './support/acme-orders'

// #495: the DNS provider of an ACME client order, on the order and for ticked orders together.
// With SHOTS on, the pictures go to stdout (base64) between markers; off in the suite.
const SHOTS = false
const shoot = async (page, name: string) => {
  if (!SHOTS) return
  const png = (await page.screenshot({ scale: 'css' })).toString('base64')
  console.log(`SHOT-BEGIN ${name}\n${png}\nSHOT-END ${name}`)
}

test.skip(!CAN_SEED_ORDERS, 'orders are placed straight in the database of a managed instance (UCM_E2E_DB)')

test('an order moves to another DNS provider, alone and with others, and the result is shown', async ({ page, api }) => {
  const first = await api.post('/dns-providers', { name: uid('dns-a'), provider_type: 'manual', credentials: {} })
  const second = await api.post('/dns-providers', { name: uid('dns-b'), provider_type: 'manual', credentials: {} })
  const domains = [uid('a'), uid('b'), uid('c')].map((s) => `${s}.example.com`)
  const [one, two, three] = domains.map((d) => seedOrder(d, first.id))
  const inFlight = seedOrder(`${uid('p')}.example.com`, first.id, 'pending')

  // On the order: the choice is offered, and the API holds the new provider afterwards
  await page.goto(`/acme?tab=letsencryptorders&order=${one}`)
  const choice = page.getByLabel('Change DNS provider')
  await expect(choice).toBeVisible()
  await choice.scrollIntoViewIfNeeded()
  await shoot(page, 'order-choice')
  await choice.selectOption({ label: second.name })
  await expect.poll(async () => (await api.get(`/acme/client/orders/${one}`)).dns_provider_id).toBe(second.id)

  // An order still in progress offers no choice
  await page.goto(`/acme?tab=letsencryptorders&order=${inFlight}`)
  await expect(page.getByRole('heading', { name: /example\.com/ }).first()).toBeVisible()
  await expect(page.getByLabel('Change DNS provider')).toHaveCount(0)

  // In the list: tick two orders, move them together
  await page.goto('/acme?tab=letsencryptorders')
  await page.locator(`input[data-select="${two}"]`).check()
  await page.locator(`input[data-select="${three}"]`).check()
  await shoot(page, 'list-selection')
  await page.locator('[data-action="bulk-dns-provider"]').click()
  const dialog = page.getByTestId('change-dns-provider')
  await dialog.getByLabel('DNS Provider').selectOption({ label: second.name })
  await shoot(page, 'bulk-dialog')
  // The toast line shows the latest message alone, and another test's live event can replace it at
  // once: every message the line shows from the click on is recorded
  await page.evaluate(() => {
    const shown: string[] = []
    ;(window as any).__toastsShown = shown
    new MutationObserver(() => {
      const line = document.getElementById('toast')
      const text = line?.classList.contains('visible') ? line.textContent?.trim() : ''
      if (text && shown[shown.length - 1] !== text) shown.push(text)
    }).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['class'] })
  })
  await dialog.getByRole('button', { name: 'Change DNS provider' }).click()
  await expect.poll(() => page.evaluate(() => (window as any).__toastsShown as string[]))
    .toContainEqual(expect.stringContaining('Change DNS provider: 2 succeeded'))
  await expect.poll(async () => (await api.get(`/acme/client/orders/${two}`)).dns_provider_id).toBe(second.id)
  await expect.poll(async () => (await api.get(`/acme/client/orders/${three}`)).dns_provider_id).toBe(second.id)
  await shoot(page, 'bulk-result')
})
