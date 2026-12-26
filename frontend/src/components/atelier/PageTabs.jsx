/**
 * The pages one entry of the side menu holds, as a row of tabs under the page's head. Each is an address with a
 * guard of its own, hence links; the shell gives those the account may open (pageTabsSlot.js), so a page
 * declares nothing. Outside the shell, or alone in its entry, a page has none.
 */
import { useContext } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { PageTabsContext } from './pageTabsSlot'

export function PageTabs() {
  const { t } = useTranslation()
  const slot = useContext(PageTabsContext)
  if (!slot) return null
  return (
    <nav className="page-views page-tabs" aria-label={slot.label}>
      <div className="page-views-row">
        {slot.tabs.map(({ id, labelKey, to }) => (
          <Link key={id} to={to} className={id === slot.current ? 'view-btn active' : 'view-btn'} data-page-tab={id}
            aria-current={id === slot.current ? 'page' : undefined}>
            {t(labelKey)}
          </Link>
        ))}
      </div>
    </nav>
  )
}
