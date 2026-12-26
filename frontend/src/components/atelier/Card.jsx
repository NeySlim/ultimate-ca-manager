/**
 * The mockup's card() and cardMenu(), a card of the overview: its title with a counter, what it shows
 * in a help bubble, its tools, the options menu (hide the card, customise the cards), then its body.
 */
import { useTranslation } from 'react-i18next'
import { ActionMenu } from './ActionMenu'
import { HelpTip } from './HelpTip'
import { Icon } from './Icon'

/**
 * help: what the card counts, in the « ? » beside the title; sub: a fact about what is shown, under it.
 * id: the card (card-<id>, the mockup's per-card rules); onFold: a button that folds it away; onHide, onCustomize: the two items of its menu;
 * onTable: a third item between them, the card's figures as a table and back (tableShown says which).
 */
export function Card({ id, title, count, help, sub, tools, onFold, onHide, onCustomize, onTable, tableShown = false, children }) {
  const { t } = useTranslation()
  const menu = [
    onTable && { id: 'card-table', icon: tableShown ? 'chart' : 'rows', label: t(tableShown ? 'atelier.chartView' : 'atelier.tableView'), onClick: onTable },
    onHide && { id: 'card-hide', icon: 'hide', label: t('atelier.hideCard'), onClick: onHide },
    onCustomize && { id: 'dash-cards', icon: 'cards', label: t('atelier.customizeCards'), onClick: onCustomize },
  ]
  return (
    <section className={`panel dash-card card-${id}`} id={`card-${id}`} data-card={id} aria-labelledby={`card-${id}-title`}>
      <header className="panel-heading">
        <div>
          <div className="card-title">
            <h2 id={`card-${id}-title`} tabIndex={-1}>{title}{count !== undefined && <span className="counter">{count}</span>}</h2>
            {help && <HelpTip id={`card-${id}-help`} label={title}>{help}</HelpTip>}
          </div>
          {sub && <p>{sub}</p>}
        </div>
        <div className="card-tools">
          {tools}
          {onFold && (
            <button type="button" className="icon-btn quiet card-fold" id={`card-fold-${id}`} aria-expanded="true" aria-label={t('atelier.foldCard', { name: title })}
              title={t('atelier.foldCardTitle')} onClick={onFold}>
              <Icon name="up" />
            </button>
          )}
          <ActionMenu label={t('atelier.cardOptions', { name: title })} name={title} items={menu} id={`card-menu-btn-${id}`} data-card-menu={id} />
        </div>
      </header>
      {children}
    </section>
  )
}

export default Card
