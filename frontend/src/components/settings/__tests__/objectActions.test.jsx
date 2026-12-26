/** The parts of a settings section: a row's named action with the others in a menu, and what a section folds. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, opts) => (opts?.name ? `${key}:${opts.name}` : key), i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

import RowActions from '../RowActions'
import SettingsFold from '../SettingsFold'

// The test DOM hides a popover but cannot show one
beforeEach(() => {
  HTMLElement.prototype.showPopover = function show() { this.style.display = 'block' }
  HTMLElement.prototype.hidePopover = function hide() { this.style.display = '' }
})
afterEach(() => { delete HTMLElement.prototype.showPopover; delete HTMLElement.prototype.hidePopover })

describe('RowActions', () => {
  const show = (over = {}) => {
    const on = { test: vi.fn(), edit: vi.fn(), remove: vi.fn(), row: vi.fn() }
    render(
      <div onClick={on.row}>
        <RowActions name="ops" main={{ id: 'test', icon: 'send', label: 'Test', onClick: on.test }} more={[
          { id: 'delete', icon: 'close', label: 'Delete', write: true, danger: true, onClick: on.remove },
          { id: 'edit', icon: 'settings', label: 'Edit', onClick: on.edit },
          false,
          { id: 'off', icon: 'block', label: 'Disable', disabled: true, onClick: vi.fn() },
        ]} {...over} />
        <button type="button">outside</button>
      </div>,
    )
    return on
  }
  const button = () => screen.getByRole('button', { name: 'settings.actionsFor:ops' })
  const menu = () => screen.queryByRole('menu', { name: 'settings.actionsFor:ops' })

  it('shows the usual action by its name, tied to its object, and hides the others behind a named button', () => {
    const on = show()
    fireEvent.click(screen.getByRole('button', { name: 'Test ops' }))
    expect(on.test).toHaveBeenCalledTimes(1)
    expect(menu()).toBeNull()
    expect(button()).toHaveAttribute('aria-haspopup', 'menu')
    expect(button()).toHaveAttribute('aria-expanded', 'false')
    // Neither opens the row they stand in
    fireEvent.click(button())
    expect(on.row).not.toHaveBeenCalled()
  })

  it('lists the others, the dangerous one last and apart, and runs the one chosen with the focus back on its button', () => {
    const on = show()
    fireEvent.click(button())
    expect(screen.getAllByRole('menuitem').map((el) => el.textContent)).toEqual(['Edit', 'Disable', 'Delete'])
    expect(screen.getByRole('separator').nextElementSibling).toHaveTextContent('Delete')
    expect(screen.getByRole('menuitem', { name: 'Delete' })).toHaveAttribute('data-write', '')
    fireEvent.click(screen.getByRole('menuitem', { name: 'Edit' }))
    expect(on.edit).toHaveBeenCalledTimes(1)
    expect(menu()).toBeNull()
    expect(document.activeElement).toBe(button())
  })

  it('is walked with the arrows past what is off, and Escape gives the focus back to its button', () => {
    const outer = vi.fn()
    document.addEventListener('keydown', outer)
    show()
    fireEvent.click(button())
    const at = () => document.activeElement.textContent
    expect(at()).toBe('Edit')
    fireEvent.keyDown(document.activeElement, { key: 'ArrowDown' })
    expect(at()).toBe('Delete')
    fireEvent.keyDown(document.activeElement, { key: 'ArrowDown' })
    expect(at()).toBe('Edit')
    fireEvent.keyDown(document.activeElement, { key: 'End' })
    expect(at()).toBe('Delete')
    outer.mockClear()
    fireEvent.keyDown(document.activeElement, { key: 'Escape' })
    document.removeEventListener('keydown', outer)
    expect(menu()).toBeNull()
    expect(document.activeElement).toBe(button())
    // The dialog around keeps its own Escape for the next one
    expect(outer).not.toHaveBeenCalled()
  })

  it('closes on a press elsewhere', () => {
    show()
    fireEvent.click(button())
    fireEvent.pointerDown(screen.getByText('outside'))
    expect(menu()).toBeNull()
  })

  it('draws no menu button when nothing is left for it', () => {
    show({ more: [false, null] })
    expect(screen.queryByRole('button', { name: 'settings.actionsFor:ops' })).toBeNull()
  })
})

describe('SettingsFold', () => {
  const fold = () => screen.getByRole('button', { name: /Rare/ })

  it('is closed at first, with its state beside its name, and opens on its name', () => {
    render(<SettingsFold title="Rare" state={['good', 'On']}><input aria-label="field" /></SettingsFold>)
    expect(fold()).toHaveAttribute('aria-expanded', 'false')
    expect(fold()).toHaveTextContent('On')
    expect(screen.queryByRole('textbox')).toBeNull()
    fireEvent.click(fold())
    expect(fold()).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('textbox')).toBeInTheDocument()
  })

  it('opens by itself on a field refused or searched for', () => {
    render(<SettingsFold title="Rare"><input aria-label="field" /></SettingsFold>)
    fireEvent.invalid(screen.getByLabelText('field'))
    expect(fold()).toHaveAttribute('aria-expanded', 'true')
  })

  it('draws a lazy content at the first opening only', () => {
    const drawn = vi.fn()
    const Content = () => { drawn(); return <p>content</p> }
    render(<SettingsFold title="Rare" lazy><Content /></SettingsFold>)
    expect(drawn).not.toHaveBeenCalled()
    fireEvent.click(fold())
    expect(screen.getByText('content')).toBeInTheDocument()
    fireEvent.click(fold())
    expect(screen.getByText('content')).not.toBeVisible()
  })
})
