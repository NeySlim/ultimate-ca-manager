import { fireEvent, within } from '@testing-library/react'

const escaped = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** The named action of a row (its label, then the object's name), or null. */
export const rowAction = (row, label) => within(row).queryByRole('button', { name: new RegExp(`^${escaped(label)}( |$)`) })

/** Opens the menu of a row and gives the entry `label`, or null; without a label, the labels it offers. */
export function rowMenu(row, label) {
  const button = row.querySelector('.object-actions [aria-haspopup="menu"]')
  if (!button) return label === undefined ? [] : null
  if (button.getAttribute('aria-expanded') !== 'true') fireEvent.click(button)
  const entries = [...row.querySelectorAll('[role="menuitem"]')]
  return label === undefined ? entries.map((el) => el.textContent) : entries.find((el) => el.textContent === label) || null
}
