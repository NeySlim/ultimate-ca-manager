/** The full permissions of a key open on a click and from the keyboard, not on a mouse hover alone. */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import ApiKeyScope from '../ApiKeyScope'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, o) => (o ? `${key} ${Object.values(o).join(': ')}` : key) }),
}))

const LONG = ['dashboard', 'certificates', 'cas', 'csrs', 'templates', 'private_keys'].map((r) => `read:${r}`)

describe('ApiKeyScope', () => {
  it('lists every permission of a long key behind its « ? »', () => {
    render(<ApiKeyScope id={7} permissions={LONG} />)
    const button = screen.getByRole('button', { name: /common\.permissions/ })
    expect(button).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(button)
    expect(button).toHaveAttribute('aria-expanded', 'true')
    const bubble = document.getElementById(button.getAttribute('aria-controls'))
    expect(bubble).toHaveClass('open')
    expect(bubble).toHaveTextContent('rbac.categories.templates: groups.actions.read')
    expect(bubble).toHaveTextContent('common.privateKey: groups.actions.read')
  })

  it('opens on keyboard focus', () => {
    render(<ApiKeyScope id={7} permissions={LONG} />)
    fireEvent.focus(screen.getByRole('button'))
    expect(screen.getByRole('button')).toHaveAttribute('aria-expanded', 'true')
  })

  it.each([[['read:*']], [['*']]])('has none for the preset %j, whose name says it all', (permissions) => {
    render(<ApiKeyScope id={7} permissions={permissions} />)
    expect(screen.queryByRole('button')).toBeNull()
  })

  // The cell cuts the text: what it hides must open, and a wildcard comes first
  it.each([
    [['*', 'write:cas', 'write:csrs', 'write:ssh'], 'rbac.anyResource: rbac.anyAction'],
    [['write:cas', 'write:csrs', 'write:ssh', 'read:*'], 'rbac.anyResource: groups.actions.read'],
    [['read:certificates', 'read:cas'], 'rbac.categories.certificates: groups.actions.read'],
  ])('starts %j with what matters and opens the rest', (permissions, first) => {
    const { container } = render(<ApiKeyScope id={7} permissions={permissions} />)
    expect(container.querySelector('.key-scope-text').textContent).toMatch(new RegExp(`^rbac.permissionOf ${first}`))
    expect(screen.getByRole('button')).toBeInTheDocument()
  })

  it('names the key its « ? » is about', () => {
    render(<ApiKeyScope id={7} name="ci-runner" permissions={LONG} />)
    expect(screen.getByRole('button', { name: /ci-runner/ })).toBeInTheDocument()
  })
})
