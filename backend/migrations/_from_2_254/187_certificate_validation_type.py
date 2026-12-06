"""Upgrade step 187: certificates.validation_type (#477) and its index.

dv, ov, iv or ev read from each stored certificate's CA/B Forum policy OID, here once in batches
of _BATCH rows keyed on id, then by the listener on Certificate.crt at every write. A row that
cannot be read, or names no single type, stays NULL. A second run only reads the NULL rows again.
The highest id present before the backfill is noted in system_config for the catch-up task, which
reads the rows a node older than 3.7 inserts above it during an HA rolling update.
Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import sqlite3

pg_compatible = True

CERTS = 'certificates'
COLUMN = 'validation_type'
INDEX = 'ix_certificates_validation_type'
DDL = f"ALTER TABLE {CERTS} ADD COLUMN {COLUMN} VARCHAR(2)"
CREATE_INDEX = f"CREATE INDEX IF NOT EXISTS {INDEX} ON {CERTS} ({COLUMN})"
_LEFT = f"{CERTS} WHERE crt IS NOT NULL AND crt <> '' AND {COLUMN} IS NULL"
_PENDING = "SELECT id, crt FROM " + _LEFT + " AND id > {cursor} ORDER BY id"
_COUNT = "SELECT COUNT(*) FROM " + _LEFT
_BATCH = 500
SETTINGS = 'system_config'
CURSOR_KEY = 'validation_type_catch_up_after_id'  # services.validation_type_catch_up.CURSOR_KEY
_TOP = f"SELECT COALESCE(MAX(id), 0) FROM {CERTS}"


def _values(rows):
    """(validation_type, id) of the rows whose certificate names a type."""
    import base64
    from cryptography import x509
    from utils.qc_statements import certificate_validation_type
    out = []
    for row_id, crt in rows:
        try:
            kind = certificate_validation_type(x509.load_pem_x509_certificate(base64.b64decode(crt)))
        except Exception:
            continue  # unreadable rows stay NULL, as the write path leaves them
        if kind:
            out.append((kind, row_id))
    return out


def _backfill(fetch, write, total):
    """Batches of _BATCH rows, keyed on id so a row that names no type is read once per run."""
    from migrations._from_2_254 import Progress
    progress = Progress('step 187_certificate_validation_type', total)
    cursor = done = 0
    while True:
        rows = fetch(cursor)
        if not rows:
            return
        cursor = rows[-1][0]
        values = _values(rows)
        if values:
            write(values)
        done += len(rows)
        progress(done)


def _upgrade_sqlite(conn):
    columns = {row[1] for row in conn.execute(f"PRAGMA table_info({CERTS})")}
    if not columns:
        return
    if COLUMN not in columns:
        conn.execute(DDL)
    top = conn.execute(_TOP).fetchone()[0]
    _backfill(
        lambda c: conn.execute(_PENDING.format(cursor=int(c)) + f" LIMIT {_BATCH}").fetchall(),
        lambda values: conn.executemany(f"UPDATE {CERTS} SET {COLUMN} = ? WHERE id = ?", values),
        conn.execute(_COUNT).fetchone()[0])
    conn.execute(CREATE_INDEX)
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (SETTINGS,)).fetchone():
        noted = conn.execute(f"SELECT 1 FROM {SETTINGS} WHERE key = ?", (CURSOR_KEY,)).fetchone()
        conn.execute(f"UPDATE {SETTINGS} SET value = ? WHERE key = ?" if noted
                     else f"INSERT INTO {SETTINGS} (value, key) VALUES (?, ?)", (str(top), CURSOR_KEY))
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import bindparam, inspect, text
    inspector = inspect(conn)
    if CERTS not in inspector.get_table_names():
        return
    if COLUMN not in {c['name'] for c in inspector.get_columns(CERTS)}:
        conn.execute(text(DDL))
    top = conn.execute(text(_TOP)).scalar()
    update = text(f"UPDATE {CERTS} SET {COLUMN} = :kind WHERE id = :id").bindparams(
        bindparam('kind'), bindparam('id'))
    _backfill(
        lambda c: conn.execute(text(_PENDING.format(cursor=int(c)) + f" LIMIT {_BATCH}")).fetchall(),
        lambda values: conn.execute(update, [{'kind': k, 'id': i} for k, i in values]),
        conn.execute(text(_COUNT)).scalar())
    conn.execute(text(CREATE_INDEX))
    if SETTINGS in inspector.get_table_names():
        noted = conn.execute(text(f"SELECT 1 FROM {SETTINGS} WHERE key = :k"), {'k': CURSOR_KEY}).first()
        conn.execute(text(f"UPDATE {SETTINGS} SET value = :v WHERE key = :k" if noted
                          else f"INSERT INTO {SETTINGS} (value, key) VALUES (:v, :k)"),
                     {'v': str(top), 'k': CURSOR_KEY})


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: the column and the index are harmless to older versions."""
    pass
