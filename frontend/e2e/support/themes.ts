import { expect, type Page, type Route } from '@playwright/test'

/** Every family in both modes, Atelier dark first: the one the others are measured against. */
export const PALETTES = [['atelier', 'dark'], ['atelier', 'light'], ['aurore', 'dark'], ['aurore', 'light']] as const

/**
 * The palette a page loads in: kept in the browser for the first frame, and given as the account's own theme in
 * the preferences it reads (other tests choose themes for the administrator; the account's choice wins, #485).
 */
export async function usePalette(page: Page, family: string, mode: string) {
  const own = async (route: Route, holder: (body: any) => any) => {
    if (route.request().method() !== 'GET') return route.continue()
    try {
      const response = await route.fetch()
      const body = await response.json()
      const prefs = holder(body)
      if (prefs && typeof prefs === 'object') Object.assign(prefs, { theme_family: family, theme_mode: mode })
      await route.fulfill({ response, json: body })
    } catch {
      // fetch or parse failed: let the request through rather than leave it pending (a closed page throws again)
      await route.continue().catch(() => {})
    }
  }
  await page.route('**/api/v2/account/preferences', (route) => own(route, (body) => body?.data))
  await page.route('**/api/v2/auth/verify', (route) => own(route, (body) => body?.data?.preferences))
  await page.addInitScript(([f, m]) => {
    // format 2: both values are the browser's own choice, whatever the instance's default (#485)
    try { localStorage.setItem('ucm-theme-v', '2'); localStorage.setItem('ucm-theme-family', f); localStorage.setItem('ucm-theme-mode', m) } catch { /* noop */ }
  }, [family, mode])
}

/** Checks the page is drawn in the palette asked for. */
export async function expectPalette(page: Page, family: string, mode: string) {
  await expect(page.locator('html')).toHaveAttribute('data-theme', family)
  await expect(page.locator('html')).toHaveAttribute('data-mode', mode)
}

/** The boxes of every element each selector finds, to half a pixel, the pointer parked on the status bar (no hover). */
export async function boxes(page: Page, selectors: readonly string[]) {
  await page.mouse.move(2, (page.viewportSize()?.height ?? 900) - 2)
  await page.evaluate(() => document.fonts.ready)
  return page.evaluate((sels) => Object.fromEntries(sels.map((s) => [s, [...document.querySelectorAll(s)].map((e) => {
    const r = e.getBoundingClientRect()
    return [r.x, r.y, r.width, r.height].map((v) => Math.round(v * 2) / 2)
  })])), selectors)
}
