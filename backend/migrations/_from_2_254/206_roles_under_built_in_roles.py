"""Upgrade step 206: a role stored under a built-in role holds what it drew from it (#516).

Until 3.12 the chain read the stored row of a built-in parent, narrower than the built-in role
itself; from 3.12 such a parent gives what the role gives. Each custom role under a system row
takes that row's permissions as its own and loses the parent, so no account gains or loses a
right. The rule and the grantable list are written here, not imported, so the step stays what it
was. Idempotent, dual-backend.
"""
import json
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLE = 'pro_custom_roles'
NEEDED = {'id', 'permissions', 'inherits_from', 'is_system'}
MAX_ROLE_DEPTH = 64

# What a custom role granted in 3.11: anything else a row stores was ignored on read
GRANTABLE = frozenset({
    'read:acme', 'write:acme', 'delete:acme',
    'read:ad_connector',
    'read:apikeys', 'write:apikeys',
    'read:approvals', 'write:approvals',
    'read:audit', 'export:audit',
    'read:cas', 'write:cas', 'delete:cas',
    'read:certificates', 'write:certificates', 'delete:certificates',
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


def _json(value):
    """A JSON column read as text."""
    try:
        return json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return None


def _permissions(value):
    """``permissions`` as authorisation read them: text encoded twice granted nothing."""
    value = _json(value)
    return [p for p in value if isinstance(p, str)] if isinstance(value, list) else []


def _scoped(value):
    """``scoped_permissions`` as authorisation read them: text encoded twice was decoded."""
    while isinstance(value, str):
        value = _json(value)
    return _permissions(value)


def _normalized(perm):
    action, _, resource = perm.partition(':')
    return f'{action}:certificates' if resource == 'certs' else perm


def _drawn(roles, role_id):
    """The permissions ``role_id`` got from the chain above it, as the stored rows gave them."""
    drawn, seen, at = [], {role_id}, roles[role_id]['parent']
    while at in roles and at not in seen and len(seen) < MAX_ROLE_DEPTH:
        seen.add(at)
        for perm in map(_normalized, roles[at]['permissions']):
            if perm in GRANTABLE and perm not in drawn:
                drawn.append(perm)
        at = roles[at]['parent']
    return drawn


def detached(roles):
    """(id, permissions or None, scoped or None) of each role to take from under a system row;
    None leaves the column as it is."""
    for role_id, role in roles.items():
        parent = roles.get(role['parent'])
        if role['system'] or parent is None or not parent['system']:
            continue
        own = role['permissions']
        held = {_normalized(p) for p in own}
        permissions = own + [p for p in _drawn(roles, role_id) if p not in held]
        if permissions == own:
            yield role_id, None, None
            continue
        held = {_normalized(p) for p in permissions}
        # A read:cas limited beside write:cas limits nothing: stored as held on every CA (#504)
        if 'write:cas' in held and 'read:cas' in role['scoped'] and 'read:cas' not in held:
            permissions.append('read:cas')
            held.add('read:cas')
        # Held on every CA now: no longer limited to some
        scoped = [p for p in role['scoped'] if _normalized(p) not in held]
        yield role_id, permissions, scoped if scoped != role['scoped'] else None


def _select(columns):
    scoped = 'CAST(scoped_permissions AS TEXT)' if 'scoped_permissions' in columns else 'NULL'
    name = 'name' if 'name' in columns else 'NULL'
    return (f'SELECT id, {name}, CAST(permissions AS TEXT), {scoped}, inherits_from, is_system '
            f'FROM "{TABLE}" ORDER BY id')


def _changes(rows):
    """(column values, id) per role to rewrite, every row read before the first write."""
    roles = {row_id: {'name': name, 'permissions': _permissions(permissions), 'scoped': _scoped(scoped),
                      'parent': parent, 'system': bool(system)}
             for row_id, name, permissions, scoped, parent, system in rows}
    for role_id, permissions, scoped in list(detached(roles)):
        role, values = roles[role_id], {}
        if permissions is not None:
            values['permissions'] = json.dumps(permissions)
        if scoped is not None:
            values['scoped_permissions'] = json.dumps(scoped) if scoped else None
        gained = [p for p in permissions or [] if p not in role['permissions']]
        logger.info(f"[206] role {role['name']!r} (#{role_id}): no longer under {roles[role['parent']]['name']!r}, "
                    f"now holds itself {', '.join(gained) or 'nothing more'}")
        yield values, role_id


def _upgrade_sqlite(conn):
    columns = {row[1] for row in conn.execute(f'PRAGMA table_info("{TABLE}")')}
    if not NEEDED <= columns:
        return
    for values, role_id in list(_changes(conn.execute(_select(columns)).fetchall())):
        sets = ''.join(f'{column} = ?, ' for column in values)
        conn.execute(f'UPDATE "{TABLE}" SET {sets}inherits_from = NULL WHERE id = ?', [*values.values(), role_id])
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    columns = ({c['name'] for c in inspector.get_columns(TABLE)}
               if TABLE in inspector.get_table_names() else set())
    if not NEEDED <= columns:
        return
    for values, role_id in list(_changes(conn.execute(text(_select(columns))).fetchall())):
        sets = ''.join(f'{column} = CAST(:{column} AS JSON), ' for column in values)
        conn.execute(text(f'UPDATE "{TABLE}" SET {sets}inherits_from = NULL WHERE id = :role_id'),
                     {**values, 'role_id': role_id})


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: the roles keep the permissions they hold themselves."""
    pass
