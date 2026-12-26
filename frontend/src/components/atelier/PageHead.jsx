/**
 * The mockup's pageHead() and moduleHead(): the title (focused by script after a navigation),
 * the total in words, one sentence of intent, then the page actions: one main, one secondary at most,
 * the others under « … ».
 */
import { useTranslation } from 'react-i18next'
import { useMobile } from '../../contexts/MobileContext'
import { ActionMenu } from './ActionMenu'

/**
 * `more`: the items of the head's « … » menu (ActionMenu); `phone: true` marks one a wider screen shows as a
 * button of `actions`, which a phone hides but for the main one.
 * `moreNote`: one line under that menu's actions.
 * `bar`: a form's save state and buttons, held in the head, over the form column, while the page scrolls.
 */
export function PageHead({ title, total, intent, actions, more, moreNote, bar }) {
  const { t } = useTranslation()
  const { isMobile } = useMobile()
  const items = (more || []).filter((a) => a && (isMobile || !a.phone))
  return (
    <header className="page-head">
      <div>
        <div className="title-line">
          <h1 id="main-title" tabIndex={-1}>{title}</h1>
          <span className="total">{total ?? ''}</span>
        </div>
        {intent && <p>{intent}</p>}
      </div>
      {(actions || items.length > 0) && (
        <div className="actions">
          {actions}
          <ActionMenu label={t('atelier.pageActions', { name: title })} name={title} items={items} note={moreNote} data-action="page-more" />
        </div>
      )}
      {bar}
    </header>
  )
}

export default PageHead
