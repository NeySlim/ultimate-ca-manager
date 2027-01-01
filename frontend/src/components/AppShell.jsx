/**
 * The console's frame: the menu down the left side, the bar over the page, session banner and notification
 * panel, the stage (the page and its banners; a zone draws its own dock). The shell's own parts are drawn
 * under .atl (atl-island: no box of its own); the page slot is not, a page brings its own.
 */
import { Suspense, useState, useEffect, useCallback, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Outlet, useLocation } from 'react-router'
import { LoadingSpinner } from './LoadingSpinner'
import { TopBar } from './shell/TopBar'
import { SideMenu, MenuDrawer } from './shell/SideMenu'
import { useSideMenu } from './shell/useSideMenu'
import { useWorkLeft } from './shell/useWorkLeft'
import { StateBanners } from './shell/StateBanners'
import { NodesDialog } from './shell/NodesDialog'
import { haState, useHealth, useWriteGuard } from './shell/health'
import { useCentralWriteGuard } from './shell/writeGuard'
import { entryIdOf, moduleById, tabsOf, titleKey } from '../navigation/registry'
import { prefetchMenuAtIdle } from '../navigation/prefetch'
import { resolveActivePageId } from './shell/activePage'
import { CommandPalette, useKeyboardShortcuts } from './CommandPalette'
import { HelpDialog } from './shell/HelpDialog'
import { guideHref } from '../navigation/guide'
import { UpdatePopup } from './UpdatePopup'
import { KofiSupportCard } from './KofiSupportCard'
import { usePermission } from '../hooks'
import { useAuth } from '../contexts/AuthContext'
import { useNotification } from '../contexts/NotificationContext'
import { useThemeColor } from '../lib/themeColor'
import { BANNER_SLOT } from '../lib/sessionBannerSlot'
import { NOTIF_SLOT } from './shell/NotificationBell'
import { ShellBannersContext } from './shell/bannersSlot'
import { PageTabsContext } from './atelier/pageTabsSlot'
import { DetachedProvider } from './detached/DetachedContext'
import { DetachedLayer } from './detached/DetachedLayer'
import { usePanel, openedPanel } from './shell/openPanel'

// Mounts only once the page in the Suspense boundary has been drawn: the signal to prefetch the menu
function PageReady({ onReady }) {
  useEffect(() => onReady(), [onReady])
  return null
}

export function AppShell() {
  const { t } = useTranslation()
  const location = useLocation()
  const { isAdmin, hasPermission, canAny } = usePermission()
  const can = { isAdmin, hasPermission, canAny }
  const { rail, narrow, phone, toggle: toggleMenu } = useSideMenu()
  const work = useWorkLeft(can)
  // Stable, reading the latest rights: a render must not restart the idle prefetch
  const canRef = useRef(can)
  canRef.current = can
  const prefetchMenu = useCallback(() => prefetchMenuAtIdle({
    isAdmin: () => canRef.current.isAdmin(),
    hasPermission: (p) => canRef.current.hasPermission(p),
    canAny: (p) => canRef.current.canAny(p),
  }), [])
  // The shell's own messages (network back), in the app's message area
  const messages = useNotification()
  const notice = (text) => messages?.showInfo?.(text)
  // The palette and the help are panels of the shell: opening one closes the bar's menu or panel open
  const [paletteAsked, setCommandPaletteOpen] = usePanel('palette')
  // Before the session check the rights are unknown and a chosen entry would open nothing: the request
  // waits for the check and the palette shows once it has found a session
  const { sessionChecked, isAuthenticated, loading } = useAuth()
  const commandPaletteOpen = paletteAsked && sessionChecked && isAuthenticated
  const openPalette = () => setCommandPaletteOpen(true)
  // The menu over the page, on a phone and in a narrow window
  const [drawerOpen, setDrawerOpen] = usePanel('menu')
  const closeDrawer = useCallback(() => setDrawerOpen(false), [setDrawerOpen])
  useEffect(() => { if (!narrow) closeDrawer() }, [narrow, closeDrawer])
  // The help asked: { returnTo } the id that takes the focus back
  const [helpOpen, setHelpOpen] = usePanel('help')
  const [helpAsk, setHelpAsk] = useState({})
  const help = helpOpen ? helpAsk : null
  const setHelp = useCallback((ask) => { if (ask) setHelpAsk(ask); setHelpOpen(!!ask) }, [setHelpOpen])
  // Cluster nodes, read from the service status (read:settings), from the menu's foot or the HA banner
  const [nodesOpen, setNodesOpen] = useState(false)
  const ha = haState(useHealth())
  const showNodes = hasPermission('read:settings') ? () => setNodesOpen(true) : undefined
  // Offline or in maintenance, every write control of every page waits, pointing to the banner
  useCentralWriteGuard(useWriteGuard())
  // A zone drawn from the mockup shows the banners in its page content and claims them
  const [claims, setClaims] = useState(0)
  const claim = useCallback(() => { setClaims(c => c + 1); return () => setClaims(c => c - 1) }, [])
  const bannerNode = <StateBanners onShowNodes={showNodes} onNotice={notice} />
  const banners = { claim, node: bannerNode }

  // Derive the active nav item from the URL (see resolveActivePageId)
  const activePage = resolveActivePageId(location.pathname)
  const onOverview = activePage === '' || activePage === 'dashboard'
  
  // Map URL paths to helpContent keys
  // Use full path for nested routes (e.g. /ssh/cas → sshCas)
  const fullPath = location.pathname.replace(/^\//, '').replace(/\/$/, '')
  const helpPageKeyMap = {
    '': 'dashboard',
    'audit': 'auditLogs',
    'crl-ocsp': 'crlocsp',
    'acme-client': 'acmeClient',
    'code-signing': 'codeSigning',
    'users': 'usersGroups',
    'tools': 'certTools',
    'logs': 'systemLogs',
    'ssh/cas': 'sshCas',
    'ssh/certificates': 'sshCertificates',
    'ssh/hosts': 'sshHosts'
  }
  const helpPageKey = helpPageKeyMap[fullPath] || helpPageKeyMap[activePage] || activePage
  
  // Pages that have contextual help
  const pagesWithHelp = [
    // Core pages
    'certificates', 'cas', 'csrs', 'users', 'templates',
    'acme', 'acme-client', 'scep', 'est', 'windows', 'deployment', 'tsa', 'code-signing', 'settings', 'truststore', 'crl-ocsp',
    'tools', 'audit', 'account', 'operations', 'user-certificates',
    // Pro pages
    'rbac', 'hsm', 'logs',
    // SSH pages
    'ssh-cas', 'ssh-certificates', 'ssh-hosts',
    // Governance pages
    'keyRecovery', 'policies', 'approvals', 'reports', 'discovery'
  ]
  const hasHelp = pagesWithHelp.includes(activePage) || activePage === ''

  // No arrival notice on expiries: the state counters and the bell already say them

  // The tab names the page; the browser chrome takes the theme's background
  const view = new URLSearchParams(location.search).get('tab')
  const pageKey = titleKey(activePage || 'dashboard', view)
  const pageName = pageKey ? t(pageKey) : ''
  useEffect(() => {
    document.title = pageName ? `${pageName} · UCM` : 'UCM'
  }, [pageName])
  useThemeColor()

  // Closing the palette gives the focus back to the search button when nothing else took it
  const setPalette = (open) => {
    setCommandPaletteOpen(open)
    if (!open) {
      setTimeout(() => {
        const active = document.activeElement
        if (!active || active === document.body) document.getElementById('shell-search')?.focus()
      }, 0)
    }
  }

  // Keyboard shortcuts
  useKeyboardShortcuts({
    onCommandPalette: openPalette
  })

  // ? key opens help panel (when not typing in an input)
  useEffect(() => {
    const handleHelpKey = (e) => {
      if (e.key === '?' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName) && !e.target.isContentEditable) {
        e.preventDefault()
        setHelp(openedPanel() === 'help' ? null : {})
      }
    }
    window.addEventListener('keydown', handleHelpKey)
    return () => window.removeEventListener('keydown', handleHelpKey)
  }, [setHelp])

  const openHelp = (returnTo) => setHelp({ returnTo })

  // The pages that share the menu entry of this one; a view of a page (?tab=) is one of them when it is named so
  const tabs = tabsOf(activePage, can)
  const pageTabs = tabs.length
    ? { label: t(titleKey(entryIdOf(activePage))), tabs, current: tabs.some((x) => x.id === view) ? view : activePage }
    : null

  const menu = { can, activeId: activePage || 'dashboard', work, onShowNodes: showNodes }

  const skipToPage = (e) => {
    e.preventDefault()
    ;(document.getElementById('main') || document.getElementById('shell-page'))?.focus()
  }

  return (
    <ShellBannersContext.Provider value={banners}>
    <DetachedProvider>
    <div className={rail ? 'shell-app menu-rail' : 'shell-app'}>
      <div className="atl atl-island">
        <a className="skip" href="#main" onClick={skipToPage}>{t('shell.skipToContent')}</a>
        {!phone && (
          <SideMenu {...menu} rail={rail} narrow={narrow} onToggle={toggleMenu} onOpenDrawer={() => setDrawerOpen(true)} />
        )}
        <TopBar
          can={can}
          onOpenMenu={phone ? () => setDrawerOpen(true) : undefined}
          onOpenSearch={openPalette}
          onOpenHelp={openHelp}
          hasHelp={hasHelp}
        />
        {/* The session expiry banner and the notification panel follow the bar, in the tab order too */}
        <div id={BANNER_SLOT} style={{ display: 'contents' }} />
        <div id={NOTIF_SLOT} style={{ display: 'contents' }} />
      </div>

      <div className="shell-main">
        <div className="shell-content">
          {claims === 0 && <div className="atl atl-island"><div className="stage shell-banners">{bannerNode}</div></div>}
          <div className="shell-page" id="shell-page" tabIndex={-1}>
            {/* A page whose code is still loading waits here, the bars on screen. One boundary per page:
                a navigation (a transition) then shows the wait and the link asked for at once */}
            <Suspense key={activePage} fallback={<div className="shell-page-wait" role="status" aria-label={t('common.loading')}><LoadingSpinner size="lg" /></div>}>
              <PageTabsContext.Provider value={pageTabs}><Outlet /></PageTabsContext.Provider>
              {/* Not while the session is checked: a guard then draws a wait, and the menu would load before the page */}
              {!loading && <PageReady onReady={prefetchMenu} />}
            </Suspense>
          </div>
        </div>
      </div>

      {drawerOpen && narrow && <MenuDrawer {...menu} onClose={closeDrawer} />}
      {showNodes && <NodesDialog open={nodesOpen} onClose={() => setNodesOpen(false)} ha={ha} />}
      {/* The detached windows, over the pages and kept across them */}
      <DetachedLayer />

      <CommandPalette
        open={commandPaletteOpen}
        onOpenChange={setPalette}
        can={can}
        onOpenHelp={hasHelp ? () => openHelp('shell-search') : undefined}
        guideHref={guideHref(helpPageKey)}
      />

      {/* The help of the page, the mockup's help dialog */}
      <HelpDialog
        open={!!help}
        onClose={() => setHelp(null)}
        pageKey={helpPageKey}
        returnTo={help?.returnTo}
      />

      {/* Optional what's-new window after an update (#308) */}
      <UpdatePopup />

      {/* Ko-fi support card, once per version for admins; the overview shows it in its own flow */}
      {!onOverview && <KofiSupportCard />}
    </div>
    </DetachedProvider>
    </ShellBannersContext.Provider>
  )
}
