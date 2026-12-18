"""Keep each never-reused id counter above every id the restored rows still name (#503)."""
from typing import List

from sqlalchemy import inspect, text

from models import db
from services.backup.restore import id_floors

LIMIT_WARNING = ("{table}: the restored rows name ids up to {highest}; its id counter stops at "
                 "{limit}, so an id above it could still be handed out here")


def _floor(table):
    """The floor of *table*, its audit types read from helpers.AUDIT_TYPES when it runs.
    An SSH table also counts its ids beyond ID_LIMIT, which 199 leaves out: the report warns."""
    def floor(scalar, rows, has_column):
        from services.database_admin.helpers import AUDIT_TYPES
        types = AUDIT_TYPES.get(table, ())
        seeded = id_floors.SEEDED.get(table)
        highest = seeded(scalar, rows, has_column, types) if seeded else 0
        if seeded is None or table in id_floors.SSH_TABLES:
            highest = max(highest, id_floors.audit_floor(table, scalar, rows, has_column, types))
        return highest
    return floor


# The floors the upgrade steps seed the counters with, replayed as they are
FLOORS = {table: _floor(table) for table in id_floors.SEEDED}


def _raise(conn, table, seed) -> int:
    """The counter of *table* moved up to *seed*, never down; returns where it stands."""
    if conn.dialect.name == 'sqlite':
        current = conn.execute(text("SELECT seq FROM sqlite_sequence WHERE name = :t"), {'t': table}).scalar()
        if current is None:
            conn.execute(text("INSERT INTO sqlite_sequence (name, seq) VALUES (:t, :n)"), {'t': table, 'n': seed})
        elif current < seed:
            conn.execute(text("UPDATE sqlite_sequence SET seq = :n WHERE name = :t"), {'t': table, 'n': seed})
        return max(current or 0, seed)
    sequence = conn.execute(text("SELECT pg_get_serial_sequence(:t, 'id')"), {'t': table}).scalar()
    if not sequence:
        return seed
    current = conn.execute(text("SELECT pg_sequence_last_value(CAST(:s AS regclass))"),
                           {'s': sequence}).scalar() or 0
    if seed > current:
        # setval is not undone with the transaction: a failure leaves the counter raised, never lowered
        conn.execute(text("SELECT setval(CAST(:s AS regclass), :n, true)"), {'s': sequence, 'n': seed})
    return max(current, seed)


def raise_counter(table, seed) -> None:
    """One counter up to *seed* inside the restore's transaction."""
    _raise(db.session.connection(), table, seed)


def raise_past_archived_audit(entries) -> None:
    """Before a restore's first write, every counter of NEVER_REUSED_IDS past the ids the archive's
    audit entries name (at most ID_LIMIT): a row recreated under a new id never takes one of them."""
    from services.backup.restore.audit_ids import ID_LIMIT
    from services.database_admin.helpers import AUDIT_TYPES, NEVER_REUSED_IDS

    table_of = {kind: table for table in NEVER_REUSED_IDS for kind in AUDIT_TYPES.get(table, ())}
    highest = {}
    for entry in entries or ():
        table = table_of.get(entry.get('resource_type'))
        if table is None:
            continue
        for value in id_floors.ids_in_resource_id(entry.get('resource_id')):
            highest[table] = max(highest.get(table, 0), min(value, ID_LIMIT))
    if not highest:
        return
    conn = db.session.connection()
    tables = set(inspect(conn).get_table_names())
    for table, value in highest.items():
        if table in tables:
            _raise(conn, table, value)


def advance_counters() -> List[str]:
    """Every table of NEVER_REUSED_IDS past the ids named here, at most ID_LIMIT (an archive
    cannot bring a PostgreSQL sequence to the end of its range); returns the report's warnings."""
    from services.backup.restore.audit_ids import ID_LIMIT
    from services.database_admin.helpers import NEVER_REUSED_IDS

    db.session.flush()
    conn = db.session.connection()
    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    columns = {}

    def has_column(table, column):
        if table not in tables:
            return False
        if table not in columns:
            columns[table] = {c['name'] for c in inspector.get_columns(table)}
        return column in columns[table]

    warnings = []
    for table in NEVER_REUSED_IDS:
        if table not in tables:
            continue
        floor = FLOORS.get(table) or _floor(table)
        highest = floor(lambda q: conn.execute(text(q)).scalar(),
                        lambda q: conn.execute(text(q)).fetchall(), has_column)
        if _raise(conn, table, min(highest, ID_LIMIT)) < highest:
            warnings.append(LIMIT_WARNING.format(table=table, highest=highest, limit=ID_LIMIT))
    return warnings
