/**
 * Single description of every console module: the router, the side menu, the command palette, the
 * tabs of a page and its title read it. Pure data and helpers; pages are bound in ./pages.js so
 * this file never loads them.
 *
 * guard: 'auth' (signed in) | 'admin' (wildcard permission) | { permission, scoped? }. `scoped`: the server
 *   filters the module by CA, so the permission held on some CAs only opens it (#464).
 * group: its group of the side menu and of the guide, and its family (tint); null outside any menu.
 * menu: 'top' when the side menu draws it above the groups, not in its own.
 * labelKey: its name, the only one: in the side menu, at the head of its page, in the browser's tab, the palette and the help.
 * formerKey: a longer or former name the palette still finds it by.
 * tabOf: module drawn as a tab of that one: no entry of its own in the menu, still searched and guided.
 * tabKey: its label in the row of tabs, when it is not labelKey; tabs: the views of the page itself drawn
 *   as tabs there, [?tab= value, label key].
 * paths: extra routes of the module (detail routes, aliases).
 * palette.views: the views of a page past its first one, [?tab= value, label key], searched under these names.
 */
export const GROUPS = [
  { id: 'pki', labelKey: 'common.navPki' },
  { id: 'protocols', labelKey: 'common.navProtocols' },
  { id: 'ssh', labelKey: 'common.navSsh' },
  { id: 'governance', labelKey: 'common.navGovernance' },
  { id: 'admin', labelKey: 'common.navAdmin' },
]

// The palette's hint of the pages outside any menu
const NAV = 'commands.categories.navigation'

// Menu order within each group, and the order of a page's tabs, is the order of this list
const RAW_MODULES = [
  { id: 'dashboard', path: '/', paths: ['/dashboard'], labelKey: 'shell.bar.dashboard', formerKey: 'common.dashboard', group: null, menu: 'top', guard: 'auth' },
  { id: 'approvals', path: '/approvals', labelKey: 'common.approvals', group: 'governance', menu: 'top', guard: { permission: 'read:approvals', scoped: true } },
  { id: 'keyRecovery', path: '/key-recovery', labelKey: 'common.keyRecovery', group: 'governance', tabOf: 'approvals', guard: { permission: 'read:key_recovery', scoped: true } },
  { id: 'certificates', path: '/certificates', paths: ['/certificates/:id'], labelKey: 'shell.bar.certificates', formerKey: 'common.certificates', group: 'pki', guard: 'auth' },
  { id: 'user-certificates', path: '/user-certificates', labelKey: 'userCertificates.title', group: 'pki', tabOf: 'certificates', guard: { permission: 'read:user_certificates' } },
  { id: 'cas', path: '/cas', paths: ['/cas/:id'], labelKey: 'shell.bar.cas', formerKey: 'common.cas', group: 'pki', guard: 'auth' },
  { id: 'csrs', path: '/csrs', labelKey: 'shell.moduleLabel.csrs', formerKey: 'common.csrs', group: 'pki', guard: 'auth' },
  { id: 'templates', path: '/templates', labelKey: 'common.templates', group: 'pki', guard: 'auth' },
  { id: 'truststore', path: '/truststore', paths: ['/truststore/:id'], labelKey: 'shell.moduleLabel.truststore', formerKey: 'common.trustStore', group: 'pki', guard: { permission: 'read:truststore' } },
  { id: 'crl-ocsp', path: '/crl-ocsp', labelKey: 'shell.moduleLabel.crlOcsp', formerKey: 'common.crlOcsp', group: 'pki', guard: { permission: 'read:crl' } },
  { id: 'discovery', path: '/discovery', labelKey: 'shell.moduleLabel.discovery', formerKey: 'common.discovery', group: 'pki', guard: { permission: 'read:certificates' } },
  { id: 'acme', path: '/acme', labelKey: 'common.acmeServer', group: 'protocols', guard: { permission: 'read:acme' },
    palette: { views: [
      ['localorders', 'acme.views.localorders'], ['localdomains', 'acme.views.localdomains'], ['eab', 'acme.views.eab'], ['devices', 'acme.views.devices'],
      ['history', 'common.certificates'], ['config', 'common.settings'],
    ] } },
  { id: 'acme-client', path: '/acme-client', labelKey: 'common.acmeClient', group: 'protocols', guard: { permission: 'read:acme' },
    palette: { views: [
      ['accounts', 'acme.clientAccounts'], ['dns', 'acme.views.dns'], ['domains', 'acme.views.localdomains'], ['proxy', 'acme.acmeProxy'],
      ['history', 'common.certificates'], ['config', 'common.settings'],
    ] } },
  { id: 'scep', path: '/scep-config', labelKey: 'common.scep', group: 'protocols', guard: { permission: 'read:scep' },
    palette: { views: [['requests', 'scep.requests'], ['intune', 'scep.intuneApps'], ['config', 'common.settings']] } },
  { id: 'est', path: '/est-config', labelKey: 'common.est', group: 'protocols', guard: { permission: 'read:est' },
    palette: { views: [['config', 'common.settings']] } },
  { id: 'windows', path: '/windows', labelKey: 'common.windows', group: 'protocols', guard: 'admin',
    palette: { views: [['adConnector', 'settings.tabs.adConnector'], ['microsoftCA', 'settings.tabs.microsoftCA']] } },
  { id: 'deployment', path: '/deployment', labelKey: 'settings.tabs.deploy', group: 'protocols', guard: 'admin',
    palette: { views: [['history', 'deploy.history.title'], ['renewal', 'settings.autoRenewal']] } },
  { id: 'tsa', path: '/tsa-config', labelKey: 'shell.moduleLabel.tsa', formerKey: 'common.tsa', group: 'protocols', guard: { permission: 'read:settings' },
    palette: { views: [['config', 'common.settings']] } },
  { id: 'code-signing', path: '/code-signing', labelKey: 'common.codeSigning', group: 'protocols', guard: { permission: 'read:code_signing' },
    palette: { views: [['signatures', 'codeSigning.signatures']] } },
  { id: 'ssh-cas', path: '/ssh/cas', labelKey: 'common.navSsh', formerKey: 'common.sshCas', tabKey: 'shell.bar.cas', group: 'ssh', guard: { permission: 'read:ssh_cas' } },
  { id: 'ssh-certificates', path: '/ssh/certificates', labelKey: 'common.sshCertificates', tabKey: 'shell.bar.certificates', group: 'ssh', tabOf: 'ssh-cas', guard: { permission: 'read:ssh' } },
  { id: 'ssh-hosts', path: '/ssh/hosts', labelKey: 'common.sshHosts', tabKey: 'shell.moduleLabel.sshHosts', group: 'ssh', tabOf: 'ssh-cas', guard: { permission: 'read:ssh' } },
  { id: 'policies', path: '/policies', labelKey: 'common.policies', group: 'governance', guard: { permission: 'read:policies' } },
  { id: 'reports', path: '/reports', labelKey: 'common.reports', group: 'governance', guard: { permission: 'read:audit' } },
  { id: 'audit', path: '/audit', labelKey: 'shell.bar.activity', formerKey: 'common.audit', tabKey: 'audit.tabAudit', group: 'governance', guard: { permission: 'read:audit' } },
  { id: 'logs', path: '/logs', labelKey: 'common.systemLogs', tabKey: 'logs.title', group: 'governance', tabOf: 'audit', guard: 'admin' },
  { id: 'users', path: '/users', labelKey: 'shell.moduleLabel.users', formerKey: 'common.users', tabKey: 'common.users', tabs: [['groups', 'common.groups']], group: 'admin', guard: 'admin' },
  { id: 'rbac', path: '/rbac', labelKey: 'common.rbac', group: 'admin', tabOf: 'users', guard: 'admin' },
  { id: 'hsm', path: '/hsm', labelKey: 'shell.moduleLabel.hsm', formerKey: 'common.hsm', group: 'admin', guard: { permission: 'read:hsm' } },
  { id: 'operations', path: '/operations', labelKey: 'shell.moduleLabel.operations', formerKey: 'common.operations', group: 'admin', guard: 'admin' },
  { id: 'settings', path: '/settings', labelKey: 'common.settings', group: 'admin', guard: 'admin' },
  { id: 'tools', path: '/tools', labelKey: 'shell.moduleLabel.tools', formerKey: 'common.tools', group: 'admin', guard: 'auth' },
  { id: 'account', path: '/account', labelKey: 'common.account', group: null, guard: 'auth' },
]

export const MODULES = RAW_MODULES.map(m => ({ paths: [], ...m }))

// Legacy URLs still answered; `palette` lists the ones the command palette offers, under `labelKey`
export const REDIRECTS = [
  { from: '/import', to: '/operations' },
  { from: '/groups', to: '/users?tab=groups',
    palette: { id: 'groups', path: '/users?tab=groups', labelKey: 'common.groups' } },
  { from: '/sso', to: '/settings?tab=sso',
    palette: { id: 'sso', path: '/sso', labelKey: 'settings.tabs.sso' } },
  { from: '/security', to: '/settings?tab=security' },
]

// Palette actions: the page opens the form its `?action=` names (M:1437 Émettre opens the issue form)
const PALETTE_ACTIONS = [
  { id: 'new-cert', labelKey: 'commands.actions.newCertificate', moduleId: 'certificates', action: 'new', query: 'action=create', guard: { permission: 'write:certificates', scoped: true } },
  // The PKI assistant first, guarded as the page's button (write:cas and read:settings), found by the form's words too; the full form after it
  { id: 'setup-pki', labelKey: 'cas.pkiWizard.open', matchKeys: ['commands.actions.newCA'], moduleId: 'cas', action: 'new', query: 'action=setup-pki', guard: { permission: 'write:cas', all: ['read:settings'] } },
  { id: 'new-ca', labelKey: 'commands.actions.newCA', moduleId: 'cas', action: 'new', query: 'action=create', guard: { permission: 'write:cas' } },
  { id: 'upload-csr', labelKey: 'commands.actions.uploadCSR', moduleId: 'csrs', action: 'upload', query: 'action=upload', guard: { permission: 'write:csrs', scoped: true } },
]
const ACTION_CATEGORY = 'commands.categories.actions'

/** `can` is { isAdmin(), hasPermission(p), canAny?(p) }; omitted, everything is visible. */
export function isVisible(mod, can) {
  if (!can) return true
  const { guard } = mod
  if (guard === 'admin') return !!can.isAdmin()
  // `all`: permissions also needed, each held on every CA
  if (guard && guard.permission) return !!(can.isAdmin() || (holds(can, guard) && (guard.all || []).every(p => can.hasPermission(p))))
  return guard === 'auth'
}

/** The guard's permission held: on every CA, or on some CA when the guard is scoped. */
export function holds(can, guard) {
  if (guard.scoped && can.canAny) return can.canAny(guard.permission)
  return can.hasPermission(guard.permission)
}

export function visibleModules(can) {
  return MODULES.filter(m => isVisible(m, can))
}

/** The title of the page `id`: the label of its module, or that of the view shown when the row of tabs names it (`tabs`). */
export function titleKey(id, view) {
  const mod = moduleById(id)
  return mod?.tabs?.find(([v]) => v === view)?.[1] || mod?.labelKey
}

/** The module and its tabs, the first of them the page itself. */
const familyOfTabs = (mod, modules) => [mod, ...modules.filter(m => m.tabOf === mod.id)]

/**
 * The side menu `can` sees: { top, groups }, each entry { id, module, labelKey, path }. An entry stands for
 * its page and the tabs of that page: it leads to the first one the account may open, takes the name of the only
 * one it may open, and is absent when there is none.
 */
export function menuOf(can, modules = MODULES) {
  const entries = modules.filter(m => !m.tabOf).flatMap(module => {
    const open = familyOfTabs(module, modules).filter(m => isVisible(m, can))
    return open.length ? [{ id: module.id, module, path: open[0].path, labelKey: (open.length > 1 ? module : open[0]).labelKey }] : []
  })
  const placed = (place) => entries.filter(e => (e.module.menu || e.module.group) === place)
  return {
    top: placed('top'),
    groups: GROUPS.map(g => ({ ...g, entries: placed(g.id) })).filter(g => g.entries.length > 0),
  }
}

/** The entry of the side menu a page belongs to: its own id, or the module it is a tab of. */
export const entryIdOf = (id) => moduleById(id)?.tabOf || id

/** The row of tabs of the page `id` as `can` sees it, [{ id, labelKey, to }]; none when it would hold a single tab. */
export function tabsOf(id, can, modules = MODULES) {
  const page = modules.find(m => m.id === id)
  const parent = page?.tabOf ? modules.find(m => m.id === page.tabOf) : page
  if (!parent) return []
  const tabs = familyOfTabs(parent, modules).filter(m => isVisible(m, can)).flatMap(m => [
    { id: m.id, labelKey: m.tabKey || m.labelKey, to: m.path },
    ...(m.tabs || []).map(([view, labelKey]) => ({ id: view, labelKey, to: `${m.path}?tab=${view}` })),
  ])
  return tabs.length > 1 ? tabs : []
}

// The mockup's icon names (components/atelier/icons.js) for the shell: its own where the mockup has the module,
// the nearest of its set otherwise. A module missing here draws the certificate, as the mockup's icon() does.
const GLYPHS = {
  dashboard: 'grid', certificates: 'cert', cas: 'shield', audit: 'activity',
  csrs: 'file', templates: 'template', truststore: 'anchor', 'user-certificates': 'cert', tools: 'command',
  acme: 'refresh', 'acme-client': 'cert', scep: 'globe', est: 'plug', windows: 'monitor', deployment: 'send', tsa: 'stamp', 'code-signing': 'code', 'crl-ocsp': 'crl',
  policies: 'policy', approvals: 'approve', keyRecovery: 'key', reports: 'chart', discovery: 'radar',
  'ssh-cas': 'terminal', 'ssh-certificates': 'terminal', 'ssh-hosts': 'terminal', operations: 'upload', users: 'users', rbac: 'lock',
  hsm: 'chip', logs: 'rows', settings: 'settings', account: 'users',
}
export const glyphOf = (mod) => GLYPHS[mod?.id] || 'cert'

// The family of a module, its console group: Aurore tints its icon by it (data-family); none outside the groups
export const familyOf = (mod) => mod?.group || undefined

export function moduleById(id) {
  return MODULES.find(m => m.id === id)
}

const patternRegex = (p) => new RegExp('^' + p.replace(/:[^/]+/g, '[^/]+') + '$')

// Routes outside the modules a sign-in may come back to: the guide and its chapters
const OTHER_PATHS = ['/guide', '/guide/:chapter']

/** True when `pathname` is exactly a module path, a detail route of one, the guide, or a legacy redirect source. */
export function isKnownPath(pathname) {
  const clean = pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname
  if (REDIRECTS.some(r => r.from === clean)) return true
  if (OTHER_PATHS.some(p => patternRegex(p).test(clean))) return true
  return MODULES.some(m => [m.path, ...m.paths].some(p => patternRegex(p).test(clean)))
}

/** Module owning `pathname`: exact path or detail route first, else longest parent path. */
export function moduleForPath(pathname) {
  const clean = pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname
  for (const m of MODULES) {
    if ([m.path, ...m.paths].some(p => patternRegex(p).test(clean))) return m
  }
  return MODULES
    .filter(m => m.path !== '/' && clean.startsWith(m.path + '/'))
    .sort((a, b) => b.path.length - a.path.length)[0] || null
}

const groupLabelKey = (id) => GROUPS.find(g => g.id === id)?.labelKey || NAV

/**
 * Command palette entries, in display order; with `can`, only what the account may open (as isVisible).
 * The menu's entries first, in its order and under its names, their group as the hint (and their former
 * names still found); then the pages drawn as tabs and those outside the menu, then the actions.
 */
export function paletteCommands(can) {
  const entry = (m, labelKey, path) => ({
    id: m.id, labelKey, path, categoryKey: m.menu ? NAV : groupLabelKey(m.group),
    ...((m.formerKey || m.labelKey) !== labelKey && { matchKeys: [m.formerKey || m.labelKey] }),
  })
  const { top, groups } = menuOf(can)
  const entries = [...top, ...groups.flatMap(g => g.entries)].map(e => entry(e.module, e.labelKey, e.path))
  const named = new Set(entries.map(e => e.labelKey))
  entries.push(...MODULES.filter(m => (m.tabOf || !(m.group || m.menu)) && isVisible(m, can) && !named.has(m.labelKey))
    .map(m => entry(m, m.labelKey, m.path)))
  for (const { to, palette } of REDIRECTS) {
    const target = moduleForPath(to.split('?')[0])
    // An alias is guarded as the page it leads to, and hinted by its group
    if (palette && isVisible(target, can)) entries.push({ ...palette, categoryKey: groupLabelKey(target.group) })
  }
  const actions = PALETTE_ACTIONS.filter(a => isVisible(moduleById(a.moduleId), can) && isVisible(a, can)).map(a => ({
    id: a.id, labelKey: a.labelKey, path: `${moduleById(a.moduleId).path}?${a.query}`, action: a.action, categoryKey: ACTION_CATEGORY,
    ...(a.matchKeys && { matchKeys: a.matchKeys }),
  }))
  return [...entries, ...actions]
}

/**
 * The views of the pages that hold several (palette.views), each at its ?tab= address, offered by the
 * palette on a search only: named « page: view » (pageKey, commands.viewOf), its menu group as the hint.
 */
export function paletteViews(can) {
  return MODULES.filter(m => m.palette?.views && isVisible(m, can)).flatMap(m => m.palette.views.map(([tab, labelKey]) => ({
    id: `${m.id}-${tab}`, labelKey, pageKey: m.labelKey, path: `${m.path}?tab=${tab}`, categoryKey: groupLabelKey(m.group),
  })))
}
