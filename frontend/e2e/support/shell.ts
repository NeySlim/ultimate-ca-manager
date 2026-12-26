import type { Locator, Page } from '@playwright/test'

/** The side menu's entry of a page, by its module id. */
export const entry = (page: Page, id: string) => page.locator(`#side-menu a[data-module="${id}"]`)

/** An option of the detail panel, chosen in its menu, whatever the language. */
export async function panelOption(dock: Locator, action: 'dock-keep' | 'dock-side' | 'dock-collapse' | 'dock-detach') {
  await dock.locator('[data-action="dock-menu"]').click()
  await dock.locator(`#dock-menu [data-action="${action}"]`).click()
}
