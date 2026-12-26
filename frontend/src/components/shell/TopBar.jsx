/** The bar over the page: on a phone (onOpenMenu) the menu's button and the brand, then the search, notifications, help and account. */
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { Icon } from '../atelier/Icon'
import { markSrc } from '../atelier/icons'
import { NotificationBell } from './NotificationBell'
import { UserMenu } from './UserMenu'
import './shell.css'

export function TopBar({ can, onOpenMenu, onOpenSearch, onOpenHelp, hasHelp }) {
  const { t } = useTranslation()
  return (
    <header className="masthead">
      {onOpenMenu && (
        <>
          <button type="button" className="icon-btn quiet" id="menu-button" data-action="menu" aria-haspopup="dialog" aria-label={t('shell.menu.open')} onClick={onOpenMenu}>
            <Icon name="rows" />
          </button>
          <Link to="/" className="brand" aria-label="UCM" data-nav="dashboard"><img src={markSrc} width="28" height="32" alt="" /><strong>UCM</strong></Link>
        </>
      )}
      <button type="button" className="btn search-command" id="shell-search" data-action="command" aria-label={t('shell.search')} onClick={onOpenSearch}>
        <Icon name="search" /><span>{t('shell.searchPlaceholder')}</span><kbd>Ctrl K</kbd>
      </button>
      <div className="global-tools">
        <NotificationBell can={can} />
        {hasHelp && (
          <button type="button" className="icon-btn quiet help-button" data-action="help" aria-label={t('common.help')} onClick={() => onOpenHelp()}>
            <Icon name="help" />
          </button>
        )}
        <UserMenu can={can} />
      </div>
    </header>
  )
}
