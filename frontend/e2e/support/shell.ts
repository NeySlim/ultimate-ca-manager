import type { Locator, Page } from '@playwright/test'

/** The side menu's entry of a page, by its module id. */
export const entry = (page: Page, id: string) => page.locator(`#side-menu a[data-module="${id}"]`)

/** An option of the detail panel, chosen in the object's « … » menu, or in the panel's own where the object has none. */
export async function panelOption(dock: Locator, action: 'dock-keep' | 'dock-side' | 'dock-collapse' | 'dock-detach') {
  // The heading comes with the object, and may bring the menu
  await dock.locator('.dock-heading, .open-tab-label').first().waitFor()
  await dock.locator('.dock-heading [aria-haspopup="menu"], [data-action="dock-menu"]').first().click()
  await dock.getByTestId('action-menu').locator(`[data-action="${action}"]`).click()
}
