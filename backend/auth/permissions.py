"""
Role-based permissions for UCM
"""
import logging
from typing import NamedTuple

logger = logging.getLogger(__name__)

# Role permissions mapping — format: action:resource (matches @require_auth decorators)
ROLE_PERMISSIONS = {
    'admin': ['*'],  # Full access
    'operator': [
        'read:dashboard',
        'read:certificates', 'write:certificates',
        'read:user_certificates', 'write:user_certificates', 'delete:user_certificates',
        'read:cas', 'write:cas',
        'read:csrs', 'write:csrs', 'delete:csrs',
        'read:templates',
        'read:truststore', 'write:truststore',
        'read:crl', 'write:crl',
        'read:acme', 'write:acme', 'delete:acme',
        'read:scep',
        'read:est',
        'read:xcep',
        'read:wstep',
        'read:kerberos',
        'read:ad_connector',
        'read:hsm',
        'read:ssh', 'write:ssh', 'delete:ssh',
        'read:ssh_cas', 'write:ssh_cas', 'delete:ssh_cas',
        'read:policies', 'read:approvals', 'write:approvals',
        'read:key_recovery', 'write:key_recovery',
        'read:audit',
        'read:settings', 'write:settings',
        'read:groups', 'write:groups',
        'read:apikeys', 'write:apikeys',
    ],
    'auditor': [
        'read:dashboard',
        'read:certificates',
        'read:user_certificates',
        'read:cas',
        'read:csrs',
        'read:templates',
        'read:truststore',
        'read:crl',
        'read:acme',
        'read:scep',
        'read:est',
        'read:xcep',
        'read:wstep',
        'read:kerberos',
        'read:ad_connector',
        'read:hsm',
        'read:ssh', 'read:ssh_cas',
        'read:policies', 'read:approvals',
        'read:audit', 'read:code_signing',
        'read:groups',
        'read:apikeys', 'write:apikeys',
    ],
    'viewer': [
        'read:dashboard',
        'read:certificates',
        'read:user_certificates',
        'read:cas',
        'read:csrs',
        'read:templates',
        'read:truststore',
        'read:ssh', 'read:ssh_cas',
        'read:apikeys', 'write:apikeys',
    ],
    # No access: what an account holds comes from its custom role and groups alone, so a
    # permission limited to some CAs is not widened by its built-in role (#464)
    'none': [],
}


# The built-in role names, which are exactly the keys above: a role is
# built in because this table says what it may do.
#
# Three other modules restated this list and two dropped `auditor`. The CSV
# user import checked against the short list and silently rewrote anything
# else to `viewer`, so a file of auditors became viewers with no error -- and
# `viewer` has no `read:audit`, so the accounts made for people who audit
# could not read the audit log. `api/v2/rbac.RESERVED_ROLE_NAMES` dropped it
# too, leaving `auditor` available as the name of a *custom* role beside the
# built-in one.
BUILTIN_ROLES = tuple(ROLE_PERMISSIONS)


# Resources enforced by @require_auth but reachable ONLY through the '*' (admin) wildcard,
# so they never appear in a named role's explicit scope list in ROLE_PERMISSIONS above.
# They must still be scope-able on an API key (e.g. an admin minting a key for user
# management or SSO config), so they're unioned into VALID_RESOURCES below. Keep in sync
# with @require_auth usage — tests/test_apikey_valid_resources.py fails if a new enforced
# scope is added without registering its resource here (or granting it to a role above).
ADMIN_ONLY_RESOURCES = {'users', 'system', 'sso', 'private_keys', 'deploy', 'instance', 'backups', 'updates'}

# Canonical set of resources an API key can be scoped to: every resource granted to a role
# in ROLE_PERMISSIONS PLUS the admin-only resources above. Derived from these sources of
# truth so this validator can't silently drift from the `action:resource` scopes that
# @require_auth actually enforces (the previous hardcoded list had drifted — it was missing
# csrs/user_certificates/templates/... — and deriving from ROLE_PERMISSIONS alone dropped
# the admin-only users/system/sso resources).
VALID_RESOURCES = sorted(
    {perm.split(':', 1)[1]
     for perms in ROLE_PERMISSIONS.values()
     for perm in perms
     if ':' in perm}
    | ADMIN_ONLY_RESOURCES
)


# Permissions a group may grant. Derived from ROLE_PERMISSIONS so a group can
# only hand out scopes that @require_auth actually enforces — an earlier
# hardcoded list had drifted (it offered `read:certs` while every endpoint
# requires `read:certificates`, so those grants could never have matched).
# `admin:*` and the `*` wildcard are deliberately excluded: group membership
# must never be a path to administrator.
GROUP_GRANTABLE_PERMISSIONS = sorted(
    {perm
     for perms in ROLE_PERMISSIONS.values()
     for perm in perms
     if ':' in perm and not perm.startswith('admin:')}
)


# Every scope @require_auth checks, recorded as routes are declared.
ENFORCED_PERMISSIONS = set()

# Scopes checked inline with has_permission(), or through the overview's permission
# tables, rather than by the decorator.
INLINE_CHECKED_PERMISSIONS = frozenset({
    'admin:key_recovery', 'admin:settings', 'admin:system', 'delete:cas', 'read:acme', 'read:apikeys', 'read:audit',
    'read:cas', 'read:certificates', 'read:deploy', 'read:hsm', 'read:private_keys', 'read:scep', 'read:settings',
    'read:system', 'read:templates', 'read:truststore', 'read:users', 'read:kerberos', 'read:wstep', 'write:approvals', 'write:cas',
    'write:apikeys', 'write:certificates', 'write:kerberos', 'write:templates', 'write:wstep', 'write:xcep',
})

# Kept for administrators, beyond `*`, wildcards and every `admin:*` action.
RESERVED_PERMISSIONS = {
    'write:users': 'creates accounts and resets passwords: takes over any account',
    'delete:users': 'removes accounts, administrators included',
    'read:sso': 'shows identity provider settings and every SSO session',
    'write:sso': 'decides which external identity signs in as which account',
    'delete:sso': 'removes the sign-in path of SSO accounts',
    'read:deploy': 'shows remote targets and how UCM reaches them',
    'write:deploy': 'runs commands and pushes private keys on remote hosts',
    'delete:deploy': 'removes deployments other services rely on',
    'read:system': 'receives system-wide events over the WebSocket',
    'delete:audit': 'erases the audit trail',
    'write:ad_connector': 'handles the bind secret of the AD service account',
    'write:hsm': 'loads native PKCS#11 modules into the UCM process',
    'read:instance': 'shows version, cluster, backup and update state for fleet management',
    'write:code_signing': 'decides which certificate signs code, and gives the keys that sign with it',
    'write:backups': 'starts a backup that holds every private key',
    'write:updates': 'installs a new release of UCM',
}


def is_reserved_permission(perm) -> bool:
    """True for what only an administrator may hold."""
    return (not isinstance(perm, str) or '*' in perm
            or perm.split(':', 1)[0] == 'admin' or perm in RESERVED_PERMISSIONS)


# What a custom role may grant: every scope a route checks that is not reserved.
# tests/test_custom_role_grantable.py fails when a new scope is left unclassified.
CUSTOM_ROLE_GRANTABLE_PERMISSIONS = sorted({
    'read:acme', 'write:acme', 'delete:acme',
    'read:ad_connector',
    'read:apikeys', 'write:apikeys',
    'read:approvals', 'write:approvals',
    'read:audit', 'export:audit',
    'read:cas', 'write:cas', 'delete:cas',
    'read:certificates', 'write:certificates', 'delete:certificates',
    'read:code_signing', 'sign:code_signing',
    'read:crl', 'write:crl',
    'read:csrs', 'write:csrs', 'delete:csrs',
    'read:dashboard',
    'read:est', 'write:est',
    'read:groups', 'write:groups', 'delete:groups',
    'read:hsm', 'delete:hsm',
    'read:kerberos', 'write:kerberos',
    'read:key_recovery', 'write:key_recovery',
    'read:policies', 'write:policies', 'delete:policies',
    'read:private_keys',
    'read:scep', 'write:scep',
    'read:settings', 'write:settings', 'delete:settings',
    'read:ssh', 'write:ssh', 'delete:ssh',
    'read:ssh_cas', 'write:ssh_cas', 'delete:ssh_cas',
    'read:templates', 'write:templates', 'delete:templates',
    'read:truststore', 'write:truststore', 'delete:truststore',
    'read:user_certificates', 'write:user_certificates', 'delete:user_certificates',
    'read:users',
    'read:wstep', 'write:wstep',
    'read:xcep', 'write:xcep',
})

# What a custom role or a group may limit to some CAs (#464); every other permission is global.
CA_SCOPABLE_PERMISSIONS = frozenset({
    'read:certificates', 'write:certificates', 'delete:certificates', 'read:private_keys',
    'read:csrs', 'write:csrs', 'delete:csrs', 'read:cas',
    'read:approvals', 'write:approvals', 'read:key_recovery', 'write:key_recovery',
})
ROLE_SCOPABLE_PERMISSIONS = sorted(CA_SCOPABLE_PERMISSIONS & set(CUSTOM_ROLE_GRANTABLE_PERMISSIONS))
GROUP_SCOPABLE_PERMISSIONS = sorted(CA_SCOPABLE_PERMISSIONS & set(GROUP_GRANTABLE_PERMISSIONS))

# Written in every backup. An archive below SSH_CA_SCOPES_REVISION is restored through
# with_ssh_ca_scopes, as migration 116 did; one below BUILTIN_PARENT_REVISION has its roles
# taken out from under the built-in ones, as step 206 did (#516).
SSH_CA_SCOPES_REVISION = 1
BUILTIN_PARENT_REVISION = 2
PERMISSIONS_REVISION = 2

_SSH_CA_SCOPES = {f'{action}:ssh': f'{action}:ssh_cas' for action in ('read', 'write', 'delete')}


def with_ssh_ca_scopes(perms) -> list:
    """``perms`` with ``X:ssh_cas`` added right after each ``X:ssh`` it holds."""
    out = []
    for perm in perms:
        if perm not in out:
            out.append(perm)
        added = _SSH_CA_SCOPES.get(perm) if isinstance(perm, str) else None
        if added and added not in perms and added not in out:
            out.append(added)
    return out


# Resource names the role editor used to store, read as the enforced ones.
_LEGACY_RESOURCE_ALIASES = {'certs': 'certificates'}


def normalize_permission(perm):
    """``read:certs`` -> ``read:certificates``; anything else unchanged."""
    if not isinstance(perm, str) or ':' not in perm:
        return perm
    action, resource = perm.split(':', 1)
    return f"{action}:{_LEGACY_RESOURCE_ALIASES.get(resource, resource)}"


MAX_ROLE_DEPTH = 64


def custom_role_chain(role):
    """``role`` then its ancestors; stops at a cycle, a missing parent or 64 levels."""
    chain, seen = [], set()
    while role is not None and role.id not in seen and len(chain) < MAX_ROLE_DEPTH:
        seen.add(role.id)
        chain.append(role)
        role = role.parent
    return chain


# The built-in roles a custom role may inherit from (#516): never a path to administrator
INHERITABLE_BUILTIN_ROLES = ('operator', 'auditor', 'viewer')


def builtin_of(role):
    """The built-in role a system row stands for; None for a custom role or an unknown system row."""
    from models.rbac import SYSTEM_ROLE_USERS
    return SYSTEM_ROLE_USERS.get(role.name) if getattr(role, 'is_system', False) else None


class RoleLink(NamedTuple):
    id: int
    permissions: list
    scoped: object


def _role_links(role) -> list:
    """What ``role`` then each of its ancestors gives, before the grantable filter.

    A built-in parent gives what ROLE_PERMISSIONS says today, never its stored row, and ends the
    chain; the row counts only for an account it is assigned to directly (#516)."""
    links = []
    for link in custom_role_chain(role):
        builtin = builtin_of(link) if links else None
        if builtin:
            links.append(RoleLink(link.id, ROLE_PERMISSIONS[builtin] if builtin in INHERITABLE_BUILTIN_ROLES else [], []))
            break
        links.append(RoleLink(link.id, link.permissions, getattr(link, 'scoped_permissions', None)))
    return links


def custom_role_permissions(role) -> list:
    """Grantable permissions of ``role`` and the roles it inherits from."""
    return _links_permissions(_role_links(role))


def _links_permissions(links) -> list:
    grantable = set(CUSTOM_ROLE_GRANTABLE_PERMISSIONS)
    granted = []
    for link in links:
        for perm in (link.permissions or []):
            perm = normalize_permission(perm)
            if perm in grantable and perm not in granted:
                granted.append(perm)
    return granted


def get_custom_role_permissions(user) -> list:
    """Permissions granted to ``user`` by the custom role assigned to them.

    Filtered on read like group grants; never raises.
    """
    role_id = getattr(user, 'custom_role_id', None)
    if user is None or not role_id:
        return []
    try:
        from models import db
        from models.rbac import CustomRole
        return custom_role_permissions(db.session.get(CustomRole, role_id))
    except Exception as e:  # noqa: BLE001  # authorisation must not 500 on this
        logger.warning(f"Could not resolve custom role permissions for user {getattr(user, 'id', '?')}: {e}")
        return []


def builtin_role_shown_permissions(role: str) -> list:
    """What Access Control shows for a built-in role: what it is granted here.

    The `*` of the administrator is shown as every scope the page lists.
    """
    perms = ROLE_PERMISSIONS.get(role, [])
    return list(CUSTOM_ROLE_GRANTABLE_PERMISSIONS) if '*' in perms else list(perms)


def get_role_permissions(role: str) -> list:
    """Get permissions for a role"""
    return ROLE_PERMISSIONS.get(role, [])


_UNREAD = object()  # group rows not read yet (None means unreadable)


def _group_rows(user):
    """(Group.id, permissions, scoped_permissions) of the groups ``user`` belongs to; None when unreadable."""
    if user is None or getattr(user, 'id', None) is None:
        return []
    try:
        from models.group import Group, GroupMember
        return (Group.query
                .join(GroupMember, GroupMember.group_id == Group.id)
                .filter(GroupMember.user_id == user.id)
                .with_entities(Group.id, Group.permissions, Group.scoped_permissions)
                .all())
    except Exception as e:  # noqa: BLE001 — authorisation must not 500 on this
        logger.warning(f"Could not resolve group permissions for user {getattr(user, 'id', '?')}: {e}")
        return None


def get_group_permissions(user, group_rows=_UNREAD) -> list:
    """Permissions granted to ``user`` through group membership.

    Filtered against GROUP_GRANTABLE_PERMISSIONS on read as well as on write:
    a permission that reached the database by another route (restore of an old
    backup, direct SQL) still cannot confer more than a group is allowed to.
    Never raises — an unavailable group table degrades to "no extra rights".
    ``group_rows`` is what _group_rows(user) returned, when the caller already read it.
    """
    from models.group import permission_list

    rows = _group_rows(user) if group_rows is _UNREAD else group_rows
    grantable = set(GROUP_GRANTABLE_PERMISSIONS)
    granted = []
    for _, perms, _ in rows or []:
        for perm in permission_list(perms):
            if perm in grantable and perm not in granted:
                granted.append(perm)
    return granted


def get_effective_permissions(user, group_rows=_UNREAD) -> list:
    """Built-in role, unioned with the user's custom role and groups.

    This is what authorisation and the login response must both use, so the UI
    gates on exactly what the API enforces.
    """
    perms = list(get_role_permissions(getattr(user, 'role', None)))
    if '*' in perms:
        return perms  # administrator: nothing to add
    for extra in (get_custom_role_permissions(user), get_group_permissions(user, group_rows)):
        perms += [p for p in extra if p not in perms]
    from auth.unified import with_implied
    return with_implied(perms)


class Access(NamedTuple):
    """What an account holds: ``global_perms`` on every CA, ``scoped`` {permission: CA ids}.

    A permission held globally never appears in ``scoped``; a scoped set is never empty."""
    global_perms: list
    scoped: dict


def _scoped_list(value, allowed) -> list:
    from models.group import permission_list
    return [p for p in (normalize_permission(p) for p in permission_list(value)) if p in allowed]


def _scope_rows(model, holder_column, holder_ids):
    """{holder id: CA ids} of the scope rows of existing CAs: an orphan row names no CA.
    ``holder_ids`` None reads the rows of every holder."""
    from models import CA, db
    if holder_ids is not None and not holder_ids:
        return {}
    query = (db.session.query(getattr(model, holder_column), model.ca_id)
             .join(CA, CA.id == model.ca_id))
    if holder_ids is not None:
        query = query.filter(getattr(model, holder_column).in_(holder_ids))
    rows = query.all()
    found = {}
    for holder_id, ca_id in rows:
        found.setdefault(holder_id, set()).add(ca_id)
    return found


def inherited_role_grants(role, ca_ids_by=None):
    """(permissions, {permission: sorted CA ids}) the links above ``role`` give, as get_access reads
    them, a built-in parent included. ``ca_ids_by``: {role id: CA ids} a list already read."""
    from models.ca_scope import CustomRoleCAScope
    from auth.unified import with_implied
    links = _role_links(role)[1:]
    # write:cas above holds read:cas on every CA, so a read:cas limited up the chain is no limit (#504)
    perms = with_implied(_links_permissions(links))
    cas = ca_ids_by if ca_ids_by is not None else _scope_rows(CustomRoleCAScope, 'role_id', [link.id for link in links])
    scoped = {}
    for link in links:
        for perm in _scoped_list(link.scoped, ROLE_SCOPABLE_PERMISSIONS):
            # Granted on every CA by another link: not a limited permission
            if perm not in perms and cas.get(link.id):
                scoped.setdefault(perm, set()).update(cas[link.id])
    return perms, {perm: sorted(ids) for perm, ids in sorted(scoped.items())}


def get_scoped_grants(user, group_rows=_UNREAD, scopes=None) -> dict:
    """{permission: CA ids} each link of the custom role and each group gives on its own CAs.

    Union over the sources; never raises (an unreadable table grants nothing limited).
    ``group_rows`` is what _group_rows(user) returned, when the caller already read it;
    ``scopes`` the (role CA ids, group CA ids) of AccessPrefetch."""
    if user is None or getattr(user, 'id', None) is None:
        return {}
    scoped = {}

    def add(perms, ca_ids):
        for perm in perms:
            if ca_ids:
                scoped.setdefault(perm, set()).update(ca_ids)
    try:
        from models import db
        from models.ca_scope import CustomRoleCAScope, GroupCAScope
        from models.rbac import CustomRole
        role_id = getattr(user, 'custom_role_id', None)
        chain = _role_links(db.session.get(CustomRole, role_id)) if role_id else []
        cas = scopes[0] if scopes is not None else _scope_rows(
            CustomRoleCAScope, 'role_id', [link.id for link in chain])
        for link in chain:
            add(_scoped_list(link.scoped, ROLE_SCOPABLE_PERMISSIONS), cas.get(link.id))
        groups = _group_rows(user) if group_rows is _UNREAD else group_rows
        if groups is None:  # unreadable, already logged
            return {}
        cas = scopes[1] if scopes is not None else _scope_rows(
            GroupCAScope, 'group_id', [group_id for group_id, _, _ in groups])
        for group_id, _, perms in groups:
            add(_scoped_list(perms, GROUP_SCOPABLE_PERMISSIONS), cas.get(group_id))
    except Exception as e:  # noqa: BLE001  # authorisation must not 500 on this
        logger.warning(f"Could not resolve CA scopes for user {getattr(user, 'id', '?')}: {e}")
        return {}
    return scoped


class AccessPrefetch(NamedTuple):
    """The group rows of every account and the CA scopes of every role and group, read once;
    ``roles`` holds every custom role so the session's weak identity map serves their reads."""
    group_rows: dict
    role_cas: dict
    group_cas: dict
    roles: list


def access_prefetch() -> AccessPrefetch:
    """What get_access reads per account, read for all of them in four queries (a list of accounts)."""
    from models.ca_scope import CustomRoleCAScope, GroupCAScope
    from models.group import Group, GroupMember
    from models.rbac import CustomRole
    rows = {}
    for user_id, group_id, perms, scoped in (Group.query
                                             .join(GroupMember, GroupMember.group_id == Group.id)
                                             .with_entities(GroupMember.user_id, Group.id, Group.permissions,
                                                            Group.scoped_permissions).all()):
        rows.setdefault(user_id, []).append((group_id, perms, scoped))
    return AccessPrefetch(rows, _scope_rows(CustomRoleCAScope, 'role_id', None),
                          _scope_rows(GroupCAScope, 'group_id', None), CustomRole.query.all())


def get_access(user, prefetched: AccessPrefetch = None) -> Access:
    """get_effective_permissions on every CA, beside the permissions held on some CAs only.
    *prefetched*: an access_prefetch() already read, for a list of accounts."""
    if '*' in get_role_permissions(getattr(user, 'role', None)):
        return Access(list(get_role_permissions(user.role)), {})
    # One read of the group memberships serves both the global and the limited permissions
    if prefetched is not None:
        groups = prefetched.group_rows.get(user.id, [])
        scopes = (prefetched.role_cas, prefetched.group_cas)
    else:
        groups, scopes = _group_rows(user), None
    perms = get_effective_permissions(user, groups)
    if '*' in perms:
        return Access(perms, {})
    scoped = {p: frozenset(ids) for p, ids in get_scoped_grants(user, groups, scopes).items() if p not in perms}
    return Access(perms, scoped)


def held_permissions(access) -> list:
    """What ``access`` holds on at least one CA: what an API key of its owner may name."""
    return list(access.global_perms) + sorted(p for p in access.scoped if p not in access.global_perms)


def ca_scopes_payload(scoped) -> dict:
    """``scoped`` as JSON: {permission: [CA id, ...]} sorted."""
    return {perm: sorted(ids) for perm, ids in sorted((scoped or {}).items())}


def has_permission(user_role: str, required_permission: str) -> bool:
    """Check if a role has a specific permission"""
    permissions = get_role_permissions(user_role)
    
    # Admin has full access
    if '*' in permissions:
        return True
    
    # Check exact match
    if required_permission in permissions:
        return True
    
    # Check wildcard patterns (e.g., 'read:*' or 'write:*')
    parts = required_permission.split(':') if ':' in required_permission else [required_permission, '*']
    action, resource = parts[0], parts[1] if len(parts) > 1 else '*'
    
    for perm in permissions:
        if perm == f'{action}:*':
            return True
        if perm == f'*:{resource}':
            return True
    
    return False


def require_permission(permission: str):
    """Decorator to require a specific permission"""
    from functools import wraps
    from flask import g, jsonify
    
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            from utils.response import error_response, AUTHENTICATION_REQUIRED_PROBLEM
            if not hasattr(g, 'current_user') or not g.current_user:
                return error_response('Authentication required', 401,
                                         problem_type=AUTHENTICATION_REQUIRED_PROBLEM)

            user_role = g.current_user.role
            if not has_permission(user_role, permission):
                return error_response(f'Permission required: {permission}', 403)
            
            return f(*args, **kwargs)
        return decorated_function
    return decorator
