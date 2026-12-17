"""Upgrade step 199: an SSH CA, SSH certificate or SSH host id is never handed out again (#503).

SQLite gave a new row the id of the last one deleted, and the audit entries of the old one then
read as the history of the newcomer. Each table is rebuilt with AUTOINCREMENT from its own stored
DDL, as steps 183 and 197 did; on both backends the id counter then starts above every id a
surviving row still names.
"""
import importlib
import json
import logging
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

_150 = importlib.import_module('migrations._from_2_254.150_users_id_never_reused')
_183 = importlib.import_module('migrations._from_2_254.183_ca_template_ids_never_reused')

# Half the int4 range, as for restored audit ids (services/backup/restore/audit_ids.py): a floor
# above it is not applied, so a stray value cannot bring a PostgreSQL sequence to its end
ID_LIMIT = 2 ** 30

# table -> (columns of other tables holding its id, audit resource_type)
TABLES = {
    'ssh_cas': (
        (('ssh_certificates', 'ssh_ca_id'), ('ssh_krls', 'ssh_ca_id'), ('ssh_revocation_tombstones', 'ssh_ca_id'),
         ('ssh_hosts', 'ssh_ca_id'), ('ssh_host_enrollment_tokens', 'ssh_ca_id')),
        'ssh_ca'),
    'ssh_certificates': ((('ssh_hosts', 'certificate_id'),), 'ssh_certificate'),
    'ssh_hosts': ((('ssh_host_enrollment_tokens', 'used_by_host_id'),), 'ssh_host'),
}
# The groups step 168 left for the next start to report (utils/ssh_serials.py MARKED_KEY)
MARKED_KEY = 'ssh_serial_duplicates_marked'


def _scratch(table):
    return f'_{table}_s199'


def _ids_in_marked(table, rows):
    """The ids of *table* the stored duplicate groups name: the CA of a group, or its certificates."""
    for (raw,) in rows:
        try:
            entries = json.loads(raw) if raw else []
        except (TypeError, ValueError):
            continue
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            if table == 'ssh_cas':
                named = [entry.get('ssh_ca_id')]
            elif table == 'ssh_certificates':
                ids, pairs = entry.get('ids'), entry.get('revoked')
                named = list(ids) if isinstance(ids, list) else []
                named += [i for pair in (pairs if isinstance(pairs, list) else []) if isinstance(pair, list)
                          for i in pair]
            else:
                named = []
            for value in named:
                found = _183._as_id(value)
                if found is not None:
                    yield found


def _highest_named(table, scalar, rows, has_column, *, warn=True):
    """The highest id of *table* the database still names anywhere, up to ID_LIMIT (0 if none);
    *warn* False leaves an id beyond the limit to the caller's own report."""
    references, resource_type = TABLES[table]
    named, beyond = [], []
    for other, column in ((table, 'id'), *references):
        if has_column(other, column):
            named.append(scalar(f"SELECT MAX({column}) FROM {other} WHERE {column} <= {ID_LIMIT}") or 0)
            beyond.append(scalar(f"SELECT MAX({column}) FROM {other} WHERE {column} > {ID_LIMIT}") or 0)
    if has_column('audit_logs', 'resource_id') and has_column('audit_logs', 'resource_type'):
        named += _183._ids_in_audit(rows(
            f"SELECT resource_id FROM audit_logs WHERE resource_type = '{resource_type}'"))
    if has_column('system_config', 'key'):
        named += _ids_in_marked(table, rows(f"SELECT value FROM system_config WHERE key = '{MARKED_KEY}'"))
    beyond += [i for i in named if i > ID_LIMIT]
    if warn and max(beyond, default=0):
        logger.warning("[199] %s: id %d is named but beyond %d, not applied to the id counter",
                       table, max(beyond), ID_LIMIT)
    return int(max((i for i in named if i <= ID_LIMIT), default=0))


# --- SQLite -----------------------------------------------------------------

def autoincrement_ddl(sql, name):
    """``sql`` (a stored CREATE TABLE) renamed to ``name``, its id in AUTOINCREMENT."""
    return _183.autoincrement_ddl(sql, name)


def _shape(conn, table):
    return [row[1:] for row in conn.execute(f'PRAGMA table_info("{table}")')]


def _foreign_key_faults(conn):
    return sorted(map(tuple, conn.execute('PRAGMA foreign_key_check')))


def _rebuild_sqlite(conn, table, sql):
    scratch = _scratch(table)
    dependents = [row[0] for row in conn.execute(
        "SELECT sql FROM sqlite_master WHERE tbl_name = ? AND type IN ('index', 'trigger') "
        "AND sql IS NOT NULL ORDER BY type, name", (table,))]
    faults = _foreign_key_faults(conn)
    conn.execute(f'DROP TABLE IF EXISTS {scratch}')
    conn.execute(autoincrement_ddl(sql, scratch))
    if _shape(conn, scratch) != _shape(conn, table):
        raise RuntimeError(f'[199] the rebuilt {table} table would not have the same columns')
    columns = ', '.join(f'"{row[0]}"' for row in _shape(conn, table))
    conn.execute(f'INSERT INTO {scratch} ({columns}) SELECT {columns} FROM {table}')
    conn.execute(f'DROP TABLE {table}')
    conn.execute(f'ALTER TABLE {scratch} RENAME TO {table}')
    _recreate_dependents(conn, dependents)
    # Same ids, same rows: every reference resolves as it did (an orphan left before stays one)
    if _foreign_key_faults(conn) != faults:
        raise RuntimeError(f'[199] the rebuilt {table} table would break a foreign key')


def _recreate_dependents(conn, statements):
    for statement in statements:
        conn.execute(statement)


def _seed_sqlite(conn, table):
    def has_column(other, column):
        return any(row[1] == column for row in conn.execute(f'PRAGMA table_info("{other}")'))

    seed = _highest_named(table, lambda q: conn.execute(q).fetchone()[0],
                          lambda q: conn.execute(q).fetchall(), has_column)
    current = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (table,)).fetchone()
    if current is None:
        conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (table, seed))
    elif current[0] < seed:
        conn.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = ?", (seed, table))


def _upgrade_sqlite(conn):
    stored = {name: conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
                                 (name,)).fetchone() for name in TABLES}
    stored = {name: row[0] for name, row in stored.items() if row is not None}
    if not stored:
        return
    # PRAGMA foreign_keys is ignored inside a transaction: switched off before it, so
    # dropping an old table neither cascades nor fails, and put back after it
    if conn.in_transaction:
        conn.commit()
    enforced = conn.execute('PRAGMA foreign_keys').fetchone()[0]
    conn.execute('PRAGMA foreign_keys = OFF')
    rebuilt = []
    try:
        conn.execute('BEGIN IMMEDIATE')
        try:
            for table, sql in stored.items():
                if 'AUTOINCREMENT' not in sql.upper():
                    _rebuild_sqlite(conn, table, sql)
                    rebuilt.append(table)
            for table in stored:
                _seed_sqlite(conn, table)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    finally:
        conn.execute(f'PRAGMA foreign_keys = {"ON" if enforced else "OFF"}')
    logger.info("[199] SSH CA, certificate and host ids never reused (SQLite%s)",
                f", rebuilt: {', '.join(rebuilt)}" if rebuilt else '')


# --- PostgreSQL ---------------------------------------------------------------

def _upgrade_pg(conn):
    """A sequence never goes back; it is only moved above the ids rows still name."""
    from sqlalchemy import inspect, text

    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    columns = {}

    def has_column(other, column):
        if other not in tables:
            return False
        if other not in columns:
            columns[other] = {c['name'] for c in inspector.get_columns(other)}
        return column in columns[other]

    for table in TABLES:
        if table not in tables:
            continue
        sequence = conn.execute(text("SELECT pg_get_serial_sequence(:t, 'id')"), {'t': table}).scalar()
        if not sequence:
            logger.warning("[199] %s.id owns no sequence, left as it is (PostgreSQL)", table)
            continue
        seed = _highest_named(table, lambda q: conn.execute(text(q)).scalar(),
                              lambda q: conn.execute(text(q)).fetchall(), has_column)
        current = conn.execute(text("SELECT pg_sequence_last_value(CAST(:s AS regclass))"),
                               {'s': sequence}).scalar() or 0
        if seed > current:
            conn.execute(text("SELECT setval(CAST(:s AS regclass), :n, true)"), {'s': sequence, 'n': seed})
    logger.info("[199] SSH CA, certificate and host ids never reused (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: going back would hand deleted ids out again."""
    pass
