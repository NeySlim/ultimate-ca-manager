"""Upgrade step 183: a CA or template id is never handed out again.

SQLite gave a new CA (or template) the id of the last one deleted, and a pending approval
request naming that id was then issued by the newcomer. Each table is rebuilt with
AUTOINCREMENT from its own stored DDL, as step 150 did for users; on both backends the id
counter then starts above every id a surviving row still names.
"""
import importlib
import json
import logging
import re
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

_150 = importlib.import_module('migrations._from_2_254.150_users_id_never_reused')

# Above the int4 range a PostgreSQL serial cannot take it: not an id it handed out
_MAX_ID = 2 ** 31 - 1

# table -> (columns of other tables holding its id, request_data keys, audit resource_type)
TABLES = {
    'certificate_authorities': (
        (('ocsp_responses', 'ca_id'), ('certificate_policies', 'ca_id'), ('acme_domains', 'issuing_ca_id'),
         ('acme_local_domains', 'issuing_ca_id'), ('ca_cross_certificates', 'ca_id'),
         ('est_signer_certs', 'ca_id'), ('ca_previous_certificates', 'ca_id'), ('ca_template_pins', 'ca_id'),
         ('crl_metadata', 'ca_id'), ('crl_deploy_bindings', 'ca_id')),
        ('ca_id', 'target_ca_id'), 'ca'),
    'certificate_templates': (
        (('certificate_policies', 'template_id'), ('certificates', 'template_id'),
         ('ca_template_pins', 'template_id'), ('windows_profile_templates', 'template_id'),
         ('scep_profiles', 'template_id')),
        ('template_id',), 'template'),
}


def _scratch(table):
    return f'_{table}_s183'


def _as_id(value):
    """An id a stored value names: an int, or a decimal string; else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and value.strip().isascii() and value.strip().isdigit():
        value = int(value.strip())
    return value if isinstance(value, int) and 0 < value <= _MAX_ID else None


def _ids_in_requests(rows, keys):
    for (raw,) in rows:
        try:
            data = json.loads(raw) if raw else {}
        except (TypeError, ValueError):
            continue
        if isinstance(data, dict):
            for key in keys:
                found = _as_id(data.get(key))
                if found is not None:
                    yield found


def _ids_in_audit(rows):
    for (value,) in rows:
        for part in (value or '').split(','):
            found = _as_id(part)
            if found is not None:
                yield found


# Settings naming a CA by its number, in the value or in the key (services/backup/manifest.py)
_CA_SETTING_VALUES = ('scep_ca_id', 'acme.issuing_ca_id')
_CA_SETTING_KEY = re.compile(r'(?:ocsp_responder_cert|scep_challenge|ca_url_alias)_(\d+)(?:_generated_at)?')


def _ids_in_settings(rows):
    for key, value in rows:
        named = _CA_SETTING_KEY.fullmatch(key or '')
        found = _as_id(named.group(1)) if named else _as_id(value) if key in _CA_SETTING_VALUES else None
        if found is not None:
            yield found


def _highest_named(table, scalar, rows, has_column):
    """The highest id of *table* the database still names anywhere (0 if none)."""
    references, keys, resource_type = TABLES[table]
    highest = scalar(f"SELECT MAX(id) FROM {table}") or 0
    for other, column in references:
        if has_column(other, column):
            highest = max(highest, scalar(f"SELECT MAX({column}) FROM {other}") or 0)
    if has_column('approval_requests', 'request_data'):
        highest = max([highest, *_ids_in_requests(rows("SELECT request_data FROM approval_requests"), keys)])
    if table == 'certificate_authorities' and has_column('system_config', 'key'):
        highest = max([highest, *_ids_in_settings(rows("SELECT key, value FROM system_config"))])
    if has_column('audit_logs', 'resource_id') and has_column('audit_logs', 'resource_type'):
        highest = max([highest, *_ids_in_audit(rows(
            f"SELECT resource_id FROM audit_logs WHERE resource_type = '{resource_type}'"))])
    return int(highest)


# --- SQLite -----------------------------------------------------------------

def autoincrement_ddl(sql, name):
    """``sql`` (a stored CREATE TABLE) renamed to ``name``, its id in AUTOINCREMENT; a shape
    this does not recognise raises."""
    open_at, close_at = sql.index('('), sql.rindex(')')
    items, seen_id = [], False
    for item in _150._split_top_level(sql[open_at + 1:close_at]):
        if _150._TABLE_PK.match(item):
            continue
        if _150._ID_COLUMN.match(item):
            seen_id = True
            not_null = ' NOT NULL' if re.search(r'\bNOT\s+NULL\b', item, re.I) else ''
            item = f'\n    id INTEGER{not_null} PRIMARY KEY AUTOINCREMENT'
        items.append(item)
    if not seen_id:
        raise RuntimeError(f'[183] no INTEGER id column in the DDL of {name}')
    return f'CREATE TABLE {name} (' + ','.join(items) + sql[close_at:]


def _shape(conn, table):
    return [row[1:] for row in conn.execute(f'PRAGMA table_info("{table}")')]


def _rebuild_sqlite(conn, table, sql):
    scratch = _scratch(table)
    dependents = [row[0] for row in conn.execute(
        "SELECT sql FROM sqlite_master WHERE tbl_name = ? AND type IN ('index', 'trigger') "
        "AND sql IS NOT NULL ORDER BY type, name", (table,))]
    conn.execute(f'DROP TABLE IF EXISTS {scratch}')
    conn.execute(autoincrement_ddl(sql, scratch))
    if _shape(conn, scratch) != _shape(conn, table):
        raise RuntimeError(f'[183] the rebuilt {table} table would not have the same columns')
    columns = ', '.join(f'"{row[0]}"' for row in _shape(conn, table))
    conn.execute(f'INSERT INTO {scratch} ({columns}) SELECT {columns} FROM {table}')
    conn.execute(f'DROP TABLE {table}')
    conn.execute(f'ALTER TABLE {scratch} RENAME TO {table}')
    _recreate_dependents(conn, dependents)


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
    logger.info("[183] CA and template ids never reused (SQLite%s)",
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
            logger.warning("[183] %s.id owns no sequence, left as it is (PostgreSQL)", table)
            continue
        seed = _highest_named(table, lambda q: conn.execute(text(q)).scalar(),
                              lambda q: conn.execute(text(q)).fetchall(), has_column)
        current = conn.execute(text("SELECT pg_sequence_last_value(CAST(:s AS regclass))"),
                               {'s': sequence}).scalar() or 0
        if seed > current:
            conn.execute(text("SELECT setval(CAST(:s AS regclass), :n, true)"), {'s': sequence, 'n': seed})
    logger.info("[183] CA and template ids never reused (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: going back would hand deleted ids out again."""
    pass
