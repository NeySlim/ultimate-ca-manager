/**
 * The views of a page as a row of underlined tabs under its head: one tab per view, its counter when it has
 * one, the arrow keys, the panel the tabs control. No tab ever leaves the row for a menu.
 */
import { useState } from 'react'
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en' } }),
}))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn() }) }))
vi.mock('../../../hooks', () => ({ useClipboard: () => ({ copy: vi.fn() }) }))

import { ViewSwitch } from '../atelierParts'

const OPTIONS = [
  { value: 'accounts', label: 'Accounts', count: 1234 }, { value: 'dns', label: 'DNS providers', count: null },
  { value: 'empty', label: 'Domains', count: 0 }, { value: 'config', label: 'Settings' },
]

function Page({ initial = 'accounts', onChange = () => {} }) {
  const [value, setValue] = useState(initial)
  return (
    <ViewSwitch id="acme-view" label="View" value={value} options={OPTIONS} onChange={(v) => { onChange(v); setValue(v) }}>
      <p>panel of {value}</p>
    </ViewSwitch>
  )
}

const tab = (name) => screen.getByRole('tab', { name: new RegExp(`^${name}`) })
afterEach(() => vi.restoreAllMocks())

describe('the views of a page', () => {
  it('draws one tab per view in a named tablist, the shown one selected and controlling the panel', () => {
    render(<Page initial="config" />)
    const list = screen.getByRole('tablist', { name: 'View' })
    expect([...list.children].map((b) => b.id)).toEqual(['acme-view-tab-accounts', 'acme-view-tab-dns', 'acme-view-tab-empty', 'acme-view-tab-config'])
    expect(tab('Settings')).toHaveAttribute('aria-selected', 'true')
    expect(tab('Settings')).toHaveClass('view-btn', 'active')
    expect(tab('Accounts')).toHaveAttribute('aria-selected', 'false')
    // The roving focus: only the shown tab is in the Tab order
    expect(tab('Settings')).toHaveAttribute('tabindex', '0')
    expect(tab('Accounts')).toHaveAttribute('tabindex', '-1')
    const panel = screen.getByRole('tabpanel')
    expect(panel).toHaveAttribute('id', 'acme-view-panel')
    expect(panel).toHaveAttribute('aria-labelledby', 'acme-view-tab-config')
    expect(panel).toHaveTextContent('panel of config')
    for (const t of screen.getAllByRole('tab')) expect(t).toHaveAttribute('aria-controls', 'acme-view-panel')
    expect(screen.queryByRole('button', { name: 'common.more' })).toBeNull()
  })

  it('counts the views whose number is known', () => {
    render(<Page />)
    expect(tab('Accounts').querySelector('.counter')).toHaveTextContent('1,234')
    expect(tab('Domains').querySelector('.counter')).toHaveTextContent('0')
    expect(tab('DNS providers').querySelector('.counter')).toBeNull()
    expect(tab('Settings').querySelector('.counter')).toBeNull()
  })

  it('a click shows the view', () => {
    const onChange = vi.fn()
    render(<Page onChange={onChange} />)
    fireEvent.click(tab('DNS providers'))
    expect(onChange).toHaveBeenCalledWith('dns')
    expect(screen.getByRole('tabpanel')).toHaveTextContent('panel of dns')
  })

  it('the arrows, Home and End move the view and the focus, wrapping at the ends', async () => {
    const user = userEvent.setup()
    render(<Page />)
    tab('Accounts').focus()
    for (const [key, name] of [['{ArrowRight}', 'DNS providers'], ['{End}', 'Settings'], ['{ArrowRight}', 'Accounts'], ['{ArrowLeft}', 'Settings'], ['{Home}', 'Accounts']]) {
      await user.keyboard(key)
      expect(tab(name)).toHaveFocus()
      expect(tab(name)).toHaveAttribute('aria-selected', 'true')
    }
  })

  it('brings the shown tab into sight when the row scrolls', () => {
    vi.spyOn(HTMLElement.prototype, 'offsetLeft', 'get').mockImplementation(function left() { return OPTIONS.findIndex((o) => o.value === this.dataset.view) * 100 })
    vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(100)
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(200)
    render(<Page />)
    const row = screen.getByRole('tablist')
    fireEvent.click(tab('Settings'))
    expect(row.scrollLeft).toBe(250)
  })
})
