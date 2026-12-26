import { test, expect, SETTINGS_SECTIONS, openSection } from './support/fixtures'
import type { Page } from '@playwright/test'

// Settings, one section per screen: the menu that holds them, a setting found by its name and opened in the
// part that folds it, the bar of a change in the page head, and the question before it is left.
const bar = (page: Page) => page.locator('#settings-savebar')
const leave = (page: Page) => page.getByTestId('leave-form')
const inWindow = (page: Page, selector: string) => page.locator(selector).evaluate((el) => {
  const b = el.getBoundingClientRect()
  const at = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2)
  return b.top >= 0 && b.bottom <= window.innerHeight + 1 && !!at && el.contains(at)
})

test('the menu names its four groups in order, no label cut, and opens a section at its address', async ({ page, api: _api }) => {
  await openSection(page, 'general')
  const toc = page.locator('#settings-toc')
  await expect(toc.getByRole('heading')).toHaveCount(4)
  expect(await toc.locator('a[data-jump]').evaluateAll((els) => els.map((a) => (a as HTMLElement).dataset.jump))).toEqual(SETTINGS_SECTIONS)
  const tops = await toc.locator('h2, a[data-jump]').evaluateAll((els) => els.map((e) => e.getBoundingClientRect().top))
  expect([...tops].sort((a, b) => a - b)).toEqual(tops)
  expect(await toc.locator('h2, a[data-jump] span').evaluateAll((els) => els.filter((e) => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).display !== 'inline').length)).toBe(0)
  await toc.locator('a[data-jump="audit"]').click()
  await expect(page).toHaveURL(/\/settings\?tab=audit$/)
  await expect(page.locator('#set-title-audit')).toBeFocused()
  await expect(toc.locator('a[aria-current="true"]')).toHaveAttribute('data-jump', 'audit')
  await page.goBack()
  await expect(page.locator('#set-sec-general')).toBeVisible()
})

test('a setting is found by its name and its folded field opened, focused and in view', async ({ page, api: _api }) => {
  await openSection(page, 'general')
  await page.keyboard.press('Tab')
  const search = page.getByRole('combobox', { name: 'Find a setting' })
  await search.fill('acme public port')
  await expect(page.getByRole('option').first()).toBeVisible()
  await search.press('Enter')
  await expect(page.locator('#set-acme_public_port')).toBeFocused()
  await expect.poll(() => inWindow(page, '#set-acme_public_port')).toBe(true)
  // The same from its address alone
  await page.goto('/settings?tab=security#set-hsts_enabled')
  await expect(page.locator('#set-hsts_enabled')).toBeFocused()
  await expect.poll(() => inWindow(page, '#set-hsts_enabled')).toBe(true)
})

test('the bar of a change stays in view, and leaving the section asks first', async ({ page, api: _api }) => {
  await openSection(page, 'security')
  await expect(bar(page)).toHaveCount(0)
  const field = page.locator('#set-lockout_duration')
  const stored = await field.inputValue()
  const formTop = () => page.locator('#set-sec-security').evaluate((el) => el.getBoundingClientRect().top)
  const before = await formTop()
  await field.fill('19')
  await expect(bar(page)).toContainText('Lockout Duration')
  // On the line of the title: the form under it has not moved
  expect(await formTop()).toBe(before)
  expect(await inWindow(page, '#settings-savebar')).toBe(true)
  await page.locator('#view-scroll').evaluate((el) => { el.scrollTop = el.scrollHeight })
  expect(await inWindow(page, '#settings-savebar')).toBe(true)
  await expect(page.locator('.page-head #settings-savebar')).toBeVisible()
  // Another section, another page, Back: held, the change kept
  await page.locator('#settings-toc a[data-jump="audit"]').click()
  await expect(leave(page)).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(leave(page)).toBeHidden()
  await expect(page).toHaveURL(/tab=security$/)
  await expect(field).toHaveValue('19')
  await page.locator('#side-menu a[data-module="audit"]').click()
  await leave(page).getByRole('button', { name: 'Discard changes' }).click()
  await expect(page).not.toHaveURL(/settings/)
  await page.goBack()
  await expect(field).toHaveValue(stored)
})

for (const [from, to] of [['deploy', '/deployment'], ['autoRenewal', '/deployment?tab=renewal'], ['xcepWstep', '/windows'], ['microsoftCA', '/windows?tab=microsoftCA']]) {
  test(`the old address of ${from} leads to ${to}`, async ({ page, api: _api }) => {
    await page.goto(`/settings?tab=${from}`)
    await expect(page).toHaveURL(new RegExp(`${to.replace('?', '\\?')}$`))
    await expect(page.locator('#main-title')).toHaveText(to.startsWith('/windows') ? 'Windows' : 'Deployment')
  })
}

test('the actions of a row: the usual one named, the others in a menu drawn whole, walked by the keyboard', async ({ page, api }) => {
  const hook = await api.post('/webhooks', { name: `e2e-menu-${Date.now()}`, url: 'https://10.255.1.1/hook', events: ['certificate.issued'], enabled: false })
  try {
    await openSection(page, 'webhooks')
    const row = page.locator('#set-sec-webhooks tr').filter({ hasText: hook.name })
    const more = row.getByRole('button', { name: `Other actions for ${hook.name}` })
    await more.focus()
    await page.keyboard.press('Enter')
    const menu = page.getByRole('menu', { name: `Other actions for ${hook.name}` })
    await expect(menu).toBeVisible()
    const drawn = await menu.evaluate((el) => {
      const b = el.getBoundingClientRect()
      return [[b.left + 2, b.top + 8], [b.right - 3, b.bottom - 8]].every(([x, y]) => el.contains(document.elementFromPoint(x, y))) && b.right <= innerWidth && b.bottom <= innerHeight
    })
    expect(drawn).toBe(true)
    await expect(menu.getByRole('menuitem').first()).toBeFocused()
    await page.keyboard.press('End')
    await expect(menu.getByRole('menuitem', { name: 'Delete' })).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(menu).toBeHidden()
    await expect(more).toBeFocused()
  } finally {
    await api.del(`/webhooks/${hook.id}`)
  }
})

test.describe('at 1024 px', () => {
  test.use({ viewport: { width: 1024, height: 768 } })

  test('the targets keep their actions on the screen, the lesser columns folded; the page has its help', async ({ page, api }) => {
    const target = await api.post('/deploy/targets', { name: `e2e-wide-${Date.now()}`, kind: 'http', url: 'https://load-balancer.example.com/api/certificates', http_method: 'PUT', body_template: '{}' })
    try {
      await page.goto('/deployment')
      const more = page.getByRole('button', { name: `Other actions for ${target.name}` })
      await expect(more).toBeVisible()
      await expect.poll(() => more.evaluate((el) => el.getBoundingClientRect().right <= innerWidth)).toBe(true)
      expect(await page.locator('#deploy-scroll').evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
      for (const [path, title] of [['/deployment', 'Deployment'], ['/windows', 'Windows']]) {
        await page.goto(path)
        await page.locator('.help-button').click()
        await expect(page.locator('dialog[open]')).toContainText(title)
        await page.keyboard.press('Escape')
      }
    } finally {
      await api.del(`/deploy/targets/${target.id}`)
    }
  })
})

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })

  test('the title of the settings keeps its line, and a target is still added from the menu of the head', async ({ page, api }) => {
    await openSection(page, 'general')
    const title = page.locator('#main-title')
    expect((await title.boundingBox())!.height).toBeLessThan(44)
    const target = await api.post('/deploy/targets', { name: `e2e-phone-${Date.now()}`, kind: 'http', url: 'https://load-balancer.example.com/api/certificates', http_method: 'PUT', body_template: '{}' })
    try {
      await page.goto('/deployment')
      expect((await title.boundingBox())!.height).toBeLessThan(44)
      await page.locator('.page-head [data-action="page-more"]').click()
      await page.getByTestId('action-menu').getByRole('menuitem', { name: 'Add target' }).click()
      await expect(page.locator('dialog[open]')).toBeVisible()
    } finally {
      await api.del(`/deploy/targets/${target.id}`)
    }
  })

  test('a section is picked from the select, the page never wider than the screen', async ({ page, api: _api }) => {
    test.setTimeout(90_000)
    await openSection(page, 'general')
    for (const id of SETTINGS_SECTIONS.slice(1)) {
      await page.locator('#settings-jump').selectOption(id)
      await expect(page.locator(`#set-sec-${id}`)).toBeVisible()
      await expect(page.locator('.settings-body .sk-panel')).toHaveCount(0)
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), id).toBeLessThanOrEqual(0)
    }
  })
})
