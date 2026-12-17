"""Upgrade step 197: a certificate id is never handed out again (#503).

SQLite gave a new certificate (or CSR) the id of the last one deleted, and the audit entries
of the old one then read as the history of the newcomer. The table is rebuilt with
AUTOINCREMENT from its own stored DDL, as steps 150 and 183 did; on both backends the id
counter then starts above every id a surviving row still names.
"""
import importlib
import logging
import re
import sqlite3

logger = logging.getLogger(__name__)
pg_compatible = True

_150 = importlib.import_module('migrations._from_2_254.150_users_id_never_reused')
_183 = importlib.import_module('migrations._from_2_254.183_ca_template_ids_never_reused')

TABLE = 'certificates'
SCRATCH = '_certificates_s197'
# Columns that keep a certificate id, with a foreign key or without one
REFERENCES = (
    ('certificates', 'related_certificate_id'), ('acme_orders', 'certificate_id'),
    ('acme_client_orders', 'certificate_id'), ('acme_client_orders', 'source_certificate_id'),
    ('msca_requests', 'cert_id'), ('msca_requests', 'csr_id'), ('est_signer_certs', 'certificate_id'),
    ('scep_ra_certs', 'certificate_id'), ('discovered_certificates', 'ucm_certificate_id'),
    ('deploy_bindings', 'certificate_id'), ('deploy_bindings', 'attention_successor_id'),
    ('approval_requests', 'certificate_id'), ('revoked_serials', 'certificate_id'),
    ('key_recovery_requests', 'cert_id'),
)
REQUEST_KEYS = ('certificate_id', 'csr_id')
AUDIT_TYPES = ('certificate', 'csr')
# Settings naming a certificate by its number, in the value or in the key (services/backup/manifest.py)
_SETTING_VALUE = re.compile(r'acme_public_tls_cert_id|ocsp_responder_cert_\d+')
_SETTING_KEY = re.compile(r'cert_scts_(\d+)')


def _ids_in_settings(rows):
    for key, value in rows:
        named = _SETTING_KEY.fullmatch(key or '')
        found = (_183._as_id(named.group(1)) if named
                 else _183._as_id(value) if _SETTING_VALUE.fullmatch(key or '') else None)
        if found is not None:
            yield found


def _highest_named(scalar, rows, has_column):
    """The highest certificate id the database still names anywhere (0 if none)."""
    highest = scalar(f"SELECT MAX(id) FROM {TABLE}") or 0
    for table, column in REFERENCES:
        if has_column(table, column):
            highest = max(highest, scalar(f"SELECT MAX({column}) FROM {table}") or 0)
    if has_column('approval_requests', 'request_data'):
        highest = max([highest, *_183._ids_in_requests(
            rows("SELECT request_data FROM approval_requests"), REQUEST_KEYS)])
    if has_column('system_config', 'key'):
        highest = max([highest, *_ids_in_settings(rows("SELECT key, value FROM system_config"))])
    if has_column('audit_logs', 'resource_id') and has_column('audit_logs', 'resource_type'):
        types = ', '.join(f"'{t}'" for t in AUDIT_TYPES)
        highest = max([highest, *_183._ids_in_audit(rows(
            f"SELECT resource_id FROM audit_logs WHERE resource_type IN ({types})"))])
    return int(highest)


# --- SQLite -----------------------------------------------------------------

def autoincrement_ddl(sql, name):
    """``sql`` (the stored CREATE TABLE) renamed to ``name``, its id in AUTOINCREMENT; a shape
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
        raise RuntimeError(f'[197] no INTEGER id column in the DDL of {TABLE}')
    return f'CREATE TABLE {name} (' + ','.join(items) + sql[close_at:]


def _shape(conn, table):
    return [row[1:] for row in conn.execute(f'PRAGMA table_info("{table}")')]


def _foreign_key_faults(conn):
    return sorted(map(tuple, conn.execute('PRAGMA foreign_key_check')))


def _rebuild_sqlite(conn, sql):
    dependents = [row[0] for row in conn.execute(
        "SELECT sql FROM sqlite_master WHERE tbl_name = ? AND type IN ('index', 'trigger') "
        "AND sql IS NOT NULL ORDER BY type, name", (TABLE,))]
    faults = _foreign_key_faults(conn)
    conn.execute(f'DROP TABLE IF EXISTS {SCRATCH}')
    conn.execute(autoincrement_ddl(sql, SCRATCH))
    if _shape(conn, SCRATCH) != _shape(conn, TABLE):
        raise RuntimeError(f'[197] the rebuilt {TABLE} table would not have the same columns')
    columns = ', '.join(f'"{row[0]}"' for row in _shape(conn, TABLE))
    conn.execute(f'INSERT INTO {SCRATCH} ({columns}) SELECT {columns} FROM {TABLE}')
    conn.execute(f'DROP TABLE {TABLE}')
    conn.execute(f'ALTER TABLE {SCRATCH} RENAME TO {TABLE}')
    _recreate_dependents(conn, dependents)
    # Same ids, same rows: every reference resolves as it did (an orphan left before stays one)
    if _foreign_key_faults(conn) != faults:
        raise RuntimeError(f'[197] the rebuilt {TABLE} table would break a foreign key')


def _recreate_dependents(conn, statements):
    for statement in statements:
        conn.execute(statement)


def _seed_sqlite(conn):
    def has_column(table, column):
        return any(row[1] == column for row in conn.execute(f'PRAGMA table_info("{table}")'))

    seed = _highest_named(lambda q: conn.execute(q).fetchone()[0], lambda q: conn.execute(q).fetchall(),
                          has_column)
    current = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (TABLE,)).fetchone()
    if current is None:
        conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (TABLE, seed))
    elif current[0] < seed:
        conn.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = ?", (seed, TABLE))


def _upgrade_sqlite(conn):
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (TABLE,)).fetchone()
    if row is None:
        return
    rebuild = 'AUTOINCREMENT' not in row[0].upper()
    # PRAGMA foreign_keys is ignored inside a transaction: switched off before it, so
    # dropping the old table neither cascades nor fails, and put back after it
    if conn.in_transaction:
        conn.commit()
    enforced = conn.execute('PRAGMA foreign_keys').fetchone()[0]
    conn.execute('PRAGMA foreign_keys = OFF')
    try:
        conn.execute('BEGIN IMMEDIATE')
        try:
            if rebuild:
                _rebuild_sqlite(conn, row[0])
            _seed_sqlite(conn)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    finally:
        conn.execute(f'PRAGMA foreign_keys = {"ON" if enforced else "OFF"}')
    logger.info("[197] certificate ids never reused (SQLite%s)", ', table rebuilt' if rebuild else '')


# --- PostgreSQL ---------------------------------------------------------------

def _upgrade_pg(conn):
    """A sequence never goes back; it is only moved above the ids rows still name."""
    from sqlalchemy import inspect, text

    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    if TABLE not in tables:
        return
    sequence = conn.execute(text("SELECT pg_get_serial_sequence(:t, 'id')"), {'t': TABLE}).scalar()
    if not sequence:
        logger.warning("[197] certificates.id owns no sequence, left as it is (PostgreSQL)")
        return
    columns = {}

    def has_column(table, column):
        if table not in tables:
            return False
        if table not in columns:
            columns[table] = {c['name'] for c in inspector.get_columns(table)}
        return column in columns[table]

    seed = _highest_named(lambda q: conn.execute(text(q)).scalar(),
                          lambda q: conn.execute(text(q)).fetchall(), has_column)
    current = conn.execute(text("SELECT pg_sequence_last_value(CAST(:s AS regclass))"),
                           {'s': sequence}).scalar() or 0
    if seed > current:
        conn.execute(text("SELECT setval(CAST(:s AS regclass), :n, true)"), {'s': sequence, 'n': seed})
    logger.info("[197] certificate ids never reused (PostgreSQL)")


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: going back would hand deleted ids out again."""
    pass
