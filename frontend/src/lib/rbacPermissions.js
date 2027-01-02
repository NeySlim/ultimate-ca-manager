/**
 * Custom role permission matrix, built from GET /api/v2/rbac/permissions:
 * the server says what a custom role may grant, this file only labels it.
 */

// Resource -> i18n key of its label, in display order
const CATEGORY_LABELS = [
  ['dashboard', 'shell.bar.dashboard'],
  ['certificates', 'rbac.categories.certificates'],
  ['private_keys', 'common.privateKey'],
  ['cas', 'rbac.categories.certificateAuthorities'],
  ['csrs', 'rbac.categories.csrs'],
  ['user_certificates', 'userCertificates.title'],
  ['templates', 'rbac.categories.templates'],
  ['crl', 'common.crlOcsp'],
  ['truststore', 'rbac.categories.trustStore'],
  ['acme', 'rbac.categories.acme'],
  ['scep', 'rbac.categories.scep'],
  ['est', 'common.est'],
  ['xcep', 'xcepWstep.xcepTitle'],
  ['wstep', 'xcepWstep.wstepTitle'],
  ['kerberos', 'xcepWstep.kerberosTitle'],
  ['ad_connector', 'adConnector.title'],
  ['hsm', 'rbac.categories.hsmManagement'],
  ['ssh', 'rbac.categories.ssh'],
  ['ssh_cas', 'rbac.categories.sshCas'],
  ['policies', 'policies.title'],
  ['approvals', 'common.approvals'],
  ['key_recovery', 'common.keyRecovery'],
  ['code_signing', 'common.codeSigning'],
  ['audit', 'rbac.categories.auditLogs'],
  ['users', 'rbac.categories.userManagement'],
  ['groups', 'rbac.categories.groups'],
  ['apikeys', 'rbac.categories.apiKeys'],
  ['settings', 'rbac.categories.settings'],
  ['sso', 'common.sso'],
  ['system', 'common.system'],
  ['instance', 'rbac.categories.instanceState'],
  ['backups', 'rbac.categories.backups'],
  ['updates', 'rbac.categories.updates'],
]
/** Resources the frontend knows how to label. */
export const PERMISSION_RESOURCES = CATEGORY_LABELS.map(([resource]) => resource)
// A wildcard comes first: a text cut short never hides it
const ORDER = new Map([['*', -1], ...CATEGORY_LABELS.map(([resource], i) => [resource, i])])
const LABELS = new Map(CATEGORY_LABELS)
const ACTION_ORDER = ['read', 'write', 'delete']

/** Group `action:resource` scopes by resource, known resources first. */
export function groupPermissions(permissions = []) {
  const byResource = new Map()
  for (const perm of permissions) {
    const [action, resource] = String(perm).split(':')
    if (!resource) continue
    if (!byResource.has(resource)) byResource.set(resource, [])
    byResource.get(resource).push({ perm, action })
  }
  return [...byResource.entries()]
    .sort(([a], [b]) => (ORDER.get(a) ?? 999) - (ORDER.get(b) ?? 999) || a.localeCompare(b))
    .map(([resource, entries]) => ({
      key: resource,
      labelKey: LABELS.get(resource) || null,
      label: resource,
      permissions: entries
        .sort((x, y) => (ACTION_ORDER.indexOf(x.action) + 1 || 9) - (ACTION_ORDER.indexOf(y.action) + 1 || 9))
        .map(e => e.perm),
    }))
}

/** `read:certs` -> `read:certificates`, as the server reads legacy names. */
export function normalizePermission(perm) {
  const [action, resource] = String(perm).split(':')
  return resource === 'certs' ? `${action}:certificates` : perm
}

/** Stored permissions, legacy names normalised; none is ever dropped. */
export function normalizePermissions(stored = []) {
  return [...new Set((stored || []).map(normalizePermission))]
}

/** Stored permissions the server keeps but does not apply (reserved or unknown). */
export function ignoredPermissions(stored = [], grantable = []) {
  const allowed = new Set(grantable)
  return normalizePermissions(stored).filter(p => !allowed.has(p))
}

/** Stored permissions the role actually grants. */
export function appliedPermissions(stored = [], grantable = []) {
  const allowed = new Set(grantable)
  return normalizePermissions(stored).filter(p => allowed.has(p))
}

/** Label keys of the actions a grid draws as its columns. */
export const ACTION_LABEL_KEYS = {
  read: 'groups.actions.read', write: 'groups.actions.write', delete: 'groups.actions.delete',
  export: 'groups.actions.export', admin: 'groups.actions.admin',
  sign: 'common.sign',
}

/** Columns of a permission grid: read, write, delete, then any other action the list holds. */
export function permissionActions(permissions = []) {
  return [...new Set([...ACTION_ORDER, ...permissions.map((p) => String(p).split(':')[0]).filter((a) => a && a !== '*')])]
}

const actionName = (t, action) => (action === '*' ? t('rbac.anyAction') : ACTION_LABEL_KEYS[action] ? t(ACTION_LABEL_KEYS[action]) : action)

/** A long list in short: its actions, its first resources and how many more; '' for a short one. */
export function summarizePermissions(t, permissions = [], shown = 3) {
  const list = (Array.isArray(permissions) ? permissions : [permissions]).filter(Boolean)
  if (list.some((p) => String(p).includes('*'))) return '' // a wildcard is never left out
  const groups = groupPermissions(list)
  if (groups.length <= shown + 1) return ''
  const actions = [...new Set(groups.flatMap((g) => g.permissions).map((p) => p.split(':')[0]))]
    .sort((a, b) => (ACTION_ORDER.indexOf(a) + 1 || 9) - (ACTION_ORDER.indexOf(b) + 1 || 9))
  const names = groups.slice(0, shown).map((g) => (g.labelKey ? t(g.labelKey) : g.label))
  return `${actions.map((a) => actionName(t, a)).join(', ')} · ${names.join(', ')}, +${groups.length - shown}`
}

/** Permissions in words, one resource after another: never an `action:resource` scope on screen. */
export function describePermissions(t, permissions = []) {
  const list = (Array.isArray(permissions) ? permissions : [permissions]).filter(Boolean).map((p) => (p === '*' ? '*:*' : p))
  return groupPermissions(list).map((g) => t('rbac.permissionOf', {
    resource: g.key === '*' ? t('rbac.anyResource') : g.labelKey ? t(g.labelKey) : g.label,
    actions: g.permissions.map((p) => actionName(t, String(p).split(':')[0])).join(', '),
  })).join(' · ')
}
