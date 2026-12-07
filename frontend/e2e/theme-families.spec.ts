import { test, expect } from './support/fixtures'
import { usePalette } from './support/themes'

// #485: the instance's default theme reaches the sign-in page; Verre turns opaque on request; Encre's titles are serif.
// The instance theme is answered by the route itself here: the instance's own setting stays untouched for the
// tests running beside this one.

test('the sign-in page opens in the instance theme, and the next visit paints it from the first frame', async ({ browser }) => {
  const context = await browser.newContext({ ignoreHTTPSErrors: true, locale: 'en-US' })
  const page = await context.newPage()
  await page.route('**/api/v2/instance-theme', (route) => route.fulfill({ json: { success: true, data: { theme_family: 'sunset', theme_mode: 'light' } } }))
  await page.goto('/login')
  const html = page.locator('html')
  await expect(html).toHaveAttribute('data-theme', 'sunset')
  await expect(html).toHaveAttribute('data-mode', 'light')
  await expect(page.locator('#theme-menu [data-theme-family="instance"]')).toHaveAttribute('aria-checked', 'true')
  // kept in the browser: the next page starts in it before the server answers
  await page.unroute('**/api/v2/instance-theme')
  await page.route('**/api/v2/instance-theme', () => { /* never answered */ })
  await page.goto('/login')
  await expect(html).toHaveAttribute('data-theme', 'sunset')
  await context.close()
})

test('an own choice on the sign-in page wins over the instance theme', async ({ browser }) => {
  const context = await browser.newContext({ ignoreHTTPSErrors: true, locale: 'en-US' })
  const page = await context.newPage()
  await page.route('**/api/v2/instance-theme', (route) => route.fulfill({ json: { success: true, data: { theme_family: 'phosphore', theme_mode: 'dark' } } }))
  await page.goto('/login')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'phosphore')
  await page.locator('#theme-button').click()
  await page.locator('#theme-menu [data-theme-family="metal"]').click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'metal')
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'metal')
  await context.close()
})

test('Verre turns opaque, nothing blurred, when the system asks for less transparency', async ({ page, api }) => {
  void api
  await usePalette(page, 'verre', 'dark')
  await page.goto('/certificates')
  const table = page.locator('main .table-container').first()
  await expect(table).toBeVisible()
  const read = () => page.evaluate(() => {
    const surface = document.querySelector('main .table-container') as HTMLElement
    const bar = document.querySelector('.atl .masthead') as HTMLElement
    return {
      surface: getComputedStyle(surface).backgroundColor,
      bar: getComputedStyle(bar).backgroundColor,
      barBlur: getComputedStyle(bar).backdropFilter,
      ground: getComputedStyle(document.body, '::before').display,
    }
  })
  const glass = await read()
  expect(glass.surface).toMatch(/\/ 0\.\d+\)$/)
  expect(glass.barBlur).toMatch(/^blur\(/)
  expect(glass.ground).toBe('block')
  const cdp = await page.context().newCDPSession(page)
  await cdp.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-transparency', value: 'reduce' }] })
  await expect.poll(read).toMatchObject({ barBlur: 'none', ground: 'none' })
  const opaque = await read()
  expect(opaque.surface).not.toMatch(/\/ 0\.\d+\)$/)
  expect(opaque.bar).not.toMatch(/\/ 0\.\d+\)$/)
})

test('Encre sets its titles in IBM Plex Serif, served by the instance', async ({ page, api }) => {
  void api
  await usePalette(page, 'encre', 'light')
  const served = page.waitForResponse((r) => /\/fonts\/IBMPlexSerif-SemiBold\.woff2$/.test(r.url()))
  await page.goto('/certificates')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  expect((await served).status()).toBe(200)
  const title = await page.getByRole('heading', { level: 1 }).evaluate(async (h1) => {
    await document.fonts.ready
    return { family: getComputedStyle(h1).fontFamily, loaded: document.fonts.check(`600 30px "IBM Plex Serif"`) }
  })
  expect(title.family).toMatch(/^"IBM Plex Serif"/)
  expect(title.loaded).toBe(true)
})
