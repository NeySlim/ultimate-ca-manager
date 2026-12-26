/** One « … » in the detail panel: the object's menu takes the panel's options, under « Display », danger still last. */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k) => k, i18n: { language: 'en' } }) }))
vi.mock('../../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: false }) }))

import { ActionMenu } from '../ActionMenu'
import { Dock, DockBody } from '../Dock'

const items = [
  { id: 'delete', icon: 'close', label: 'Delete', danger: true, onClick: vi.fn() },
  { id: 'copy', icon: 'copy', label: 'Copy the name', onClick: vi.fn() },
]
const panel = ({ actions, children = <p>body</p>, ...dock }) => render(
  <Dock label="Panel" tabsLabel="Open" tabs={[{ key: 1, title: 'www', icon: 'cert' }]} activeKey={1} onClose={() => {}} {...dock}>
    <DockBody icon="cert" title="www" actions={actions} sections={[['overview', 'Overview']]} section="overview" onSection={() => {}} sectionsLabel="Sections">
      {children}
    </DockBody>
  </Dock>,
)
const menus = () => [...document.querySelectorAll('[aria-haspopup="menu"]')].map((b) => b.getAttribute('aria-label'))

describe('the one menu of the panel', () => {
  it('holds the actions of the object, then how the panel is shown, the danger last', () => {
    const onDetach = vi.fn()
    panel({ actions: <ActionMenu label="Actions for www" items={items} />, onDetach, onKeep: vi.fn(), kept: true })
    expect(menus()).toEqual(['Actions for www'])
    fireEvent.click(screen.getByRole('button', { name: 'Actions for www' }))
    const menu = screen.getByRole('menu')
    expect(within(menu).getAllByRole('group').map((g) => g.dataset.group)).toEqual(['use', 'view', 'danger'])
    const view = within(menu).getByRole('group', { name: 'inspector.display' })
    expect(within(view).getByRole('menuitemcheckbox', { name: 'inspector.keepOpen' })).toHaveAttribute('aria-checked', 'true')
    fireEvent.click(within(view).getByRole('menuitem', { name: 'inspector.detach' }))
    expect(onDetach).toHaveBeenCalledTimes(1)
  })

  it('is the panel\'s own where the object has none', () => {
    panel({ actions: <button type="button">Edit</button>, onDetach: vi.fn() })
    expect(menus()).toEqual(['inspector.panelMenu'])
    fireEvent.click(screen.getByRole('button', { name: 'inspector.panelMenu' }))
    expect(screen.getAllByRole('menuitem').map((b) => b.textContent)).toEqual(['inspector.dockBottom', 'inspector.detach'])
  })

  it('leaves the menu of a row inside the panel to that row', () => {
    panel({ actions: null, children: <ActionMenu label="Row" items={items} /> })
    expect(menus()).toEqual(['inspector.panelMenu', 'Row'])
    fireEvent.click(screen.getByRole('button', { name: 'Row' }))
    expect(screen.getAllByRole('menuitem').map((b) => b.textContent)).toEqual(['Copy the name', 'Delete'])
  })

  it('comes back to the panel when the object\'s menu goes', () => {
    const body = (actions) => (
      <Dock label="Panel" tabsLabel="Open" tabs={[{ key: 1, title: 'www', icon: 'cert' }]} activeKey={1} onClose={() => {}}>
        <DockBody icon="cert" title="www" actions={actions} sections={[['overview', 'Overview']]} section="overview" onSection={() => {}} sectionsLabel="Sections"><p /></DockBody>
      </Dock>
    )
    const { rerender } = render(body(<ActionMenu label="Actions for www" items={items} />))
    expect(menus()).toEqual(['Actions for www'])
    rerender(body(null))
    expect(menus()).toEqual(['inspector.panelMenu'])
  })
})
