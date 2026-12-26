/**
 * The tabs of the Activity page: the audit journal and the system logs, each a page of its own at its own address
 * (/audit, /logs) with its own guard, hence links rather than a tab panel.
 */
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { moduleById } from '../../navigation/registry'
import { prefetchModule } from '../../navigation/prefetch'

const TABS = [['audit', 'audit.tabAudit'], ['logs', 'logs.title']]

export function ActivityTabs({ current }) {
  const { t } = useTranslation()
  return (
    <nav className="page-views" aria-label={t('audit.pageTitle')}>
      <div className="page-views-row">
        {TABS.map(([id, labelKey]) => (
          <Link key={id} to={moduleById(id).path} className={id === current ? 'view-btn active' : 'view-btn'} data-view={id}
            aria-current={id === current ? 'page' : undefined} onMouseEnter={() => prefetchModule(id)} onFocus={() => prefetchModule(id)}>
            {t(labelKey)}
          </Link>
        ))}
      </div>
    </nav>
  )
}
