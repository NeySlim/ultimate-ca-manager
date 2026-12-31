import type { Page } from '@playwright/test'
import { test, expect, uid, createCA, createUser, issueCert } from './support/fixtures'

// On a phone a row of actions goes to the next line when its labels are long, in every language of the interface.

const LANGUAGES = ['en', 'fr', 'es', 'de', 'it', 'pt', 'ru', 'uk', 'ja', 'zh']

/** The buttons of `rows` drawn past the content edge of `box`, each with how far. */
const past = (page: Page, rows: string, box: string) => page.evaluate(([row, holder]) => [...document.querySelectorAll(row)].flatMap((el) => {
  const outer = el.closest(holder)!
  const right = outer.getBoundingClientRect().left + outer.clientLeft + outer.clientWidth - parseFloat(getComputedStyle(outer).paddingRight)
  return [...el.querySelectorAll('button')].map((b) => [b.textContent || b.getAttribute('aria-label'), Math.round(b.getBoundingClientRect().right - right)] as const)
    .filter(([, over]) => over > 0).map(([label, over]) => `${label}: ${over}px`)
}), [rows, box])

test('the deployment of a certificate and the card of a target keep their buttons in the window', async ({ api, signIn }) => {
  test.setTimeout(120_000)
  const ca = await createCA(api)
  const cert = await issueCert(api, ca.id)
  const target = await api.post('/deploy/targets', { name: uid('row'), kind: 'ssh', host: 'web.example.com', username: 'deploy', port: 22 })
  const binding = await api.post('/deploy/bindings', { target_id: target.id, certificate_id: cert.id, cert_path: '/etc/ssl/site.pem' })
  // A session of its own: so many pages opened would outdate the token `api` cleans up with
  const user = await createUser(api, 'admin')
  const { page } = await signIn(user.username, user.password)
  await page.setViewportSize({ width: 390, height: 844 })
  try {
    const found: Record<string, string[]> = {}
    for (const language of LANGUAGES) {
      await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, language)
      await page.goto(`/certificates?item=${cert.id}`)
      const attach = page.locator('[data-action="attach-target"]')
      await expect(attach).toBeAttached()
      await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
      if (!(await attach.isVisible())) await page.locator('.advanced:has([data-action="attach-target"]) button').first().click()
      await expect(attach).toBeVisible()
      const sheet = await past(page, '.inspector .rl-action', '.detail-panel')
      await page.goto('/deployment')
      await expect(page.locator('.mobile-record', { hasText: target.name }).locator('.object-actions')).toBeVisible()
      const card = await past(page, '.mobile-record .object-actions', '.mobile-record')
      if (sheet.length + card.length) found[language] = [...sheet, ...card]
    }
    expect(found).toEqual({})
  } finally {
    await api.del(`/deploy/bindings/${binding.id}`)
    await api.del(`/deploy/targets/${target.id}`)
  }
})

test('the tree of the authorities keeps its buttons in a window of 320 px', async ({ api, signIn }) => {
  test.setTimeout(90_000)
  // The button folds a CA that has one under it: without such a CA there is none
  const root = await createCA(api)
  await createCA(api, { parentCAId: root.id })
  const user = await createUser(api, 'admin')
  const { page } = await signIn(user.username, user.password)
  await page.setViewportSize({ width: 320, height: 700 })
  const found: Record<string, string[]> = {}
  for (const language of LANGUAGES) {
    await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, language)
    await page.goto('/cas')
    await expect(page.locator('.ca-tree-panel .panel-heading .actions button').first()).toBeVisible()
    await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
    const over = await past(page, '.ca-tree-panel .panel-heading .actions', '.panel-heading')
    if (over.length) found[language] = over
  }
  expect(found).toEqual({})
})
