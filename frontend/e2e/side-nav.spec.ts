import type { Page } from '@playwright/test'
import { test, expect, open, createCA, issueCert, createUser } from './support/fixtures'
import { entry, panelOption } from './support/shell'

// The side menu, the bar, the tabs of a page and the detail panel, in the browser
const EPS = 1
type Box = { x: number; y: number; width: number; height: number }
const box = async (locator): Promise<Box> => {
  await expect(locator).toBeVisible()
  return (await locator.boundingBox()) as Box
}
const speak = (page: Page, lang: string) => page.addInitScript((l) => { try { localStorage.setItem('i18nextLng', l) } catch { /* noop */ } }, lang)
const ids = (page: Page) => page.locator('#side-menu a[data-module]').evaluateAll((els) => els.map((el) => el.getAttribute('data-module')))
const tabs = (page: Page) => page.locator('.page-tabs a')

const ALL = ['dashboard', 'approvals', 'certificates', 'cas', 'csrs', 'templates', 'truststore', 'crl-ocsp', 'discovery', 'acme', 'acme-client', 'scep', 'est', 'windows', 'deployment', 'tsa', 'code-signing',
  'ssh-cas', 'policies', 'reports', 'audit', 'users', 'hsm', 'operations', 'settings', 'tools']
const ADMIN_ONLY = ['windows', 'deployment', 'users', 'operations', 'settings']

test.describe('what each role is offered', () => {
  test('an administrator has every entry, each leading to its page, the current one marked', async ({ page, api: _api }) => {
    await open(page, '/')
    await expect(entry(page, 'settings')).toBeVisible()
    expect(await ids(page)).toEqual(ALL)
    for (const id of ['cas', 'ssh-cas', 'audit', 'tools']) {
      await entry(page, id).click()
      await expect(entry(page, id)).toHaveAttribute('aria-current', 'page')
      await expect(page.locator('#side-menu [aria-current]')).toHaveCount(1)
      await expect(page.locator('h1#main-title')).toBeVisible()
    }
  })

  for (const role of ['operator', 'viewer'] as const) {
    test(`the entries of ${role} all open, and none an administrator keeps is there`, async ({ api, signIn }) => {
      const user = await createUser(api, role)
      const { page } = await signIn(user.username, user.password)
      await open(page, '/')
      await expect(entry(page, 'policies').or(entry(page, 'templates')).first()).toBeVisible()
      const shown = await ids(page)
      for (const id of ADMIN_ONLY) expect(shown).not.toContain(id)
      expect(shown).toEqual(ALL.filter((id) => shown.includes(id)))
      for (const id of shown as string[]) {
        const href = await entry(page, id).getAttribute('href')
        await entry(page, id).click()
        await expect(page).toHaveURL((url) => url.pathname === href)
        await expect(page.locator('h1#main-title')).toBeVisible()
        // A page refused keeps its address and its title
        await expect(page.getByTestId('forbidden-page'), id).toHaveCount(0)
      }
      await open(page, '/users')
      await expect(page.getByTestId('forbidden-page')).toBeVisible()
    })
  }

  test('the count of the approvals is what the account may decide, and falls when it is decided elsewhere', async ({ api, signIn }) => {
    const ca = await createCA(api)
    const policy = await api.post('/policies', { name: `Two eyes ${ca.id}`, ca_id: ca.id, requires_approval: true, min_approvers: 1, operations: ['issuance'] })
    try {
      const author = await createUser(api, 'operator')
      const { page, api: own } = await signIn(author.username, author.password)
      await issueCert(own, ca.id).catch(() => null)
      await open(page, '/')
      // Its own request is not one it may decide
      const mine = async () => Number((await own.get('/approvals/stats')).decidable)
      const admin = async () => Number((await api.get('/approvals/stats')).decidable)
      expect(await admin()).toBeGreaterThan(await mine())
      const other = await createUser(api, 'operator')
      const peer = await signIn(other.username, other.password)
      await open(peer.page, '/')
      await expect(entry(peer.page, 'approvals').locator('.side-count')).toHaveText(/^\d+\+?$/)
      const before = Number(await entry(peer.page, 'approvals').locator('.side-count').innerText())
      // Looking at it changes nothing
      await entry(peer.page, 'approvals').click()
      await expect(entry(peer.page, 'approvals')).toHaveAttribute('aria-current', 'page')
      await expect(entry(peer.page, 'approvals').locator('.side-count')).toHaveText(String(before))
      const waiting = await api.get('/approvals?status=pending')
      const mineToo = waiting.find((r: { policy_id?: number }) => r.policy_id === policy.id)!
      await api.post(`/approvals/${mineToo.id}/reject`, { comment: 'no' })
      await peer.page.evaluate(() => window.dispatchEvent(new Event('ucm:data-changed')))
      // Read in one step: the badge goes away at zero
      await expect.poll(async () => Number((await entry(peer.page, 'approvals').locator('.side-count').allInnerTexts())[0] ?? 0)).toBeLessThan(before)
    } finally {
      await api.del(`/policies/${policy.id}`).catch(() => {})
    }
  })
})

test.describe('its place at each width', () => {
  for (const [width, height, form] of [[1920, 1080, 'whole'], [1440, 900, 'whole'], [1280, 800, 'whole'], [1024, 768, 'rail'], [820, 900, 'rail']] as const) {
    test(`at ${width}px it is ${form}, beside the bar and the page, the document unscrolled`, async ({ page, api: _api }) => {
      await page.setViewportSize({ width, height })
      await open(page, '/certificates')
      const menu = await box(page.locator('#side-menu'))
      const bar = await box(page.locator('.masthead'))
      expect(menu.x).toBe(0)
      expect(Math.abs(menu.height - height)).toBeLessThanOrEqual(EPS)
      expect(menu.width).toBe(form === 'whole' ? 220 : 56)
      expect(Math.abs(bar.x - menu.width)).toBeLessThanOrEqual(EPS)
      expect(Math.abs(bar.x + bar.width - width)).toBeLessThanOrEqual(EPS)
      expect((await box(page.locator('h1#main-title'))).y).toBeGreaterThan(bar.y + bar.height)
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
      // What the bar keeps, all inside it
      for (const sel of ['#shell-search', '#notif-button', '.help-button', '#user-button']) {
        const b = await box(page.locator(sel))
        expect(b.x + b.width, sel).toBeLessThanOrEqual(width)
      }
      await expect(page.locator('footer.statusbar, #modules-button, select.mobile-nav, #language-button, #theme-button')).toHaveCount(0)
    })
  }

  for (const lang of ['en', 'fr', 'de']) {
    test(`at 1440 x 900 every entry is in view without a scroll, in ${lang}`, async ({ page, api: _api }) => {
      await speak(page, lang)
      await page.setViewportSize({ width: 1440, height: 900 })
      await open(page, '/')
      await expect(entry(page, 'settings')).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      expect(await ids(page)).toEqual(ALL)
      expect(await page.locator('.side-scroll').evaluate((el) => el.scrollHeight - el.clientHeight)).toBeLessThanOrEqual(0)
      await expect(page.locator('.side-scroll')).toHaveAttribute('data-more', '')
      const foot = await box(page.locator('.side-foot'))
      expect((await box(entry(page, 'tools'))).y + (await box(entry(page, 'tools'))).height).toBeLessThanOrEqual(foot.y)
      for (const id of ALL) expect((await box(entry(page, id))).height, id).toBeGreaterThanOrEqual(24)
    })
  }

  test('at 1366 x 768 the entries fade towards those out of view, the current one clear of the fade', async ({ page, api: _api }) => {
    await page.setViewportSize({ width: 1366, height: 768 })
    await open(page, '/')
    const list = page.locator('.side-scroll')
    await expect(list).toHaveAttribute('data-more', 'down')
    expect(await list.evaluate((el) => getComputedStyle(el).maskImage)).toContain('linear-gradient')
    for (const id of ['operations', 'hsm', 'tools']) {
      await open(page, (await entry(page, id).getAttribute('href'))!)
      await expect(entry(page, id)).toHaveAttribute('aria-current', 'page')
      await expect(list).toHaveAttribute('data-more', /up/)
      const [area, lit] = [await box(list), await box(entry(page, id))]
      const more = await list.getAttribute('data-more')
      expect(lit.y, id).toBeGreaterThanOrEqual(area.y + 36 - EPS)
      expect(lit.y + lit.height, id).toBeLessThanOrEqual(area.y + area.height - (more!.includes('down') ? 36 : 0) + EPS)
    }
  })

  test('a low window scrolls the entries, the foot and the current one in view', async ({ page, api: _api }) => {
    await page.setViewportSize({ width: 1440, height: 520 })
    await open(page, '/settings')
    await expect(entry(page, 'settings')).toBeInViewport()
    await expect(page.locator('.side-service')).toBeInViewport()
    expect(await page.locator('.side-scroll').evaluate((el) => el.scrollHeight > el.clientHeight && el.scrollWidth <= el.clientWidth)).toBe(true)
  })

  test('folded, it names its icons on hover and on focus, and the account finds it folded', async ({ api, signIn }) => {
    const user = await createUser(api, 'operator')
    const { page, api: own } = await signIn(user.username, user.password)
    await open(page, '/certificates')
    await page.getByRole('button', { name: 'Collapse the menu' }).click()
    expect((await box(page.locator('#side-menu'))).width).toBe(56)
    await expect(page.locator('#side-toggle')).toHaveAttribute('aria-expanded', 'false')
    await entry(page, 'cas').hover()
    await expect(page.locator('.side-tip')).toHaveText('Authorities')
    await entry(page, 'templates').focus()
    await expect(page.locator('.side-tip')).toHaveText('Templates')
    await page.keyboard.press('Escape')
    await expect(page.locator('.side-tip')).toHaveCount(0)
    await expect.poll(async () => (await own.get('/account/preferences'))?.sidebar_collapsed).toBe(true)
    const elsewhere = await signIn(user.username, user.password)
    await open(elsewhere.page, '/')
    await expect(elsewhere.page.locator('#side-menu')).toHaveClass(/rail/)
  })

  for (const lang of ['de', 'ru']) {
    test(`no name is cut in ${lang}, in the menu nor in the tabs`, async ({ page, api: _api }) => {
      await speak(page, lang)
      await page.setViewportSize({ width: 1280, height: 900 })
      for (const path of ['/users', '/ssh/cas', '/audit', '/certificates']) {
        await page.goto(path)
        await expect(page.locator('html')).toHaveAttribute('lang', lang)
        await expect(tabs(page).first()).toBeVisible()
        await page.evaluate(() => document.fonts.ready)
        expect(await page.evaluate(() => [...document.querySelectorAll('.side-label, .side-title, .page-tabs a, #shell-search')]
          .filter((el) => el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).display !== 'inline').map((el) => el.textContent)), path).toEqual([])
        const row = await box(page.locator('.page-tabs'))
        for (const b of await tabs(page).all()) expect((await box(b)).x + (await box(b)).width).toBeLessThanOrEqual(row.x + row.width + EPS)
      }
    })
  }
})

test.describe('the drawer', () => {
  for (const [width, height, opener] of [[390, 844, '#menu-button'], [1024, 768, '#side-toggle']] as const) {
    test(`at ${width}px the button opens the whole menu over the page, the focus held and given back`, async ({ page, api: _api }) => {
      await page.setViewportSize({ width, height })
      await open(page, '/certificates')
      await page.locator(opener).click()
      const drawer = page.getByTestId('menu-drawer')
      await expect(drawer).toBeVisible()
      const names = drawer.locator('a[data-module]')
      await expect(names).toHaveCount(ALL.length)
      for (let i = 0; i < 40; i++) {
        await page.keyboard.press('Tab')
        // The browser's own bar may take a turn: never an element of the page under it
        expect(await page.evaluate(() => document.activeElement === document.body || !!document.activeElement?.closest('dialog'))).toBe(true)
      }
      await page.keyboard.press('Escape')
      await expect(drawer).toHaveCount(0)
      await expect(page.locator(opener)).toBeFocused()
      // A page chosen closes it; so does a press beside it
      await page.locator(opener).click()
      await drawer.locator('a[data-module="cas"]').click()
      await expect(drawer).toHaveCount(0)
      await expect(page).toHaveURL(/\/cas$/)
      await page.locator(opener).click()
      await page.mouse.click(width - 10, height / 2)
      await expect(drawer).toHaveCount(0)
    })
  }

  test('on a phone its entries are 40 px targets and nothing runs out of the window', async ({ page, api: _api }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await open(page, '/')
    await expect(page.locator('#side-menu')).toHaveCount(0)
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
    await page.locator('#menu-button').click()
    for (const b of await page.getByTestId('menu-drawer').locator('a[data-module]').all()) expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(40)
  })
})

test('the tabs of a page are its sisters, one component for all, each kept by Back', async ({ page, api: _api }) => {
  const rows: [string, string[]][] = [
    ['/certificates', ['Certificates', 'User Certificates']],
    ['/approvals', ['Approvals', 'Key Recovery']],
    ['/ssh/cas', ['Authorities', 'Certificates', 'Hosts']],
    ['/audit', ['Audit', 'System logs']],
    ['/users', ['Users', 'Groups', 'Roles']],
  ]
  for (const [path, names] of rows) {
    await open(page, path)
    await expect(tabs(page)).toHaveCount(names.length)
    expect((await tabs(page).allInnerTexts()).map((s) => s.toLowerCase())).toEqual(names.map((s) => s.toLowerCase()))
    await expect(tabs(page).first()).toHaveAttribute('aria-current', 'page')
    await expect(page.locator('.page-tabs [aria-current]')).toHaveCount(1)
  }
  await tabs(page).nth(1).click()
  await expect(page).toHaveURL(/\/users\?tab=groups$/)
  await expect(page.locator('h1#main-title')).toHaveText('Groups')
  await expect(tabs(page).nth(1)).toHaveAttribute('aria-current', 'page')
  // The entry stays lit: the page is one of its tabs
  await expect(entry(page, 'users')).toHaveAttribute('aria-current', /page|true/)
  await page.goBack()
  await expect(page).toHaveURL(/\/users$/)
  await expect(tabs(page).first()).toHaveAttribute('aria-current', 'page')
})

test.describe('the detail panel', () => {
  // Three certificates of their own CA name, listed alone by the search
  async function three(page: Page, api) {
    const ca = await createCA(api)
    const stem = `panel-${ca.id}`
    const certs = []
    for (const n of ['a', 'b', 'c']) certs.push(await issueCert(api, ca.id, { cn: `${stem}-${n}.example.com` }))
    await page.goto(`/certificates?q=${stem}`)
    const row = (i: number) => page.getByRole('main').getByRole('button', { name: certs[i].common_name, exact: true })
    for (const i of [0, 1, 2]) await expect(row(i)).toBeVisible()
    return { certs, row }
  }
  const dock = (page: Page) => page.locator('#inspector')
  const heading = (page: Page, name: string) => expect(dock(page).getByRole('heading', { name, exact: true })).toBeVisible()

  for (const width of [1920, 1440, 1280]) {
    test(`at ${width}px it stands beside the list, which keeps its decisive columns`, async ({ api, signIn }) => {
      const user = await createUser(api, 'admin')
      const { page } = await signIn(user.username, user.password)
      await page.setViewportSize({ width, height: 900 })
      const { certs, row } = await three(page, api)
      await row(0).click()
      await heading(page, certs[0].common_name)
      await expect(page.locator('.atl #app')).toHaveClass(/dock-right/)
      const list = await box(page.getByRole('main').locator('.table-container'))
      const d = await box(dock(page))
      expect(list.width).toBeGreaterThanOrEqual(560 - EPS)
      expect(d.x).toBeGreaterThanOrEqual(list.x + list.width)
      // Name, state and expiry in view, no scroll sideways
      expect(await page.locator('.atl .page-content .table-scroll').evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
      const heads = (await page.locator('.atl thead th:visible').allInnerTexts()).join('|').toLowerCase()
      for (const name of ['name', 'state', 'expir']) expect(heads).toContain(name)
    })
  }

  test('another row takes its place, no strip of tabs, and Back closes it with the search kept', async ({ api, signIn }) => {
    const user = await createUser(api, 'admin')
    const { page } = await signIn(user.username, user.password)
    const { certs, row } = await three(page, api)
    const list = page.url()
    await row(0).click()
    await heading(page, certs[0].common_name)
    await row(1).click()
    await heading(page, certs[1].common_name)
    await expect(dock(page).locator('.open-tab')).toHaveCount(0)
    await expect(page).toHaveURL(new RegExp(`item=${certs[1].id}(?!.*open=)`))
    await page.goBack()
    await expect(dock(page)).toHaveCount(0)
    expect(page.url()).toBe(list)
    // Escape gives the focus back to the row
    await row(2).focus()
    await page.keyboard.press('Enter')
    await heading(page, certs[2].common_name)
    await page.keyboard.press('Escape')
    await expect(dock(page)).toHaveCount(0)
    await expect(row(2)).toBeFocused()
  })

  test('a certificate kept open stands as a tab beside the next, and a reload finds both', async ({ api, signIn }) => {
    const user = await createUser(api, 'admin')
    const { page } = await signIn(user.username, user.password)
    const { certs, row } = await three(page, api)
    await row(0).click()
    await heading(page, certs[0].common_name)
    await panelOption(dock(page), 'dock-keep')
    await row(1).click()
    await heading(page, certs[1].common_name)
    await expect(dock(page).locator('.open-tab')).toHaveCount(2)
    // Not kept, the second gives way to the third; the first stays
    await row(2).click()
    await heading(page, certs[2].common_name)
    await expect(dock(page).locator('.open-tab')).toHaveCount(2)
    await page.reload()
    await heading(page, certs[2].common_name)
    await expect(dock(page).locator('.open-tab')).toHaveCount(2)
  })

  test('its width is the account\'s, and enlarged it covers the page until reduced', async ({ api, signIn }) => {
    const user = await createUser(api, 'admin')
    const { page, api: own } = await signIn(user.username, user.password)
    const { row } = await three(page, api)
    await row(0).click()
    await page.locator('#dock-resize').focus()
    await page.keyboard.press('ArrowLeft')
    await expect.poll(async () => (await own.get('/account/preferences'))?.inspector?.width).toBe(480)
    expect(Math.abs((await box(dock(page))).width - 480)).toBeLessThanOrEqual(EPS)
    await dock(page).getByRole('button', { name: 'Enlarge the panel' }).click()
    await expect(page.locator('.atl #app')).toHaveClass(/dock-cover/)
    const main = await box(page.locator('.shell-main'))
    expect((await box(dock(page))).width).toBeGreaterThan(main.width - 60)
    // The menu and the bar stay in reach
    await expect(entry(page, 'cas')).toBeInViewport()
    await dock(page).locator('[data-action="dock-size"]').click()
    expect(Math.abs((await box(dock(page))).width - 480)).toBeLessThanOrEqual(EPS)
  })

  test('at 1024px it covers the list, and closing gives it back with the focus on its row', async ({ api, signIn }) => {
    const user = await createUser(api, 'admin')
    const { page } = await signIn(user.username, user.password)
    await page.setViewportSize({ width: 1024, height: 768 })
    // With the menu folded the stage has 920 px: under the two together
    const { certs, row } = await three(page, api)
    await row(0).click()
    await heading(page, certs[0].common_name)
    await expect(page.locator('.atl #app')).toHaveClass(/dock-cover/)
    await expect(page.locator('.atl .page-content')).toHaveAttribute('inert')
    await dock(page).getByRole('button', { name: 'Close the panel' }).click()
    await expect(row(0)).toBeFocused()
  })

  test('on a phone it is the whole screen', async ({ api, signIn }) => {
    const user = await createUser(api, 'admin')
    const { page } = await signIn(user.username, user.password)
    await page.setViewportSize({ width: 390, height: 844 })
    const { certs, row } = await three(page, api)
    await row(0).click()
    await heading(page, certs[0].common_name)
    expect(await box(dock(page))).toMatchObject({ x: 0, y: 0, width: 390, height: 844 })
    // The name is whole
    expect(await dock(page).getByRole('heading', { name: certs[0].common_name }).evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  })

  test('put under the list by the account, it stays there', async ({ api, signIn }) => {
    const user = await createUser(api, 'admin')
    const { page, api: own } = await signIn(user.username, user.password)
    await own.put('/account/preferences', { inspector: { position: 'bottom', height: 278, width: 460 } })
    const { certs, row } = await three(page, api)
    await row(0).click()
    await heading(page, certs[0].common_name)
    await expect(page.locator('.atl #app')).not.toHaveClass(/dock-right|dock-cover/)
    const list = await box(page.getByRole('main').locator('.table-container'))
    expect((await box(dock(page))).y).toBeGreaterThanOrEqual(list.y + list.height - EPS)
  })
})

test.describe('a touch screen of 1280 x 800', () => {
  test.use({ viewport: { width: 1280, height: 800 }, hasTouch: true, isMobile: true })
  test('the menu keeps entries a finger can press, all within reach', async ({ api, signIn }) => {
    // An account of its own: the menu it folds stays folded
    const user = await createUser(api, 'admin')
    const { page } = await signIn(user.username, user.password)
    await open(page, '/')
    const entries = page.locator('#side-menu a[data-module]')
    await expect(entries.first()).toBeVisible()
    const heights = async () => entries.evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().height)))
    expect(Math.min(...await heights())).toBeGreaterThanOrEqual(40)
    await entries.last().scrollIntoViewIfNeeded()
    await expect(entries.last()).toBeInViewport({ ratio: 1 })
    // Folded too
    await page.locator('#side-toggle').tap()
    await expect(page.locator('#side-menu')).toHaveClass(/rail/)
    expect(Math.min(...await heights())).toBeGreaterThanOrEqual(40)
  })
})
