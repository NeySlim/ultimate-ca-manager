"""Keep each never-reused id counter above every id the restored rows still name (#503)."""
import importlib
from typing import List

from sqlalchemy import inspect, text

from models import db

_150 = importlib.import_module('migrations._from_2_254.150_users_id_never_reused')
_183 = importlib.import_module('migrations._from_2_254.183_ca_template_ids_never_reused')
_197 = importlib.import_module('migrations._from_2_254.197_certificate_ids_never_reused')
_199 = importlib.import_module('migrations._from_2_254.199_ssh_ids_never_reused')

LIMIT_WARNING = ("{table}: the restored rows name ids up to {highest}; its id counter stops at "
                 "{limit}, so an id above it could still be handed out here")


def _audit_floor(table, types):
    """A table no step seeds: its highest id, and the ids its audit entries name."""
    def floor(scalar, rows, has_column):
        highest = scalar(f"SELECT MAX(id) FROM {table}") or 0
        if types and has_column('audit_logs', 'resource_id') and has_column('audit_logs', 'resource_type'):
            listed = ', '.join(f"'{t}'" for t in types)
            highest = max([highest, *_183._ids_in_audit(rows(
                f"SELECT resource_id FROM audit_logs WHERE resource_type IN ({listed})"))])
        return int(highest)
    return floor


# The floors the upgrade steps seed the counters with, replayed as they are
FLOORS = {
    'users': _150._highest_named,
    'certificates': _197._highest_named,
    'certificate_authorities': lambda *a: _183._highest_named('certificate_authorities', *a),
    'certificate_templates': lambda *a: _183._highest_named('certificate_templates', *a),
}


def _ssh_floor(table):
    """199's floor, which leaves out ids beyond ID_LIMIT, without its log line: the report warns
    for an id of the table or of its audit entries beyond it, not for one another table names."""
    def floor(*a):
        from services.database_admin.helpers import AUDIT_TYPES
        return max(_199._highest_named(table, *a, warn=False), _audit_floor(table, AUDIT_TYPES[table])(*a))
    return floor


FLOORS.update({table: _ssh_floor(table) for table in ('ssh_cas', 'ssh_certificates', 'ssh_hosts')})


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
        for value in _183._ids_in_audit([(str(entry.get('resource_id') or ''),)]):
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
    from services.database_admin.helpers import AUDIT_TYPES, NEVER_REUSED_IDS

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
        floor = FLOORS.get(table) or _audit_floor(table, AUDIT_TYPES.get(table, ()))
        highest = floor(lambda q: conn.execute(text(q)).scalar(),
                        lambda q: conn.execute(text(q)).fetchall(), has_column)
        if _raise(conn, table, min(highest, ID_LIMIT)) < highest:
            warnings.append(LIMIT_WARNING.format(table=table, highest=highest, limit=ID_LIMIT))
    return warnings
