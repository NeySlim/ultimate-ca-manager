/** The page head: one main action, the others beside it or under « … », all of them there on a phone. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

vi.mock('react-i18next', async () => {
  const { enI18n } = await import('../../../test/enT')
  return { useTranslation: () => enI18n, Trans: ({ children }) => children }
})
const layout = vi.hoisted(() => ({ isMobile: false }))
vi.mock('../../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: layout.isMobile }) }))

import { HeadActions, PageHead } from '../PageHead'
import { Btn } from '../Btn'
import { pickAction } from '../../../test/moreActions'

const onImport = vi.fn()
const onHelp = vi.fn()
const more = [
  { id: 'import', icon: 'upload', label: 'Import', write: true, button: { id: 'list-import', tone: 'quiet' }, onClick: onImport },
  { id: 'help', icon: 'help', label: 'Read the list', onClick: onHelp },
  false,
]
const head = (props) => render(<PageHead title="Templates" more={more} actions={<Btn tone="primary">New</Btn>} {...props} />)
const buttons = () => [...document.querySelectorAll('.page-head .actions > button')].map((b) => b.textContent || b.getAttribute('aria-label'))

beforeEach(() => { layout.isMobile = false; vi.clearAllMocks() })

describe('PageHead', () => {
  it('shows the action that has a button beside the main one, the others under « … », last', () => {
    head()
    expect(buttons()).toEqual(['Import', 'New', 'Other actions of Templates'])
    fireEvent.click(document.getElementById('list-import'))
    expect(onImport).toHaveBeenCalledTimes(1)
    expect(document.getElementById('list-import')).toHaveAttribute('data-write', '')
    fireEvent.click(screen.getByRole('button', { name: 'Other actions of Templates' }))
    expect(screen.getAllByRole('menuitem').map((b) => b.textContent)).toEqual(['Read the list'])
  })

  it('keeps the main action alone on a phone, every other one under « … »', () => {
    layout.isMobile = true
    head()
    expect(buttons()).toEqual(['New', 'Other actions of Templates'])
    pickAction('Other actions of Templates', 'Import')
    expect(onImport).toHaveBeenCalledTimes(1)
  })

  it('draws neither an empty bar nor an empty menu', () => {
    head({ more: [false], actions: false })
    expect(document.querySelector('.page-head .actions')).toBeNull()
  })
})

describe('HeadActions', () => {
  const tab = () => render(<><PageHead title="Deployment" slot /><main><HeadActions title="Targets" more={more} actions={<Btn tone="primary">New</Btn>} /></main></>)

  it('puts the actions of a tab in the head, the same way', () => {
    tab()
    expect(buttons().slice(0, 2)).toEqual(['Import', 'New'])
    expect(document.querySelector('main')).toBeEmptyDOMElement()
  })

  it('keeps every one of them in the menu on a phone', () => {
    layout.isMobile = true
    tab()
    pickAction(document.querySelector('.page-head [data-action="page-more"]'), 'Import')
    expect(onImport).toHaveBeenCalledTimes(1)
  })
})
