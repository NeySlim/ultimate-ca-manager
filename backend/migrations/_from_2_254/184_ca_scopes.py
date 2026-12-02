"""Upgrade step 184: permissions limited to some CAs (issue #464).

Adds ``scoped_permissions`` to custom roles and groups, the tables naming the CAs they are
limited to, ``approval_requests.ca_id`` filled from each request's data as ``stored_ca`` reads
it, and the system row of the built-in role ``none``. Only adds: a 3.4 node ignores all of it
and so grants a limited permission nowhere. Idempotent, dual-backend.
"""
import json
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

COLUMNS = (('pro_custom_roles', 'scoped_permissions', 'JSON'),
           ('groups', 'scoped_permissions', 'JSON'),
           ('approval_requests', 'ca_id', 'INTEGER'))
SCOPE_TABLES = (('custom_role_ca_scopes', 'role_id', 'pro_custom_roles'),
                ('group_ca_scopes', 'group_id', 'groups'))
TABLE = (
    "CREATE TABLE IF NOT EXISTS {table} ("
    "id {serial} NOT NULL, {holder} INTEGER NOT NULL, ca_id INTEGER NOT NULL, PRIMARY KEY (id), "
    "CONSTRAINT uq_{table} UNIQUE ({holder}, ca_id), "
    "FOREIGN KEY({holder}) REFERENCES \"{parent}\" (id) ON DELETE CASCADE, "
    "FOREIGN KEY(ca_id) REFERENCES certificate_authorities (id) ON DELETE CASCADE)"
)
INDEXES = ("CREATE INDEX IF NOT EXISTS ix_custom_role_ca_scopes_ca_id ON custom_role_ca_scopes (ca_id)",
           "CREATE INDEX IF NOT EXISTS ix_group_ca_scopes_ca_id ON group_ca_scopes (ca_id)",
           "CREATE INDEX IF NOT EXISTS ix_approval_requests_ca_id ON approval_requests (ca_id)")

NONE_ROLE = ('No access', 'No permission of its own: a custom role or groups grant them')


def _as_id(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isascii() and value.strip().isdecimal():
        return int(value.strip())
    return None


def request_ca(raw, by_refid, ids):
    """The CA id ``stored_ca`` reads from a request's data: its refid first, else an id or a
    reference; None when it names none or one that is gone."""
    try:
        data = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get('ca_refid'):
        return by_refid.get(str(data['ca_refid']))
    ref = data.get('ca_id')
    if ref is None or isinstance(ref, bool):
        return None
    number = _as_id(ref)
    if number is not None:
        return number if number in ids else None
    return by_refid.get(str(ref))


# Revoking a CA or a cross-certificate is global (study 3.6): such a request names no CA
NOT_GLOBAL = "request_type NOT IN ('ca_revocation', 'cross_revocation')"


def _fill_requests(rows, cas):
    """(request id, CA id) for each request whose data names a CA still present."""
    by_refid = {refid: ca_id for ca_id, refid in cas}
    ids = set(by_refid.values())
    for request_id, raw in rows:
        found = request_ca(raw, by_refid, ids)
        if found is not None:
            yield request_id, found


# --- SQLite -----------------------------------------------------------------

def _upgrade_sqlite(conn):
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for table, column, kind in COLUMNS:
        if table in tables and column not in {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')}:
            conn.execute(f'ALTER TABLE "{table}" ADD COLUMN {column} {kind}')
    if {'pro_custom_roles', 'groups', 'certificate_authorities'} <= tables:
        for table, holder, parent in SCOPE_TABLES:
            conn.execute(TABLE.format(table=table, serial='INTEGER', holder=holder, parent=parent))
        conn.execute(INDEXES[0])
        conn.execute(INDEXES[1])
    if 'approval_requests' in tables:
        conn.execute(INDEXES[2])
        if 'certificate_authorities' in tables:
            pending = conn.execute(
                "SELECT id, request_data FROM approval_requests WHERE ca_id IS NULL AND " + NOT_GLOBAL).fetchall()
            cas = conn.execute("SELECT id, refid FROM certificate_authorities").fetchall()
            conn.executemany("UPDATE approval_requests SET ca_id = ? WHERE id = ?",
                             [(ca_id, request_id) for request_id, ca_id in _fill_requests(pending, cas)])
    # Seeded with the other system roles on an empty table: added only beside them
    if 'pro_custom_roles' in tables and conn.execute("SELECT COUNT(*) FROM pro_custom_roles").fetchone()[0] \
            and not conn.execute("SELECT 1 FROM pro_custom_roles WHERE name = ?", NONE_ROLE[:1]).fetchone():
        conn.execute("INSERT INTO pro_custom_roles (name, description, permissions, is_system, created_at, "
                     "updated_at) VALUES (?, ?, '[]', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)", NONE_ROLE)
    conn.commit()
    logger.info("[184] CA scopes (SQLite)")


# --- PostgreSQL ---------------------------------------------------------------

def _upgrade_pg(conn):
    from sqlalchemy import inspect, text

    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    for table, column, kind in COLUMNS:
        if table in tables and column not in {c['name'] for c in inspector.get_columns(table)}:
            conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN {column} {kind}'))
    if {'pro_custom_roles', 'groups', 'certificate_authorities'} <= tables:
        for table, holder, parent in SCOPE_TABLES:
            conn.execute(text(TABLE.format(table=table, serial='SERIAL', holder=holder, parent=parent)))
        conn.execute(text(INDEXES[0]))
        conn.execute(text(INDEXES[1]))
    if 'approval_requests' in tables:
        conn.execute(text(INDEXES[2]))
        if 'certificate_authorities' in tables:
            pending = conn.execute(text(
                "SELECT id, request_data FROM approval_requests WHERE ca_id IS NULL AND " + NOT_GLOBAL)).fetchall()
            cas = conn.execute(text("SELECT id, refid FROM certificate_authorities")).fetchall()
            for request_id, ca_id in _fill_requests(pending, cas):
                conn.execute(text("UPDATE approval_requests SET ca_id = :c WHERE id = :i"),
                             {'c': ca_id, 'i': request_id})
    if 'pro_custom_roles' in tables and conn.execute(text("SELECT COUNT(*) FROM pro_custom_roles")).scalar() \
            and not conn.execute(text("SELECT 1 FROM pro_custom_roles WHERE name = :n"),
                                 {'n': NONE_ROLE[0]}).first():
        conn.execute(text("INSERT INTO pro_custom_roles (name, description, permissions, is_system, created_at, "
                          "updated_at) VALUES (:n, :d, CAST('[]' AS JSON), true, now(), now())"),
                     {'n': NONE_ROLE[0], 'd': NONE_ROLE[1]})
    logger.info("[184] CA scopes (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: 3.4 ignores the columns and tables, so a limited permission grants nothing."""
    pass
