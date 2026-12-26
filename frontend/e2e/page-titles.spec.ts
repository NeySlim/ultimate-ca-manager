import { test, expect } from './support/fixtures'
import { readFileSync } from 'node:fs'
import { MODULES, menuOf } from '../src/navigation/registry.js'
import { entry } from './support/shell'

const LANGUAGES = ['en', 'de', 'es', 'fr', 'it', 'ja', 'pt', 'ru', 'uk', 'zh']
const wordsOf = (lang: string) => {
  const words = JSON.parse(readFileSync(new URL(`../src/i18n/locales/${lang}.json`, import.meta.url), 'utf8'))
  return (key: string) => key.split('.').reduce((o: any, k) => o?.[k], words) as string
}
const { top, groups } = menuOf({ isAdmin: () => true, hasPermission: () => true, canAny: () => true })
const ENTRIES = [...top, ...groups.flatMap((g: any) => g.entries)]

for (const lang of LANGUAGES) {
  test(`each entry of the menu opens a page that bears its name, in ${lang}`, async ({ page, api: _api }) => {
    test.slow()
    const t = wordsOf(lang)
    await page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lang)
    await page.goto('/account')
    await expect(page.locator('#main-title')).toHaveText(t('common.account'))
    expect(ENTRIES.length).toBeGreaterThan(20)
    const read: Record<string, unknown> = {}
    const named: Record<string, unknown> = {}
    for (const e of ENTRIES) {
      const name = (await entry(page, e.id).locator('.side-label').textContent())!
      expect(name).toBe(t(e.labelKey))
      await entry(page, e.id).click()
      await expect(page).toHaveURL((url) => url.pathname === e.path)
      await expect(entry(page, e.id)).toHaveAttribute('aria-current', 'page')
      const title = page.locator('#main-title')
      await expect(title).toBeVisible()
      // The page just left may still be drawn while the next one loads
      await expect.poll(() => title.textContent(), { timeout: 4000 }).toBe(name).catch(() => {})
      read[e.id] = [await title.textContent(), await page.title()]
      named[e.id] = [name, `${name} · UCM`]
    }
    expect(read).toEqual(named)
  })
}

test('a page behind a tab bears the name of what it shows, in the browser too', async ({ page, api: _api }) => {
  const t = wordsOf('en')
  const tabs = [...MODULES.filter((m: any) => m.tabOf).map((m: any) => [m.path, t(m.labelKey)]), ['/users?tab=groups', t('common.groups')]]
  expect(tabs.length).toBeGreaterThan(5)
  for (const [path, name] of tabs) {
    await page.goto(path)
    await expect(page.locator('#main-title'), path).toHaveText(name)
    await expect(page, path).toHaveTitle(`${name} · UCM`)
  }
})

test('the help of a page and its chapter of the guide go by the name of the page', async ({ page, api: _api }) => {
  test.slow()
  for (const e of ENTRIES) {
    await page.goto(e.path)
    const name = (await page.locator('#main-title').textContent())!
    await page.locator('[data-action="help"]').click()
    const dialog = page.getByTestId('help-dialog')
    await expect(dialog.getByRole('heading', { level: 2, name, exact: true }), e.id).toBeVisible()
    await page.goto((await page.getByTestId('help-open-guide').getAttribute('href'))!)
    await expect(page.getByRole('heading', { level: 1 }), e.id).toHaveText(name)
    await expect(page, e.id).toHaveTitle(new RegExp(`^${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')} · `))
  }
})
