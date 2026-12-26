/**
 * The mockup's pageHead() and moduleHead(): the title (focused by script after a navigation), a word beside it
 * (`total`) and a sentence under it (`intent`) for the page that says something its content does not, then the page
 * actions: one main, one secondary at most, the others under « … »; under it, the tabs of the pages that share its
 * entry in the side menu (PageTabs).
 */
import { useLayoutEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { useMobile } from '../../contexts/MobileContext'
import { ActionMenu } from './ActionMenu'
import { Btn } from './Btn'
import { HEAD_BAR } from './HeadBar'
import { PageTabs } from './PageTabs'

const HEAD_ACTIONS = 'page-head-actions'

/**
 * `actions`: the main action. `more`: the others, items of the head's « … » menu (ActionMenu); the one that has
 * `button` (props of Btn) is that button beside the main action, and an item of the menu on a phone only.
 * `moreNote`: one line under that menu's actions.
 * `bar`: a form's save state and buttons, held in the head, over the form column, while the page scrolls; a form
 * drawn further down puts its own there (HeadBar).
 * `slot`: the actions come from the view shown under the head (HeadActions).
 */
/** The buttons of a head: the ones shown on a wide page, then the others under « … »; on a phone every one of `more` is there. */
export function HeadButtons({ title, actions, more, moreNote }) {
  const { t } = useTranslation()
  const { isMobile } = useMobile()
  const others = (more || []).filter(Boolean)
  const shown = isMobile ? [] : others.filter((a) => a.button)
  const items = isMobile ? others : others.filter((a) => !a.button)
  return (
    <>
      {shown.map(({ id, icon, label, write, disabled, onClick, button }) => (
        <Btn key={id} icon={icon} write={write} disabled={disabled || undefined} onClick={onClick} {...button}>{label}</Btn>
      ))}
      {actions}
      <ActionMenu label={t('atelier.pageActions', { name: title })} name={title} items={items} note={moreNote} data-action="page-more" />
    </>
  )
}

/** The page actions of a view drawn further down (a tab of the page): in the head (PageHead `slot`), in place without one. */
export function HeadActions(props) {
  const [head, setHead] = useState(null)
  useLayoutEffect(() => { setHead(document.getElementById(HEAD_ACTIONS)) }, [])
  const buttons = <HeadButtons {...props} />
  return head ? createPortal(buttons, head) : buttons
}

export function PageHead({ title, total, intent, actions, more, moreNote, bar, slot = false }) {
  const buttons = actions || (more || []).some(Boolean)
  return (<>
    <header className="page-head">
      <div>
        <div className="title-line">
          <h1 id="main-title" tabIndex={-1}>{title}</h1>
          {total && <span className="total">{total}</span>}
        </div>
        {intent && <p>{intent}</p>}
      </div>
      {buttons && <div className="actions"><HeadButtons title={title} actions={actions} more={more} moreNote={moreNote} /></div>}
      {slot && <div className="actions" id={HEAD_ACTIONS} />}
      <div className="head-bar" id={HEAD_BAR}>{bar}</div>
    </header>
    <PageTabs />
  </>)
}

export default PageHead
