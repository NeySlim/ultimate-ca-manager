import { test, expect, createCA, issueCert, uid, type Api } from './support/fixtures'
import { readFileSync } from 'node:fs'
import { MODULES, REDIRECTS, menuOf } from '../src/navigation/registry.js'
import { entry } from './support/shell'

const en = JSON.parse(readFileSync(new URL('../src/i18n/locales/en.json', import.meta.url), 'utf8'))
const translate = (key: string) => key.split('.').reduce((o: any, k) => o?.[k], en) as string | undefined

// Every route the registry declares, detail routes with an object the test creates
type Route = { module: string; path: string }
const ROUTES: Route[] = MODULES.flatMap(m => [m.path, ...m.paths].map(path => ({ module: m.id, path })))

const DETAIL: Record<string, (api: Api) => Promise<{ id: number; name: string }>> = {
  '/certificates/:id': async api => {
    const cert = await issueCert(api, (await createCA(api)).id)
    return { id: cert.id, name: cert.common_name }
  },
  '/cas/:id': async api => {
    const ca = await createCA(api)
    return { id: ca.id, name: ca.common_name }
  },
  '/truststore/:id': async api => {
    const cert = await issueCert(api, (await createCA(api)).id)
    const name = uid('trusted')
    const entry = await api.post('/truststore', { name, certificate_pem: cert.pem, purpose: 'custom' })
    return { id: entry.id, name }
  },
}

test('the routes of the registry are all covered here', () => {
  const params = ROUTES.filter(r => r.path.includes(':')).map(r => r.path)
  expect(params.sort()).toEqual(Object.keys(DETAIL).sort())
})

for (const route of ROUTES) {
  test(`route ${route.path} (${route.module}) opens without error`, async ({ page, api, consoleErrors }) => {
    let path = route.path
    let detail: { id: number; name: string } | undefined
    if (path.includes(':')) {
      detail = await DETAIL[path](api)
      path = path.replace(/:[^/]+/, String(detail.id))
    }
    await page.goto(path)

    const heading = page.getByRole('heading', { level: 1 })
    await expect(heading).toBeVisible()
    // An emptied or missing translation shows as nothing or as its key
    await expect(heading).toHaveText(/\S/)
    await expect(heading).not.toHaveText(/^[a-z]+(\.[a-zA-Z0-9_]+)+$/)
    // The admin is never sent away from a route of the registry; a detail route
    // opens its object in the dock its zone draws, under the module's list
    const landing = detail ? route.path.replace(/\/:[^/]+$/, '') : path
    await expect(page).toHaveURL(url => url.pathname === landing || url.pathname === path)
    if (detail && route.path.startsWith('/cas/')) {
      // An authority opens in the Authorities page, in the panel beside its hierarchy
      await expect(page).toHaveURL(new RegExp(`[?&]authority=${detail.id}`))
      await expect(page.getByRole('complementary', { name: detail.name })).toBeVisible()
    } else if (detail) {
      // The zone's dock heads its body with the object; the shell has no dock of its own
      await expect(page.locator('#inspector').getByRole('heading', { name: detail.name })).toBeVisible()
      await expect(page.locator('#inspector')).toHaveCount(1)
      await expect(page.locator('[data-testid="inspector-dock"]')).toHaveCount(0)
    }
    await expect(page.getByRole('heading', { name: 'Something went wrong' })).toHaveCount(0)
    await page.waitForLoadState('networkidle')
    expect(consoleErrors).toEqual([])
  })
}

for (const redirect of REDIRECTS) {
  test(`legacy URL ${redirect.from} lands on ${redirect.to}`, async ({ page, api }) => {
    await page.goto(redirect.from)
    const [pathname, search] = redirect.to.split('?')
    await expect(page).toHaveURL(url => url.pathname === pathname && url.search === (search ? `?${search}` : ''))
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  })
}

test('the side menu offers every page of the plan, under its translated label, each a link to it', async ({ page, api: _api }) => {
  await page.goto('/')
  const all = { isAdmin: () => true, hasPermission: () => true, canAny: () => true }
  const { top, groups } = menuOf(all)
  const entries = [...top, ...groups.flatMap((g) => g.entries)]
  expect(entries.length).toBeGreaterThan(20)
  await expect(entry(page, 'settings')).toBeVisible()
  await expect(page.locator('#side-menu a[data-module]')).toHaveCount(entries.length)
  for (const e of entries) {
    const label = translate(e.labelKey)
    expect(label, `${e.labelKey} has an English text`).toBeTruthy()
    await expect(entry(page, e.id).locator('.side-label')).toHaveText(label!)
    await expect(entry(page, e.id)).toHaveAttribute('href', e.path)
  }
  for (const g of groups) {
    const title = translate(g.labelKey)
    expect(title, `${g.labelKey} has an English text`).toBeTruthy()
    // A title that would repeat its single entry is not drawn
    const alone = g.entries.length === 1 && translate(g.entries[0].labelKey) === title
    await expect(page.locator(`#side-menu [data-group="${g.id}"] .side-title`)).toHaveText(alone ? [] : [title!])
  }
  // A tab of another page (the system logs, in Activity) has no entry of its own
  const tabs = MODULES.filter((m) => m.tabOf)
  expect(tabs.length).toBeGreaterThan(0)
  for (const m of tabs) await expect(entry(page, m.id)).toHaveCount(0)
  // A page opens from the menu
  await entry(page, 'templates').click()
  await expect(page).toHaveURL(/\/templates$/)
  await expect(page.getByRole('heading', { level: 1, name: translate('common.templates') })).toBeVisible()
})
