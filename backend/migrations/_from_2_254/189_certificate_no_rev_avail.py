"""Upgrade step 189: certificates.no_rev_avail read from each stored certificate (#477).

Step 188 adds the column false; a certificate imported before 3.7 that carries noRevAvail (RFC 9608)
is set true here, in batches of _BATCH rows keyed on id, then by the listener on Certificate.crt at
every write. A row that cannot be read stays false. Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import sqlite3

pg_compatible = True

CERTS = 'certificates'
COLUMN = 'no_rev_avail'
_PENDING = (f"SELECT id, crt FROM {CERTS} WHERE crt IS NOT NULL AND crt <> '' AND id > {{cursor}} "
            f"ORDER BY id")
_COUNT = f"SELECT COUNT(*) FROM {CERTS} WHERE crt IS NOT NULL AND crt <> ''"
_BATCH = 500


def _carrying(rows):
    """The ids of the rows whose certificate carries noRevAvail."""
    import base64
    from cryptography import x509
    from utils.ca_pointer_extensions import carries_no_rev_avail
    out = []
    for row_id, crt in rows:
        try:
            if carries_no_rev_avail(x509.load_pem_x509_certificate(base64.b64decode(crt))):
                out.append(row_id)
        except Exception:
            continue  # unreadable rows stay false, as the write path leaves them
    return out


def _backfill(fetch, write, total):
    from migrations._from_2_254 import Progress
    progress = Progress('step 189_certificate_no_rev_avail', total)
    cursor = done = 0
    while True:
        rows = fetch(cursor)
        if not rows:
            return
        cursor = rows[-1][0]
        ids = _carrying(rows)
        if ids:
            write(ids)
        done += len(rows)
        progress(done)


def _upgrade_sqlite(conn):
    if COLUMN not in {row[1] for row in conn.execute(f"PRAGMA table_info({CERTS})")}:
        return
    _backfill(
        lambda c: conn.execute(_PENDING.format(cursor=int(c)) + f" LIMIT {_BATCH}").fetchall(),
        lambda ids: conn.executemany(f"UPDATE {CERTS} SET {COLUMN} = 1 WHERE id = ?", [(i,) for i in ids]),
        conn.execute(_COUNT).fetchone()[0])
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import bindparam, inspect, text
    inspector = inspect(conn)
    if CERTS not in inspector.get_table_names() or COLUMN not in {c['name'] for c in inspector.get_columns(CERTS)}:
        return
    update = text(f"UPDATE {CERTS} SET {COLUMN} = TRUE WHERE id = :id").bindparams(bindparam('id'))
    _backfill(
        lambda c: conn.execute(text(_PENDING.format(cursor=int(c)) + f" LIMIT {_BATCH}")).fetchall(),
        lambda ids: conn.execute(update, [{'id': i} for i in ids]),
        conn.execute(text(_COUNT)).scalar())


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: the values are read from the certificates."""
    pass
