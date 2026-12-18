"""Upgrade step 201: a read:cas limited beside write:cas is stored as held on every CA (#504).

write:cas is held on every CA and reads every CA, so a read:cas in ``scoped_permissions`` beside
it limits nothing: it moves to ``permissions``, the CA rows staying. Row by row on custom roles
and groups, the holder's own lists only (an inherited write:cas is not followed). The rule is
written here, not imported, so the step stays what it was. Idempotent, dual-backend.
"""
import json
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

TABLES = (('pro_custom_roles', 'role'), ('groups', 'group'))


def _as_list(value):
    """A JSON column as stored: a list, JSON text, or JSON text encoded twice."""
    while isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return [p for p in value if isinstance(p, str)] if isinstance(value, list) else []


def folded(permissions, scoped):
    """(permissions, scoped) to store, or None when the row is left as it is."""
    permissions, scoped = _as_list(permissions), _as_list(scoped)
    # A stored wildcard is never granted to a role or a group: it widens nothing
    if 'read:cas' not in scoped or 'write:cas' not in permissions:
        return None
    return (permissions if 'read:cas' in permissions else permissions + ['read:cas'],
            [p for p in scoped if p != 'read:cas'])


def _name(columns):
    # A partial schema (an old or a test database) may lack the name: the log line then says None
    return 'name' if 'name' in columns else 'NULL'


def _changes(rows, kind, table):
    for row_id, name, permissions, scoped in rows:
        moved = folded(permissions, scoped)
        if moved is not None:
            logger.info(f"[201] {kind} {name!r} (#{row_id}): read:cas limited beside write:cas normalised "
                        f"to every CA ({table})")
            yield row_id, json.dumps(moved[0]), json.dumps(moved[1]) if moved[1] else None


def _upgrade_sqlite(conn):
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for table, kind in TABLES:
        columns = {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')} if table in tables else set()
        if not {'permissions', 'scoped_permissions'} <= columns:
            continue
        rows = conn.execute(f'SELECT id, {_name(columns)}, permissions, scoped_permissions FROM "{table}" '
                            'WHERE scoped_permissions IS NOT NULL').fetchall()
        conn.executemany(f'UPDATE "{table}" SET permissions = ?, scoped_permissions = ? WHERE id = ?',
                         [(p, s, i) for i, p, s in _changes(rows, kind, table)])
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    for table, kind in TABLES:
        columns = {c['name'] for c in inspector.get_columns(table)} if table in tables else set()
        if not {'permissions', 'scoped_permissions'} <= columns:
            continue
        rows = conn.execute(text(f'SELECT id, {_name(columns)}, permissions, scoped_permissions FROM "{table}" '
                                 'WHERE scoped_permissions IS NOT NULL')).fetchall()
        for row_id, permissions, scoped in _changes(rows, kind, table):
            conn.execute(text(f'UPDATE "{table}" SET permissions = CAST(:p AS JSON), '
                              'scoped_permissions = CAST(:s AS JSON) WHERE id = :i'),
                         {'p': permissions, 's': scoped, 'i': row_id})


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: the limit removed had no effect beside write:cas."""
    pass
