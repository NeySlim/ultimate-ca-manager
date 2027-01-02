import { describe, it, expect, vi } from 'vitest'
import { readFileSync, readdirSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { render, screen, cleanup } from '@testing-library/react'
import { MemoryRouter, createRoutesFromChildren, useLocation } from 'react-router'

const auth = vi.hoisted(() => ({ value: {} }))
vi.mock('../../contexts', () => ({
  useAuth: () => auth.value,
  AuthProvider: ({ children }) => children,
  ThemeProvider: ({ children }) => children,
  NotificationProvider: ({ children }) => children,
  MobileProvider: ({ children }) => children,
  InspectorProvider: ({ children }) => children,
}))
// usePermission reads the session from AuthContext itself
vi.mock('../../contexts/AuthContext', async () => ({
  ...(await vi.importActual('../../contexts/AuthContext')),
  useAuth: () => auth.value,
}))
vi.mock('../../hooks/useWebSocket', () => ({ WebSocketProvider: ({ children }) => children }))
vi.mock('../../components', async () => {
  const { Outlet } = await vi.importActual('react-router')
  return {
    AppShell: () => <Outlet />,
    ErrorBoundary: ({ children }) => children,
    LoadingSpinner: () => null,
    SessionWarning: () => null,
    ForcePasswordChange: () => null,
    ForceEnroll2FA: () => null,
    SafeModeOverlay: () => null,
  }
})

vi.mock('../../pages/OverviewPage', () => ({ default: () => <div>dashboard-page</div> }))
// Same keys as the real binding, each page a stub naming its module
vi.mock('../pages', async () => {
  const actual = await vi.importActual('../pages')
  const stubs = Object.fromEntries(Object.keys(actual.pages)
    .map(id => [id, () => <div data-testid="module-page">{id}</div>]))
  return { ...actual, pages: stubs }
})

import { AppRoutes, moduleRoutes, guarded } from '../../App'
import { Routes, Route } from 'react-router'
import { pages } from '../pages'
import {
  MODULES, GROUPS, REDIRECTS, visibleModules, menuOf, tabsOf, entryIdOf,
  moduleForPath, paletteCommands, paletteViews, isVisible, glyphOf,
} from '../registry'
import { PERMISSION_RESOURCES } from '../../lib/rbacPermissions'
import { PATHS } from '../../components/atelier/icons'

const here = dirname(fileURLToPath(import.meta.url))
const localesDir = join(here, '../../i18n/locales')
const locales = Object.fromEntries(
  readdirSync(localesDir).filter(f => f.endsWith('.json'))
    .map(f => [f, JSON.parse(readFileSync(join(localesDir, f), 'utf8'))]))
const lookup = (obj, key) => key.split('.').reduce((o, k) => (o == null ? o : o[k]), obj)

const allPaths = MODULES.flatMap(m => [m.path, ...m.paths])
const adminCan = { isAdmin: () => true, hasPermission: () => true }
const makeCan = (permissions) => ({
  isAdmin: () => permissions.includes('*'),
  hasPermission: (p) => permissions.includes('*') || permissions.includes(p),
})
const flatPaths = (routes) => routes.flatMap(r => [r.path, ...flatPaths(r.children || [])]).filter(Boolean)

describe('registry and router agree (a)', () => {
  it('the routes the router builds are exactly the registry paths and redirects', () => {
    const built = flatPaths(createRoutesFromChildren(moduleRoutes()))
    expect([...built].sort()).toEqual([...allPaths, ...REDIRECTS.map(r => r.from)].sort())
  })

  it('every module has a page and every page a module', () => {
    expect(Object.keys(pages).sort()).toEqual(MODULES.map(m => m.id).sort())
  })

  it('a module route denies what its guard denies, in the rendered tree', async () => {
    const Where = () => <div data-testid="where">{useLocation().pathname}</div>
    for (const m of MODULES.filter(x => x.guard === 'admin' || x.guard.permission)) {
      auth.value = { isAuthenticated: true, loading: false, sessionChecked: true, permissions: ['read:other'] }
      const { unmount } = render(<MemoryRouter initialEntries={[m.path]}><AppRoutes /><Where /></MemoryRouter>)
      expect(await screen.findByTestId('forbidden-page'), m.id).toBeTruthy()
      expect(screen.queryByTestId('module-page'), m.id).toBeNull()
      unmount()
    }
  })

  it('an auth module route admits a signed-in user without permissions, in the rendered tree', async () => {
    const Where = () => <div data-testid="where">{useLocation().pathname}</div>
    const authModules = MODULES.filter(x => x.guard === 'auth')
    expect(authModules.length).toBeGreaterThan(0)
    for (const m of authModules) {
      for (const p of [m.path, ...m.paths]) {
        const path = p.replace(/:[^/]+/g, '7')
        auth.value = { isAuthenticated: true, loading: false, sessionChecked: true, permissions: ['read:other'] }
        const { unmount } = render(<MemoryRouter initialEntries={[path]}><AppRoutes /><Where /></MemoryRouter>)
        expect((await screen.findByTestId('module-page')).textContent, path).toBe(m.id)
        expect(screen.getByTestId('where').textContent, path).toBe(path)
        unmount()
      }
    }
  })
})

// Guards of every route as the router declared them before the registry: 'auth', 'admin' or a permission
const BASE_GUARDS = {
  '/': 'auth', '/dashboard': 'auth', '/certificates': 'auth', '/certificates/:id': 'auth',
  '/user-certificates': 'read:user_certificates', '/cas': 'auth', '/cas/:id': 'auth', '/csrs': 'auth',
  '/templates': 'auth', '/users': 'admin', '/acme': 'read:acme', '/acme-client': 'read:acme', '/scep-config': 'read:scep',
  '/est-config': 'read:est', '/tsa-config': 'read:settings', '/settings': 'admin', '/audit': 'read:audit',
  '/logs': 'admin', '/operations': 'admin', '/tools': 'auth', '/account': 'auth', '/crl-ocsp': 'read:crl',
  '/truststore': 'read:truststore', '/truststore/:id': 'read:truststore', '/rbac': 'admin',
  '/hsm': 'read:hsm', '/policies': 'read:policies', '/approvals': 'read:approvals',
  '/key-recovery': 'read:key_recovery', '/reports': 'read:audit', '/discovery': 'read:certificates',
  '/ssh/cas': 'read:ssh_cas', '/ssh/certificates': 'read:ssh', '/ssh/hosts': 'read:ssh',
  // Sections of the settings before: their guard came with them
  '/windows': 'admin', '/deployment': 'admin',
  // Pages added since
  '/code-signing': 'read:code_signing',
}
const BASE_REDIRECTS = {
  '/import': '/operations', '/groups': '/users?tab=groups', '/sso': '/settings?tab=sso',
  '/security': '/settings?tab=security',
}
const guardOf = (g) => (typeof g === 'string' ? g : g.permission)

describe('guards are those of the router before the registry', () => {
  it('every path carries the same guard', () => {
    const now = {}
    for (const m of MODULES) for (const p of [m.path, ...m.paths]) now[p] = guardOf(m.guard)
    expect(now).toEqual(BASE_GUARDS)
  })

  it('the legacy redirects lead to the same targets', () => {
    expect(Object.fromEntries(REDIRECTS.map(r => [r.from, r.to]))).toEqual(BASE_REDIRECTS)
  })

  const Where = () => <div data-testid="where">{useLocation().pathname}</div>
  const at = (guard, perms, signedIn = true) => {
    auth.value = { isAuthenticated: signedIn, loading: false, sessionChecked: true, permissions: perms }
    return render(
      <MemoryRouter initialEntries={['/p']}>
        <Routes>
          <Route path="/p" element={guarded(guard, <div data-testid="page">page</div>)} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>)
  }

  it.each([['auth'], ['admin'], [{ permission: 'read:cas' }]])('guarded(%j) sends a signed-out user to /login', (g) => {
    at(g, [], false)
    expect(screen.getByTestId('where').textContent).toBe('/login')
  })

  it('auth admits any signed-in user', () => {
    at('auth', [])
    expect(screen.getByTestId('page')).toBeTruthy()
  })

  const denied = () => {
    expect(screen.getByTestId('forbidden-page')).toBeTruthy()
    expect(screen.queryByTestId('page')).toBeNull()
  }

  it('admin admits the wildcard only', () => {
    at('admin', ['read:settings'])
    denied()
    cleanup()
    at('admin', ['*'])
    expect(screen.getByTestId('page')).toBeTruthy()
  })

  it('a permission module admits that permission, the wildcard, and no other', () => {
    at({ permission: 'read:hsm' }, ['read:audit'])
    denied()
    cleanup()
    at({ permission: 'read:hsm' }, ['read:hsm'])
    expect(screen.getByTestId('page')).toBeTruthy()
    cleanup()
    at({ permission: 'read:hsm' }, ['*'])
    expect(screen.getByTestId('page')).toBeTruthy()
  })

  it('a permission module follows hasPermission: category wildcard and write:cas open read:cas (#504)', () => {
    for (const perms of [['read:*'], ['write:cas']]) {
      at({ permission: 'read:cas' }, perms)
      expect(screen.getByTestId('page')).toBeTruthy()
      cleanup()
    }
    at({ permission: 'read:cas' }, [])
    denied()
  })
})

describe('registry shape (b)', () => {
  it('ids and paths are unique', () => {
    const ids = MODULES.map(m => m.id)
    expect(new Set(ids).size).toBe(ids.length)
    expect(new Set(allPaths).size).toBe(allPaths.length)
    const all = [...allPaths, ...REDIRECTS.map(r => r.from)]
    expect(new Set(all).size).toBe(all.length)
  })

  it('imports no page', () => {
    const src = readFileSync(join(here, '../registry.js'), 'utf8')
    // static, side-effect and dynamic imports, either quote
    const specifiers = [...src.matchAll(/(?:^|[\s;}])(?:from\s*|import\s*\(?\s*)['"]([^'"]+)['"]/gm)].map(m => m[1])
    expect(specifiers).toEqual([])
  })

  it('every guard is auth, admin or a permission; any other is refused, not opened', () => {
    for (const m of MODULES) {
      const ok = m.guard === 'auth' || m.guard === 'admin' || typeof m.guard?.permission === 'string'
      expect(ok, m.id).toBe(true)
    }
    expect(() => guarded('admn', null)).toThrow(/unknown guard/)
    expect(() => guarded({ permisson: 'read:x' }, null)).toThrow(/unknown guard/)
    const can = { isAdmin: () => false, hasPermission: () => true }
    expect(isVisible({ guard: 'admn' }, can)).toBe(false)
  })

  it('every group reference names a declared group', () => {
    for (const m of MODULES) {
      if (m.group) expect(GROUPS.map(g => g.id), m.id).toContain(m.group)
    }
  })
})

describe('module icons', () => {
  it('every module draws an icon of the set, and no two entries of a menu group the same', () => {
    for (const m of MODULES) expect(PATHS[glyphOf(m)], m.id).toBeTruthy()
    for (const g of menuOf().groups) {
      const drawnIcons = g.entries.map(e => glyphOf(e.module))
      expect(new Set(drawnIcons).size, g.id).toBe(drawnIcons.length)
    }
  })
})

describe('labels (c)', () => {
  const keys = [
    ...MODULES.flatMap(m => [m.labelKey, m.formerKey, m.tabKey, ...(m.tabs || []).map(([, k]) => k)]),
    ...GROUPS.map(g => g.labelKey),
    ...paletteCommands().flatMap(c => [c.labelKey, c.categoryKey]),
    ...paletteViews().flatMap(c => [c.labelKey, c.pageKey, c.categoryKey]), 'commands.viewOf',
  ].filter(Boolean)

  it('every key exists in the ten locales', () => {
    expect(Object.keys(locales)).toHaveLength(10)
    for (const [file, json] of Object.entries(locales)) {
      for (const key of keys) expect(typeof lookup(json, key), `${file}: ${key}`).toBe('string')
    }
  })
})

describe('permissions (d)', () => {
  it('every permission cited is a known resource with a known action', () => {
    for (const m of MODULES) {
      if (!m.guard.permission) continue
      const [action, resource] = m.guard.permission.split(':')
      expect(['read', 'write', 'delete'], m.id).toContain(action)
      expect(PERMISSION_RESOURCES, m.id).toContain(resource)
    }
  })
})

describe('visibility (e)', () => {
  it('hides admin modules and permission modules the user lacks', () => {
    const ids = visibleModules(makeCan(['read:cas'])).map(m => m.id)
    expect(ids).not.toContain('users')
    expect(ids).not.toContain('settings')
    expect(ids).not.toContain('acme')
    expect(ids).toContain('cas')
    expect(ids).toContain('dashboard')
  })

  it('shows a permission module once granted, an admin sees all', () => {
    expect(visibleModules(makeCan(['read:acme'])).map(m => m.id)).toContain('acme')
    expect(visibleModules(adminCan)).toHaveLength(MODULES.length)
  })

  const drawn = (can, modules) => {
    const { top, groups } = menuOf(can, modules)
    return { top: top.map(e => e.id), ...Object.fromEntries(groups.map(g => [g.id, g.entries.map(e => e.id)])) }
  }

  it('the side menu follows the plan: its groups, their entries and their order', () => {
    expect(drawn(adminCan)).toEqual({
      top: ['dashboard', 'approvals'],
      pki: ['certificates', 'cas', 'csrs', 'templates', 'truststore', 'crl-ocsp', 'discovery'],
      protocols: ['acme', 'acme-client', 'scep', 'est', 'windows', 'deployment', 'tsa', 'code-signing'],
      ssh: ['ssh-cas'],
      governance: ['policies', 'reports', 'audit'],
      admin: ['users', 'hsm', 'operations', 'settings', 'tools'],
    })
    expect(Object.keys(drawn(adminCan))).toEqual(['top', 'pki', 'protocols', 'ssh', 'governance', 'admin'])
  })

  it('takes a new module as soon as the registry holds it, at its place', () => {
    const at = MODULES.findIndex(m => m.id === 'tsa')
    const extra = { id: 'cmp', path: '/cmp', paths: [], labelKey: 'cmp', group: 'protocols', guard: { permission: 'read:settings' } }
    const modules = [...MODULES.slice(0, at), extra, ...MODULES.slice(at)]
    expect(drawn(adminCan, modules).protocols).toEqual(['acme', 'acme-client', 'scep', 'est', 'windows', 'deployment', 'cmp', 'tsa', 'code-signing'])
    expect(drawn(makeCan(['read:acme', 'read:settings']), modules).protocols).toEqual(['acme', 'acme-client', 'cmp', 'tsa'])
    expect(drawn(makeCan(['read:acme']), modules).protocols).toEqual(['acme', 'acme-client'])
  })

  it('an entry leads to the first of its pages the account may open, and is absent without any', () => {
    const entry = (perms, id) => {
      const { top, groups } = menuOf(makeCan(perms))
      return [...top, ...groups.flatMap(g => g.entries)].find(e => e.id === id)
    }
    expect(entry(['read:ssh', 'read:ssh_cas'], 'ssh-cas')).toMatchObject({ path: '/ssh/cas', labelKey: 'common.navSsh' })
    // Two of the three SSH pages: still the SSH entry, on the first it may open
    expect(entry(['read:ssh'], 'ssh-cas')).toMatchObject({ path: '/ssh/certificates', labelKey: 'common.navSsh' })
    expect(entry(['read:crl'], 'ssh-cas')).toBeUndefined()
    // One page only: the entry takes its name
    expect(entry(['read:key_recovery'], 'approvals')).toMatchObject({ path: '/key-recovery', labelKey: 'common.keyRecovery' })
    expect(entry(['read:approvals'], 'approvals')).toMatchObject({ path: '/approvals', labelKey: 'common.approvals' })
    expect(menuOf(makeCan([])).groups.map(g => g.id)).toEqual(['pki', 'admin'])
  })

  it('the pages drawn as tabs of one entry, each at its own address, as the account may open them', () => {
    const row = (id, can = adminCan) => tabsOf(id, can).map(x => x.to)
    expect(row('ssh-hosts')).toEqual(['/ssh/cas', '/ssh/certificates', '/ssh/hosts'])
    expect(row('users')).toEqual(['/users', '/users?tab=groups', '/rbac'])
    expect(row('rbac')).toEqual(row('users'))
    expect(row('keyRecovery')).toEqual(['/approvals', '/key-recovery'])
    expect(row('certificates')).toEqual(['/certificates', '/user-certificates'])
    expect(row('logs')).toEqual(['/audit', '/logs'])
    // A single tab is no row, and an unknown page has none
    expect(row('audit', makeCan(['read:audit']))).toEqual([])
    expect(row('templates')).toEqual([])
    expect(row('nowhere')).toEqual([])
    expect(['logs', 'ssh-hosts', 'cas', 'nowhere'].map(entryIdOf)).toEqual(['audit', 'ssh-cas', 'cas', 'nowhere'])
  })

  const menuIds = (perms) => {
    const can = makeCan(perms)
    const { top, groups } = menuOf(can)
    return [...top, ...groups.flatMap(g => g.entries)]
      .flatMap(e => [e.module, ...MODULES.filter(m => m.tabOf === e.id)].filter(m => isVisible(m, can)).map(m => m.id))
      .filter(id => id !== 'dashboard').sort()
  }
  const operator = ['read:certificates', 'read:user_certificates', 'read:cas', 'read:csrs', 'read:templates',
    'read:truststore', 'read:crl', 'read:acme', 'read:scep', 'read:est', 'read:hsm', 'read:ssh', 'read:ssh_cas',
    'read:policies', 'read:approvals', 'read:key_recovery', 'read:audit', 'read:settings', 'read:groups']
  const auditor = ['read:certificates', 'read:cas', 'read:csrs', 'read:templates', 'read:truststore', 'read:crl',
    'read:acme', 'read:scep', 'read:est', 'read:hsm', 'read:ssh', 'read:ssh_cas', 'read:policies', 'read:approvals', 'read:audit', 'read:code_signing']
  const viewer = ['read:certificates', 'read:cas', 'read:csrs', 'read:templates', 'read:truststore', 'read:ssh', 'read:ssh_cas']

  // What the old sidebar listed per role, plus the entries it reached from elsewhere
  // (settings from its bottom link, user certificates from no entry at all)
  it.each([
    ['admin', ['*'], ['certificates', 'cas', 'csrs', 'templates', 'ssh-cas', 'ssh-certificates', 'ssh-hosts', 'acme', 'acme-client', 'scep', 'est', 'windows', 'deployment', 'tsa', 'code-signing', 'crl-ocsp', 'truststore', 'operations', 'tools', 'policies', 'approvals', 'keyRecovery', 'reports', 'discovery', 'users', 'rbac', 'hsm', 'audit', 'logs', 'user-certificates', 'settings']],
    ['operator', operator, ['certificates', 'cas', 'csrs', 'templates', 'ssh-cas', 'ssh-certificates', 'ssh-hosts', 'acme', 'acme-client', 'scep', 'est', 'tsa', 'crl-ocsp', 'truststore', 'tools', 'policies', 'approvals', 'keyRecovery', 'reports', 'discovery', 'hsm', 'audit', 'user-certificates']],
    ['auditor', auditor, ['certificates', 'cas', 'csrs', 'templates', 'ssh-cas', 'ssh-certificates', 'ssh-hosts', 'acme', 'acme-client', 'scep', 'est', 'code-signing', 'crl-ocsp', 'truststore', 'tools', 'policies', 'approvals', 'reports', 'discovery', 'hsm', 'audit']],
    ['viewer', viewer, ['certificates', 'cas', 'csrs', 'templates', 'ssh-cas', 'ssh-certificates', 'ssh-hosts', 'truststore', 'tools', 'discovery']],
  ])('the side menu and its tabs reach what the old navigation gave %s', (_role, perms, expected) => {
    expect(menuIds(perms)).toEqual([...expected].sort())
  })
})

describe('redirects (f)', () => {
  it('every legacy redirect leads to an existing module route', () => {
    for (const r of REDIRECTS) {
      const target = r.to.split('?')[0]
      expect(moduleForPath(target)?.path, r.from).toBe(target)
    }
  })
})

describe('moduleForPath', () => {
  it('resolves exact, detail and alias routes', () => {
    expect(moduleForPath('/')?.id).toBe('dashboard')
    expect(moduleForPath('/dashboard')?.id).toBe('dashboard')
    expect(moduleForPath('/cas/42')?.id).toBe('cas')
    expect(moduleForPath('/ssh/cas/9')?.id).toBe('ssh-cas')
    expect(moduleForPath('/cas/')?.id).toBe('cas')
    expect(moduleForPath('/nowhere')).toBeNull()
  })
})

describe('palette', () => {
  it('offers the menu in its order, then the pages drawn as tabs, then the actions', () => {
    expect(paletteCommands().map(c => `${c.id} ${c.path}`)).toEqual([
      'dashboard /', 'approvals /approvals',
      'certificates /certificates', 'cas /cas', 'csrs /csrs', 'templates /templates', 'truststore /truststore', 'crl-ocsp /crl-ocsp', 'discovery /discovery',
      'acme /acme', 'acme-client /acme-client', 'scep /scep-config', 'est /est-config', 'windows /windows', 'deployment /deployment', 'tsa /tsa-config', 'code-signing /code-signing',
      'ssh-cas /ssh/cas',
      'policies /policies', 'reports /reports', 'audit /audit',
      'users /users', 'hsm /hsm', 'operations /operations', 'settings /settings', 'tools /tools',
      'keyRecovery /key-recovery', 'user-certificates /user-certificates', 'ssh-certificates /ssh/certificates', 'ssh-hosts /ssh/hosts',
      'logs /logs', 'rbac /rbac', 'account /account', 'groups /users?tab=groups', 'sso /sso',
      'new-cert /certificates?action=create', 'setup-pki /cas?action=setup-pki', 'new-ca /cas?action=create', 'upload-csr /csrs?action=upload',
    ])
  })

  it('names each page as the side menu does, its group as the hint, its former name still found', () => {
    const byId = Object.fromEntries(paletteCommands().map(c => [c.id, c]))
    const { top, groups } = menuOf()
    for (const e of top) expect([byId[e.id].labelKey, byId[e.id].categoryKey]).toEqual([e.labelKey, 'commands.categories.navigation'])
    for (const g of groups) for (const e of g.entries) expect([byId[e.id].labelKey, byId[e.id].categoryKey]).toEqual([e.labelKey, g.labelKey])
    expect(byId.operations.matchKeys).toEqual(['common.operations'])
    expect(byId.audit.matchKeys).toEqual(['common.audit'])
    expect(byId.templates.matchKeys).toBeUndefined()
    expect([byId.logs.labelKey, byId.logs.categoryKey]).toEqual(['common.systemLogs', 'common.navGovernance'])
    expect([byId.account.labelKey, byId.account.categoryKey]).toEqual(['common.account', 'commands.categories.navigation'])
    expect([byId.groups.labelKey, byId.groups.categoryKey]).toEqual(['common.groups', 'common.navAdmin'])
    expect([byId.sso.labelKey, byId.sso.categoryKey]).toEqual(['settings.tabs.sso', 'common.navAdmin'])
  })

  it('every page is in the palette, once under one name', () => {
    const listed = new Set(paletteCommands().map(c => c.path.split('?')[0]))
    for (const m of MODULES) expect(listed.has(m.path), m.id).toBe(true)
    const names = paletteCommands(makeCan(['read:key_recovery'])).map(c => c.labelKey)
    expect(names.filter(k => k === 'common.keyRecovery')).toHaveLength(1)
  })

  it('lists only the pages and actions the account may use, as the side menu does', () => {
    const ids = (can) => paletteCommands(can).map(c => c.id)
    const viewer = makeCan(['read:certificates', 'read:cas', 'read:csrs', 'read:templates', 'read:truststore'])
    expect(ids(viewer)).toEqual([
      'dashboard', 'certificates', 'cas', 'csrs', 'templates', 'truststore', 'discovery', 'tools', 'account',
    ])
    expect(ids(makeCan(['read:certificates', 'write:certificates', 'read:acme']))).toEqual(
      expect.arrayContaining(['acme', 'discovery', 'new-cert']))
    expect(ids(makeCan(['read:certificates', 'write:certificates']))).not.toContain('new-ca')
    expect(ids(makeCan(['read:csrs', 'write:csrs']))).toContain('upload-csr')
    // The PKI assistant takes read:settings beside write:cas (CAsPage canSetupPki), first of the two
    const withSettings = paletteCommands(makeCan(['read:cas', 'write:cas', 'read:settings']))
    expect(withSettings.filter(c => ['setup-pki', 'new-ca'].includes(c.id)).map(c => `${c.id} ${c.path} ${c.labelKey}`)).toEqual([
      'setup-pki /cas?action=setup-pki cas.pkiWizard.open', 'new-ca /cas?action=create commands.actions.newCA'])
    expect(ids(makeCan(['read:cas', 'write:cas']))).toContain('new-ca')
    expect(ids(makeCan(['read:cas', 'write:cas']))).not.toContain('setup-pki')
    expect(ids(makeCan(['read:cas', 'read:settings']))).not.toContain('setup-pki')
    // The admin-only pages and their aliases (groups, SSO) go with the admin guard
    expect(ids(makeCan(['read:certificates']))).not.toEqual(expect.arrayContaining(['logs']))
    expect(ids(makeCan(['read:certificates'])).some(id => ['groups', 'sso', 'logs', 'users'].includes(id))).toBe(false)
    expect(ids(adminCan)).toEqual(ids())
  })

  it('offers the views of the protocol pages, each at its ?tab= address, the page named, its menu group as the hint', () => {
    expect(paletteViews().map(c => c.path)).toEqual([
      '/acme?tab=localorders', '/acme?tab=localdomains', '/acme?tab=eab', '/acme?tab=devices', '/acme?tab=history', '/acme?tab=config',
      '/acme-client?tab=accounts', '/acme-client?tab=dns', '/acme-client?tab=domains', '/acme-client?tab=proxy', '/acme-client?tab=history', '/acme-client?tab=config',
      '/scep-config?tab=requests', '/scep-config?tab=intune', '/scep-config?tab=config',
      '/est-config?tab=config', '/windows?tab=adConnector', '/windows?tab=microsoftCA',
      '/deployment?tab=history', '/deployment?tab=renewal', '/tsa-config?tab=config', '/code-signing?tab=signatures',
    ])
    const dns = paletteViews().find(c => c.path === '/acme-client?tab=dns')
    expect(dns).toMatchObject({ labelKey: 'acme.views.dns', pageKey: 'common.acmeClient', categoryKey: 'common.navProtocols' })
    expect(new Set(paletteViews().map(c => c.id)).size).toBe(paletteViews().length)
    // The paths are not pages of their own: the palette's page list stays the mockup's
    expect(paletteCommands().some(c => c.path.includes('?tab=') && !c.path.startsWith('/users'))).toBe(false)
  })

  it('offers a view only to an account that may open its page', () => {
    const pagesOf = (can) => [...new Set(paletteViews(can).map(c => c.path.split('?')[0]))]
    expect(pagesOf(makeCan(['read:acme']))).toEqual(['/acme', '/acme-client'])
    expect(pagesOf(makeCan(['read:scep', 'read:est']))).toEqual(['/scep-config', '/est-config'])
    expect(pagesOf(makeCan(['read:certificates']))).toEqual([])
    expect(pagesOf(adminCan)).toEqual(['/acme', '/acme-client', '/scep-config', '/est-config', '/windows', '/deployment', '/tsa-config', '/code-signing'])
  })
})
