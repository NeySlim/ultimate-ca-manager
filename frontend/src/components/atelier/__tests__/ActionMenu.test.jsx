/** The one « … » menu: anchored to its button, grouped with the dangerous actions last, driven from the keyboard, a sheet on a phone. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'

const layout = vi.hoisted(() => ({ isMobile: false }))
vi.mock('../../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: layout.isMobile }) }))

import { ActionMenu } from '../ActionMenu'

const run = vi.fn()
const items = [
  { id: 'delete', icon: 'trash', label: 'Delete', danger: true, write: true, onClick: () => run('delete') },
  { id: 'copy', icon: 'copy', label: 'Copy the name', onClick: () => run('copy') },
  { id: 'rename', icon: 'edit', label: 'Rename', write: true, onClick: () => run('rename') },
  false,
  { id: 'deploy', icon: 'upload', label: 'Deploy', disabled: true, title: 'Issue it first', onClick: () => run('deploy') },
  { id: 'activity', icon: 'activity', label: 'Activity', onClick: () => run('activity') },
]
const draw = (props) => render(<ActionMenu label="Other actions for www" name="www" items={items} data-cert-menu="7" {...props} />)
const button = () => screen.getByRole('button', { name: 'Other actions for www' })
const open = () => { fireEvent.click(button()); return screen.getByRole('menu', { name: 'Other actions for www' }) }
const names = (menu) => within(menu).getAllByRole('menuitem').map((b) => b.textContent)

beforeEach(() => { layout.isMobile = false; run.mockReset() })

describe('ActionMenu', () => {
  it('is a menu button, closed until pressed, its attributes on the button', () => {
    draw()
    expect(button()).toHaveAttribute('aria-haspopup', 'menu')
    expect(button()).toHaveAttribute('aria-expanded', 'false')
    expect(button()).toHaveAttribute('data-cert-menu', '7')
    expect(screen.queryByRole('menu')).toBeNull()
    open()
    expect(button()).toHaveAttribute('aria-expanded', 'true')
    expect(document.querySelector('dialog')).toBeNull()
  })

  it('groups what it offers: use, change, then danger, whatever the order given', () => {
    draw()
    const menu = open()
    const groups = within(menu).getAllByRole('group')
    expect(groups.map((g) => g.dataset.group)).toEqual(['use', 'edit', 'danger'])
    expect(names(menu)).toEqual(['Copy the name', 'DeployIssue it first', 'Activity', 'Rename', 'Delete'])
    expect(within(menu).getByRole('menuitem', { name: 'Delete' })).toHaveClass('danger')
    expect(within(menu).getByRole('menuitem', { name: 'Rename' })).toHaveAttribute('data-write', '')
    expect(within(menu).getByRole('menuitem', { name: 'Activity' })).not.toHaveAttribute('data-write')
  })

  it('takes the focus on its first item, moves by the arrows, gives it back on Escape', () => {
    draw()
    const menu = open()
    const item = (name) => within(menu).getByRole('menuitem', { name })
    expect(item('Copy the name')).toHaveFocus()
    // One that cannot run is reached too: it says why, and does nothing
    fireEvent.keyDown(document.activeElement, { key: 'ArrowDown' })
    expect(item('Deploy')).toHaveFocus()
    expect(item('Deploy')).toHaveAttribute('aria-disabled', 'true')
    expect(item('Deploy')).toHaveAccessibleDescription('Issue it first')
    fireEvent.click(item('Deploy'))
    expect(run).not.toHaveBeenCalled()
    fireEvent.keyDown(document.activeElement, { key: 'ArrowDown' })
    expect(item('Activity')).toHaveFocus()
    fireEvent.keyDown(document.activeElement, { key: 'End' })
    expect(item('Delete')).toHaveFocus()
    fireEvent.keyDown(document.activeElement, { key: 'ArrowDown' })
    expect(item('Copy the name')).toHaveFocus()
    // The layer under the menu (a panel, a window) answers the next Escape only
    expect(fireEvent.keyDown(document.activeElement, { key: 'Escape' })).toBe(false)
    expect(screen.queryByRole('menu')).toBeNull()
    expect(button()).toHaveFocus()
  })

  it('gives the focus back before it runs an action, so that a dialog knows its opener', () => {
    const seen = []
    draw({ items: [{ id: 'export', icon: 'download', label: 'Export', onClick: () => seen.push(document.activeElement) }] })
    fireEvent.click(within(open()).getByRole('menuitem', { name: 'Export' }))
    expect(seen).toEqual([button()])
    expect(screen.queryByRole('menu')).toBeNull()
  })

  it('closes on a click outside, which reaches nothing under it, the row included', () => {
    const row = vi.fn()
    render(<div onClick={row}><ActionMenu label="Other actions for www" items={items} /></div>)
    open()
    fireEvent.click(document.querySelector('.action-layer'))
    expect(screen.queryByRole('menu')).toBeNull()
    expect(button()).toHaveFocus()
    expect(row).not.toHaveBeenCalled()
  })

  it('is a sheet that names its object on a phone, and gives a note under the actions', () => {
    layout.isMobile = true
    draw({ note: 'A revoked certificate is not renewed.' })
    const menu = open()
    expect(menu.closest('.action-menu')).toHaveClass('sheet')
    expect(menu.closest('.action-menu')).toHaveTextContent(/^www/)
    expect(menu).toHaveAccessibleDescription('A revoked certificate is not renewed.')
  })

  it('draws nothing without an action', () => {
    expect(draw({ items: [false, null] }).container.innerHTML).toBe('')
  })
})
