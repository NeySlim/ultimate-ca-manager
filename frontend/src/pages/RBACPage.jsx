/**
 * Roles: no screen of the mockup, drawn as its module list (the users module's frame): the roles
 * with System and Custom chips, then a role's dock, its overview and its permissions, in the group
 * dialog's grid, which a custom role edits as check boxes and a system role only reads. The creation form stays the
 * product's dialog.
 */
import { useState, useEffect, useMemo, useCallback, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Input, FormModal, Select } from '../components/atelier/Form'
import {
  Zone, ActionMenu, Icon, Btn, Pill, PageHead, Toolbar, SearchField, FilterChips, ListView, Dock, DockBody, Section, Facts,
  EmptyBlock, NoMatch, LoadError, LoadCause, PermissionGrid, ScopeCell, CaScopePicker, useClientList, useSortParam,
} from '../components/atelier'
import { useNotification } from '../contexts'
import { useModals, usePersistedState } from '../hooks'
import { useDockSelection } from '../components/atelier/useDockParam'
import { LeaveQuestion } from '../components/atelier/LeaveQuestion'
import { useLeaveGuard } from '../hooks/useLeaveGuard'
import { useSharedRun } from '../hooks/useSaveParts'
import { rolesService, casService } from '../services'
import { scopeState, withScopeState, sameSet, caLabel, includedBy, shownScopeState, limitedOf, withIncluded } from '../lib/caScope'
import {
  groupPermissions, normalizePermissions, ignoredPermissions, appliedPermissions, describePermissions,
} from '../lib/rbacPermissions'
import { askDeletion } from '../lib/confirmDeletion'
import { titleKey } from '../navigation/registry'

/** A resource's check box: checked when every action is, mixed when only some are. */
function CategoryBox({ label, all, some, disabled, onChange }) {
  const ref = useRef(null)
  useEffect(() => { if (ref.current) ref.current.indeterminate = some && !all }, [some, all])
  return <input ref={ref} type="checkbox" checked={all} disabled={disabled} onChange={onChange} aria-label={label} />
}

// Another role, or none, is another form
const leavesRole = (from, to) => (to.pathname ?? from.pathname) !== from.pathname
  || new URLSearchParams(from.search).get('item') !== new URLSearchParams(to.search).get('item')

const ROLE_SECTIONS = ['overview', 'permissions', 'scope']
// Named configuration: by name, kept in the address
const BY_NAME = { key: 'name', asc: true }
const SORT_KEYS = ['name', 'description', 'inherits', 'permissions', 'users', 'state']

// The roles the server seeds (their English names), keyed as the account list's role names
const SYSTEM_ROLES = { Administrator: 'admin', Operator: 'operator', Auditor: 'auditor', Viewer: 'viewer', 'No access': 'none' }
// The built-in roles a new role may inherit from, in the order offered; the server refuses the others (#516)
const PARENT_ROLES = ['operator', 'auditor', 'viewer']
const SYSTEM_ROLE_NAMES = { admin: 'users.admin', operator: 'common.operator', auditor: 'common.auditor', viewer: 'common.viewer', none: 'common.noAccess' }

// A role as the editor holds it: legacy names normalised, the scope lists always present
const editable = (role) => ({
  ...role,
  permissions: normalizePermissions(role.permissions),
  scoped_permissions: role.scoped_permissions || [],
  ca_ids: role.ca_ids || [],
})

const EDITED = ['permissions', 'scoped_permissions', 'ca_ids']

export default function RBACPage() {
  const { t } = useTranslation()
  const { showSuccess, showError, showConfirm } = useNotification()
  const { modals, open: openModal, close: closeModal } = useModals(['create'])

  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(null)
  const [roles, setRoles] = useState([])
  // What a custom role may grant, as the server enforces it, and what it may limit to some CAs (#464)
  const [grantable, setGrantable] = useState([])
  const [scopable, setScopable] = useState([])
  // The CAs a scope may name, read when the scope section first opens
  const [scopeCas, setScopeCas] = useState({ loading: false, list: null, error: null })
  const categories = useMemo(() => groupPermissions(grantable), [grantable])
  // The open role and its section live in the URL (`item`, `section`); an unsaved permission edit is held
  const roleDock = useDockSelection(roles, { ready: !loading && !loadError, sections: ROLE_SECTIONS })
  const { section, setSection, select: setSelectedRole } = roleDock
  // Legacy names normalised once, so toggles and display read the same list
  const selectedRole = useMemo(() => (roleDock.selected ? editable(roleDock.selected) : null), [roleDock.selected])
  const selectRole = useCallback((role) => {
    setSelectedRole(role ? editable(role) : null)
  }, [setSelectedRole])
  const [kind, setKind] = usePersistedState('ucm-rbac-kind', '')
  const [query, setQuery] = useState('')

  const [formData, setFormData] = useState({
    name: '',
    description: '',
    permissions: [],
    inherits_from: null,
    is_system: false
  })

  // The latest notifier, so a provider that renders a new one each time does not reload the roles
  const notify = useRef(showError)
  notify.current = showError
  // `keep`: a reading that fails leaves the roles shown
  const loadRoles = useCallback(async ({ keep = false } = {}) => {
    try {
      const [res, perms] = await Promise.all([
        rolesService.listRoles(),
        rolesService.listPermissions(),
      ])
      setRoles(res.data || [])
      setGrantable(perms.data || [])
      setScopable(perms.meta?.scopable || [])
      setLoadError(null)
    } catch (error) {
      if (!keep) setLoadError(error)
      notify.current(t('messages.errors.loadFailed.roles'))
    } finally {
      setLoading(false)
    }
  }, [t])

  // Loaded once on mount; later loads follow a change made here
  useEffect(() => { loadRoles() }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const handleCreate = async () => {
    try {
      await rolesService.createRole(formData)
      showSuccess(t('messages.success.create.role'))
      closeModal('create')
      loadRoles()
      setFormData({ name: '', description: '', permissions: [], inherits_from: null, is_system: false })
    } catch (error) {
      showError(error.message || t('messages.errors.createFailed.role'))
    }
  }

  const [saving, setSaving] = useState(false)
  const shown = useRef(null)
  shown.current = selectedRole
  const handleUpdate = useSharedRun(async () => {
    if (!selectedRole || selectedRole.is_system) return false
    setSaving(true)
    try {
      const res = await rolesService.updateRole(selectedRole.id, {
        // Only what this page edits: a parent read before an upgrade would be set again (#516)
        permissions: normalizePermissions(selectedRole.permissions),
        scoped_permissions: selectedRole.scoped_permissions || [],
        ca_ids: selectedRole.ca_ids || [],
      })
      showSuccess(t('messages.success.update.role'))
      // The server may store the draft otherwise (a read:cas limit beside write:cas, #504): read its role
      const stored = editable(res?.data?.id === selectedRole.id ? res.data : selectedRole)
      setRoles((list) => list.map((r) => (r.id === stored.id ? { ...r, ...stored } : r)))
      // Changed meanwhile: kept over it, still to save
      const now = shown.current
      if (now?.id === stored.id) {
        const later = EDITED.filter((k) => !sameSet(now[k], selectedRole[k]))
        setSelectedRole({ ...stored, ...Object.fromEntries(later.map((k) => [k, now[k]])) })
      }
      await loadRoles({ keep: true })
      return true
    } catch (error) {
      showError(error.message || t('messages.errors.updateFailed.role'))
      return false
    } finally {
      setSaving(false)
    }
  })

  const handleDelete = async (role) => {
    if (role.is_system) {
      showError(t('messages.confirm.rbac.systemRole'))
      return
    }
    const confirmed = await askDeletion(showConfirm, t, 'role', role.name)
    if (!confirmed) return
    try {
      await rolesService.deleteRole(role.id)
      showSuccess(t('messages.success.delete.role'))
      leave.pass(() => setSelectedRole(null))
      loadRoles()
    } catch (error) {
      showError(error.message || t('messages.errors.deleteFailed.role'))
    }
  }

  const setPermissionState = (permission, state) => {
    if (!selectedRole || selectedRole.is_system) return
    setSelectedRole({ ...selectedRole, ...withScopeState(selectedRole, permission, state) })
  }

  // The resource's box, as it is drawn (own and inherited), grants all its actions on every CA or takes the role's own away
  const toggleCategoryPermissions = (category) => {
    if (!selectedRole || selectedRole.is_system) return
    const categoryPerms = categories.find(c => c.key === category)?.permissions || []
    const allSelected = categoryPerms.every(holds)
    // Granting the resource grants what includes a permission: that one is left as the role has it
    const including = allSelected ? [] : [...above, ...categoryPerms]
    let next = selectedRole
    for (const p of categoryPerms) {
      if (above.includes(p) || includedBy(p, including)) continue
      const own = scopeState(p, next)
      next = { ...next, ...withScopeState(next, p, allSelected ? 'none' : (own !== 'none' ? own : 'all')) }
    }
    setSelectedRole(next)
  }

  const setCaIds = (ids) => {
    if (!selectedRole || selectedRole.is_system) return
    setSelectedRole({ ...selectedRole, ca_ids: ids })
  }


  // The five roles the server seeds are named and described in the language, as the account list names them
  const seeded = (r) => (r?.is_system ? SYSTEM_ROLES[r.name] : null)
  const nameOf = (r) => (seeded(r) ? t(SYSTEM_ROLE_NAMES[seeded(r)]) : r?.name)
  const describe = (r) => (seeded(r) ? t(`rbac.systemRoles.${seeded(r)}`) : r?.description)
  const typeOf = (r) => (r.is_system ? 'system' : 'custom')
  // A type, not a state: a neutral pill, the lock of a system role or the shield of a custom one (the dock's icons)
  const pill = (r) => <Pill label={t(r.is_system ? 'common.system' : 'common.custom')} icon={r.is_system ? 'lock' : 'shield'} />
  const searched = useMemo(() => {
    const q = query.trim().toLowerCase()
    return roles.filter((r) => !q || [r.name, r.description, nameOf(r), describe(r)].some((v) => String(v || '').toLowerCase().includes(q)))
  }, [roles, query, t]) // eslint-disable-line react-hooks/exhaustive-deps -- nameOf and describe follow t
  const rows = searched.filter((r) => !kind || typeOf(r) === kind)
  const views = [
    { id: '', label: t('common.all'), count: roles.length },
    { id: 'system', label: t('common.system'), count: roles.filter((r) => r.is_system).length },
    { id: 'custom', label: t('common.custom'), count: roles.filter((r) => !r.is_system).length },
  ]
  const narrowed = Boolean(query.trim() || kind)
  const create = { label: t('rbac.createRole'), icon: 'plus', onClick: () => openModal('create'), primary: true }
  // The rights of a role: those on every CA and those limited to its CAs (#464)
  const rightsOf = (r) => new Set([...(r.all_permissions || []), ...(r.scoped_permissions || [])]).size
  const parentOf = (r) => (r.inherits_from ? (nameOf(roles.find((x) => x.id === r.inherits_from)) || r.parent_name || `#${r.inherits_from}`) : '—')
  const sortParam = useSortParam(BY_NAME, SORT_KEYS)
  const list = useClientList(rows, {
    sortParam,
    resetKey: `${query}|${kind}`,
    sorts: {
      name: nameOf, description: describe, inherits: (r) => (r.inherits_from ? parentOf(r) : null),
      permissions: rightsOf, users: (r) => r.user_count || 0, state: (r) => (r.is_system ? 0 : 1),
    },
  })

  const role = selectedRole
  // Save waits for a change: the open role's permissions against the ones the server listed
  const saved = role ? roles.find((r) => r.id === role.id) : null
  const differs = (...keys) => !!role && !!saved && keys.some((k) => !sameSet(role[k], saved[k]))
  const changes = [differs('permissions', 'scoped_permissions') && t('common.permissions'), differs('ca_ids') && t('rbac.scope.title')].filter(Boolean)
  const changed = changes.length > 0
  // While a save runs too: a box put back is about to be stored as it was sent
  const leave = useLeaveGuard(changed || saving, leavesRole)
  const openRole = (r) => {
    // Its own row keeps what is being edited
    if (r.id === role?.id) setSection('overview')
    else leave.ask(() => { setSection('overview'); selectRole(r) })
  }
  // What the parent chain grants, as the server reads it (a built-in parent by what that role gives today): on every CA,
  // and {permission: CA ids} on some CAs only
  const above = useMemo(() => saved?.inherited_permissions || [], [saved])
  // Drawn from what the role holds, never from the stored lists alone: a read:cas limit beside write:cas limits nothing (#504)
  const limited = role ? limitedOf(role, above) : []
  const direct = role ? appliedPermissions(withIncluded(role.permissions), grantable) : []
  const granted = role ? new Set([...direct, ...appliedPermissions(limited, grantable)]).size : 0
  const holds = (p) => (role ? shownScopeState(p, role, above) !== 'none' : false) || above.includes(p)
  const ignored = role ? ignoredPermissions(role.permissions, grantable) : []
  const limitedAbove = useMemo(() => new Map(Object.entries(saved?.inherited_scopes || {})), [saved])
  const caNames = (ids) => [...ids].map((id) => {
    const ca = (scopeCas.list || []).find((c) => c.id === id)
    return ca ? caLabel(ca) : `#${id}`
  }).join(', ')

  // The CAs, read when the scope section opens or the grid names the CAs a parent limits a permission to
  const needCas = section === 'scope' || (section === 'permissions' && limitedAbove.size > 0)
  useEffect(() => {
    if (!needCas || scopeCas.list || scopeCas.loading) return
    setScopeCas({ loading: true, list: null, error: null })
    casService.getAll()
      .then((res) => setScopeCas({ loading: false, list: res?.data || [], error: null }))
      .catch((error) => setScopeCas({ loading: false, list: null, error }))
  }, [needCas]) // eslint-disable-line react-hooks/exhaustive-deps

  const dock = role && (
    <Dock label={t('atelier.detailOf', { name: t('common.rbac') })} tabsLabel={t('atelier.openItem')} activeKey={role.id}
      tabs={[{ key: role.id, title: nameOf(role), icon: role.is_system ? 'lock' : 'shield' }]} onClose={() => leave.ask(() => setSelectedRole(null))}>
      <DockBody icon={role.is_system ? 'lock' : 'shield'} title={nameOf(role)} badge={pill(role)} section={section} onSection={setSection}
        sectionsLabel={t('atelier.sectionsOf', { name: nameOf(role) })}
        sections={[['overview', t('atelier.overview')], ['permissions', t('common.permissions')], ['scope', t('rbac.scope.title')]]}
        actions={!role.is_system && <>
          <Btn tone="primary" icon="check" id="rbac-save" write disabled={!changed || undefined} onClick={handleUpdate}>{t('common.saveChanges')}</Btn>
          <ActionMenu label={t('inspector.moreActions', { name: nameOf(role) })} name={nameOf(role)}
            items={[{ id: 'delete', icon: 'trash', label: t('common.delete'), danger: true, write: true, onClick: () => handleDelete(role) }]} />
        </>}>
        {role.is_system && <p className="notice warn" id="rbac-system"><Icon name="lock" /><span>{t('rbac.systemRoleWarning')}</span></p>}
        {section === 'overview' && (
          <div className="module-detail">
            <Section title={t('atelier.properties')}>
              <Facts items={[
                { label: t('common.type'), value: pill(role) },
                role.inherits_from ? [t('rbac.inheritsFrom'), parentOf(role)] : { label: t('rbac.inheritsFrom'), absent: '—' },
                [t('rbac.columns.users'), t('users.unit', { count: role.user_count || 0 })],
                [t('rbac.columns.permissions'), `${granted}/${grantable.length}`],
              ]} />
            </Section>
            <Section title={t('atelier.summary')}>
              <p className="summary">{describe(role) || t('rbac.noDescription')}</p>
            </Section>
          </div>
        )}
        {section === 'permissions' && (
          <div className="module-detail rbac-perms">
            <PermissionGrid label={t('common.permissions')} permissions={grantable}
              lead={{ label: t('common.all'), cell: ({ resource, name }) => (
                // Every action granted on every CA above: a click would change nothing
                <CategoryBox label={t('rbac.allOf', { name })} all={resource.permissions.every(holds)}
                  disabled={role.is_system || resource.permissions.every((p) => above.includes(p))}
                  some={resource.permissions.some(holds)} onChange={() => toggleCategoryPermissions(resource.key)} />
              ) }}
              cell={({ perm, actionName, resourceName }) => {
                const state = scopeState(perm, role)
                // Held on every CA with another permission (read:cas with write:cas, #504): no own state changes it
                const including = includedBy(perm, [...(role.permissions || []), ...above])
                const included = including && t('rbac.scope.includedIn', { permission: describePermissions(t, [including]) })
                // Granted on every CA up the chain: neither an own limit nor an own grant changes it
                const isInherited = !including && above.includes(perm)
                // Limited above: the child may still grant it on every CA or on its own CAs, so it stays editable
                const limitedOn = !isInherited && !including ? limitedAbove.get(perm) : null
                const names = { action: actionName, resource: resourceName }
                // A permission no CA limits applies to all of them, which a role with a scope says
                const everyCa = limited.length > 0 && state === 'all' && !scopable.includes(perm)
                return (
                  <>
                    <ScopeCell state={isInherited || including ? 'all' : state} scopable={scopable.includes(perm)} reserve={scopable.length > 0} disabled={role.is_system || isInherited || !!including}
                      onChange={(next) => setPermissionState(perm, next)} label={t('groups.grant', names)} limitLabel={t('rbac.scope.limit', names)}
                      title={included || (isInherited ? t('rbac.inherited', { name: parentOf(role) }) : everyCa ? t('rbac.scope.allCas') : undefined)} />
                    {included && <span className="sr-only">{included}</span>}
                    {isInherited && <span className="sr-only">{t('rbac.inherited', { name: parentOf(role) })}</span>}
                    {limitedOn && <span className="small muted rbac-inherited-cas">{t('rbac.inheritedCas', { cas: caNames(limitedOn) })}</span>}
                  </>
                )
              }} />
            {limited.length > 0 && <p className="small muted perm-intro" id="rbac-scope-note">{t('rbac.scope.globalNote')}</p>}
            {ignored.length > 0 && (
              <Section title={t('rbac.ignoredPermissions')}>
                <p className="small muted perm-intro">{t('rbac.ignoredPermissionsHint')}</p>
                <ul className="perm-list" data-testid="rbac-ignored-permissions">
                  {ignored.map((perm) => <li key={perm}><span className="flag muted"><Icon name="none" />{t('users.notAllowed')}</span><span>{describePermissions(t, [perm])}</span></li>)}
                </ul>
              </Section>
            )}
          </div>
        )}
        {section === 'scope' && (
          <div className="module-detail rbac-scope">
            <Section title={t('rbac.scope.title')}>
              <p className="small muted perm-intro">{t('rbac.scope.intro')}</p>
              {limited.length === 0
                ? <p className="notice" id="rbac-scope-unused"><Icon name="help" /><span>{t('rbac.scope.noneLimited')}</span></p>
                : <p className="small perm-intro">{t('rbac.scope.limitedList', { permissions: describePermissions(t, limited) })}</p>}
              {limited.length > 0 && !(role.ca_ids || []).length && <p className="notice warn" id="rbac-scope-empty"><Icon name="warning" /><span>{t('rbac.scope.noCa')}</span></p>}
              {scopeCas.error ? <p className="field-error" role="alert"><Icon name="warning" /><span>{t('rbac.scope.loadFailed')}</span></p>
                : !scopeCas.list ? <p className="small muted" aria-busy="true">{t('common.loading')}</p>
                  : <CaScopePicker key={role.id} cas={scopeCas.list} value={role.ca_ids || []} onChange={setCaIds} disabled={role.is_system} label={t('rbac.scope.casLabel')} id="rbac-scope-cas" />}
            </Section>
          </div>
        )}
      </DockBody>
    </Dock>
  )

  return (
    <Zone dock={dock} after={<>
      <LeaveQuestion leave={leave} labels={changes}
        onSave={handleUpdate} onDiscard={() => selectRole(saved)} />
      <FormModal
        open={modals.create}
        onClose={() => closeModal('create')}
        title={t('rbac.createCustomRole')}
        onSubmit={handleCreate}
        submitLabel={t('common.create')}
        disabled={!formData.name}
      >
        <Input
          id="rbac-role-name"
          data-autofocus=""
          label={t('rbac.roleName')}
          value={formData.name}
          onChange={(e) => setFormData({ ...formData, name: e.target.value })}
          placeholder={t('rbac.roleNamePlaceholder')}
        />
        <Input
          id="rbac-role-description"
          label={t('common.description')}
          value={formData.description}
          onChange={(e) => setFormData({ ...formData, description: e.target.value })}
          placeholder={t('rbac.roleDescription')}
        />
        <Select
          id="rbac-role-inherits"
          full
          label={t('rbac.inheritsFrom')}
          value={formData.inherits_from?.toString() || '__none__'}
          onChange={(value) => setFormData({ ...formData, inherits_from: value && value !== '__none__' ? parseInt(value) : null })}
          options={[
            { value: '__none__', label: t('rbac.inheritNone') },
            ...PARENT_ROLES.flatMap((key) => roles.filter((r) => seeded(r) === key)),
            ...roles.filter((r) => !r.is_system),
          ].map((r) => (r.id ? { value: r.id.toString(), label: nameOf(r) } : r))}
          hint={t('rbac.inheritHint')}
        />
      </FormModal>
    </>}>
      <PageHead title={t(titleKey('rbac'))}
        actions={<Btn tone="primary" icon="plus" id="rbac-new" onClick={create.onClick}>{create.label}</Btn>} />
      <ListView label={t('common.rbac')} caption={t('rbac.caption')} icon="shield" list={list} nameSort="name" loading={loading}
        toolbar={(
          <Toolbar>
            <SearchField id="rbac-search" name="q" label={t('rbac.searchRoles')} placeholder={t('rbac.searchRoles')} value={query} onChange={setQuery} />
            <FilterChips views={views} active={kind} onChange={setKind} label={t('rbac.filterByType')} />
          </Toolbar>
        )}
        title={nameOf} status={pill} openedId={role?.id} onOpen={openRole}
        columns={[
          { id: 'description', label: t('common.description'), cell: (r) => describe(r) || '—', kind: 'text', priority: 4, grow: true, muted: true, sort: 'description' },
          { id: 'inherits', label: t('rbac.inheritsFrom'), cell: parentOf, kind: 'text', priority: 3, sort: 'inherits' },
          { id: 'permissions', label: t('rbac.columns.permissions'), labelFull: t('common.permissions'), cell: rightsOf, kind: 'number', priority: 3, sort: 'permissions' },
          { id: 'users', label: t('rbac.columns.users'), labelFull: t('common.users'), cell: (r) => r.user_count || 0, kind: 'number', priority: 3, sort: 'users' },
          { status: true, label: t('common.type'), sort: 'state' },
        ]}
        error={loadError && (
          <LoadError id="rbac" title={t('messages.errors.loadFailed.roles')} onRetry={() => { setLoading(true); loadRoles() }}
            cause={<LoadCause error={{ status: loadError.status, request: loadError.status && 'GET /api/v2/rbac/roles', message: loadError.message }} />} />
        )}
        empty={narrowed && roles.length ? (
          <NoMatch title={t('table.noResults')} text={t('table.adjustFilters')} resetLabel={t('table.clearFilters')}
            onReset={() => { setQuery(''); setKind('') }} />
        ) : (
          <EmptyBlock id="rbac" icon="shield" title={t('rbac.noRoles')} text={t('rbac.noRolesDescription')} action={create} />
        )}
        footer={{ range: t('rbac.range', list.counts(roles.length)) }} />
    </Zone>
  )
}
