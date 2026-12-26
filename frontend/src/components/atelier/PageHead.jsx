/**
 * The mockup's pageHead() and moduleHead(): the title (focused by script after a navigation), a word beside it
 * (`total`) and a sentence under it (`intent`) for the page that says something its content does not, then the page
 * actions: one main, one secondary at most, the others under « … »; under it, the tabs of the pages that share its
 * entry in the side menu (PageTabs).
 */
import { useTranslation } from 'react-i18next'
import { useMobile } from '../../contexts/MobileContext'
import { ActionMenu } from './ActionMenu'
import { Btn } from './Btn'
import { HEAD_ACTIONS, HEAD_BAR } from './HeadBar'
import { PageTabs } from './PageTabs'

/**
 * `actions`: the main action. `more`: the others, items of the head's « … » menu (ActionMenu); the one that has
 * `button` (props of Btn) is that button beside the main action, and an item of the menu on a phone only.
 * `moreNote`: one line under that menu's actions.
 * `bar`: a form's save state and buttons, held in the head, over the form column, while the page scrolls; a form
 * drawn further down puts its own there (HeadBar).
 * `slot`: the actions come from the view shown under the head (HeadActions).
 */
export function PageHead({ title, total, intent, actions, more, moreNote, bar, slot = false }) {
  const { t } = useTranslation()
  const { isMobile } = useMobile()
  const others = (more || []).filter(Boolean)
  const shown = isMobile ? [] : others.filter((a) => a.button)
  const items = isMobile ? others : others.filter((a) => !a.button)
  return (<>
    <header className="page-head">
      <div>
        <div className="title-line">
          <h1 id="main-title" tabIndex={-1}>{title}</h1>
          {total && <span className="total">{total}</span>}
        </div>
        {intent && <p>{intent}</p>}
      </div>
      {(actions || others.length > 0) && (
        <div className="actions">
          {shown.map(({ id, icon, label, write, disabled, onClick, button }) => (
            <Btn key={id} icon={icon} write={write} disabled={disabled || undefined} onClick={onClick} {...button}>{label}</Btn>
          ))}
          {actions}
          <ActionMenu label={t('atelier.pageActions', { name: title })} name={title} items={items} note={moreNote} data-action="page-more" />
        </div>
      )}
      {slot && <div className="actions" id={HEAD_ACTIONS} />}
      <div className="head-bar" id={HEAD_BAR}>{bar}</div>
    </header>
    <PageTabs />
  </>)
}

export default PageHead
