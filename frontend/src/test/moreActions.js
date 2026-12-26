/** The « … » menu (ActionMenu) of a row, a panel or a page head: open it, pick an action. */
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

const menuItem = (name) => within(screen.getByTestId('action-menu')).getByRole('menuitem', { name })

/** Opens the menu of a button (the element, or its accessible name) and clicks the action of that name. */
export function pickAction(button, name) {
  fireEvent.click(button instanceof Element ? button : screen.getByRole('button', { name: button }))
  fireEvent.click(menuItem(name))
}

/** Picks an action in the « … » of the detail panel. */
export const pickPanelAction = (dock, name) => pickAction(dock.querySelector('.dock-heading [aria-haspopup="menu"]'), name)

/** Every action a row or a card offers, the named button then the open « … » menu, by its words. */
export function actionsOf(row) {
  const more = row.querySelector('[aria-haspopup="menu"]')
  if (more && more.getAttribute('aria-expanded') !== 'true') fireEvent.click(more)
  return [...row.querySelectorAll('.btn-sm'), ...within(row).queryAllByRole('menuitem')]
}
export const actionNames = (row) => actionsOf(row).map((b) => b.textContent.trim())

/** The object's own actions in the one « … » of a detail panel, by id: how the panel is shown is a group of its own. */
export function panelActions(dock) {
  const more = dock.querySelector('.dock-heading [aria-haspopup="menu"]')
  if (!more) return []
  if (more.getAttribute('aria-expanded') !== 'true') fireEvent.click(more)
  return [...dock.querySelectorAll('[data-testid="action-menu"] [role=group]:not([data-group=view]) [data-action]')].map((b) => b.dataset.action)
}

/** The « … » of the certificate shown in the dock. */
export async function openMoreActions() {
  const trigger = await waitFor(() => {
    const el = document.querySelector('[data-cert-menu]')
    if (!el) throw new Error('no « … » in the dock yet')
    return el
  })
  fireEvent.click(trigger)
  return screen.getByTestId('action-menu')
}

export async function chooseMoreAction(name) {
  await openMoreActions()
  fireEvent.click(menuItem(name))
}
