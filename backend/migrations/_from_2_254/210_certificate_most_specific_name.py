"""Upgrade step 210: certificates.subject_cn holds the most specific CN of the subject.

Until 3.12 the ACME, SCEP, CSR, Microsoft CA and plain import paths stored the first CN of a subject with
several (`CN=Users` in `DC=example,CN=Users,CN=Alice`), where the lists show the last one. Those rows only
are rewritten, from the stored subject: one read of the table in SQL, no certificate parsed, and a row whose
name is no CN of its subject keeps it. Idempotent, dual-backend (SQLite + PostgreSQL).
"""
import sqlite3

pg_compatible = True

_BATCH = 500
# Several CNs, of which subject_cn is not already the first of the string, the most specific one (RFC 4514 s2.1)
_WRONG = ("SELECT id, subject, subject_cn FROM certificates WHERE id > {cursor} AND subject LIKE '%CN=%CN=%' "
          "AND subject_cn <> '' AND substr(subject, 1, length(subject_cn) + 4) <> 'CN=' || subject_cn || ',' "
          "ORDER BY id LIMIT " + str(_BATCH))
WIDTH = 255


def _names(rows):
    """(subject_cn, id) for the rows holding another CN of their subject than its most specific one."""
    from utils.dn_parse import stored_dn_attributes
    out = []
    for row_id, subject, current in rows:
        names = stored_dn_attributes(subject, ('cn', '2.5.4.3'))
        if names and names[0] and current != names[0] and current in names:
            out.append((names[0][:WIDTH], row_id))
    return out


def _rename(fetch, write):
    cursor = 0
    while rows := fetch(_WRONG.format(cursor=int(cursor))):
        cursor = rows[-1][0]
        names = _names(rows)
        if names:
            write(names)


def _upgrade_sqlite(conn):
    if not {'subject', 'subject_cn'} <= {row[1] for row in conn.execute("PRAGMA table_info(certificates)")}:
        return
    _rename(lambda sql: conn.execute(sql).fetchall(),
            lambda names: conn.executemany("UPDATE certificates SET subject_cn = ? WHERE id = ?", names))
    conn.commit()


def _upgrade_pg(conn):
    from sqlalchemy import inspect, text
    if 'certificates' not in inspect(conn).get_table_names():
        return
    update = text("UPDATE certificates SET subject_cn = :name WHERE id = :id")
    _rename(lambda sql: conn.execute(text(sql)).fetchall(),
            lambda names: conn.execute(update, [{'name': n, 'id': i} for n, i in names]))


def upgrade(conn):
    if isinstance(conn, sqlite3.Connection):
        _upgrade_sqlite(conn)
    else:
        _upgrade_pg(conn)


def downgrade(conn):
    """No downgrade: an older version reads the name as it is."""
    pass
