"""Certificates and authorities keep their archived id through a replacement (#503).

An audit entry names its object by id, under a seal that covers it, so the entry cannot be
renumbered. Invariant: an archived id is written back only when, after the restore, the
audit entries here are the archive's (its audit section replaced with its ids), or the
archive is this very database's; otherwise the row takes a new id, as before. A restored
entry whose resource_id is then not the id of its object here is marked (foreign_resource):
the history of the object holding that id here leaves it out. From another installation the
mark does not depend on the key: one shared master key seals both (services.audit.chain.attest_marks).
"""
import hmac
from typing import Any, Dict, Optional

from sqlalchemy import update
from sqlalchemy.orm.attributes import set_committed_value

from models import db

from ..manifest import SECTIONS as MANIFEST
from .plan import row_label

# Section -> the audit resource_type of its rows (its table has the same name)
SECTIONS = {'certificate_authorities': ('ca',), 'certificates': ('certificate', 'csr')}
_SECTION_OF = {kind: section for section, kinds in SECTIONS.items() for kind in kinds}
_BATCH = 500

WITHOUT_IDS = ("{section}: the archive, written by an earlier version, does not carry the ids of "
               "its rows: those it adds are restored under new ids")
HELD = ("{label}: its archived id {value} is held here by another row: it is restored under a new "
        "id")
INVALID = "{label}: its archived id is not a whole number from 1 to {limit}: it is restored under a new id"
UNISSUED = ("{label}: its archived id {value} was never handed out by this database: it is restored "
            "under a new id")
MARKED = ("{count} restored audit log entries name objects by ids that are not theirs here: they are "
          "marked as naming no object here, and the history of an object leaves them out")
SEALED_HERE = ("{count} restored audit log entries sealed on this installation name an object restored "
               "under another id: they are left unmarked, as their seal attests an id of this installation")


def settle_keeping(plan) -> None:
    """Whether this restore writes archived ids back (the invariant above), decided with the plan."""
    replacing = not plan.merging and any(section in plan.pruned for section in SECTIONS)
    plan.keep_object_ids = replacing and (plan.keep_audit_ids or plan.same_installation)
    if plan.keep_object_ids and not plan.keep_audit_ids:
        # A copy of this database shares its identifier and then diverges: an id is taken back
        # only if this database handed it out (and it is free here), never one only the copy did
        from services.database_admin.helpers import read_id_high_water
        conn = db.session.connection()
        plan.counters_here = read_id_high_water(conn, conn.dialect.name == 'postgresql')


def keeps(plan, section: str) -> bool:
    return plan.keep_object_ids and section in plan.pruned


def _valid(value) -> bool:
    from .audit_ids import ID_LIMIT
    return type(value) is int and 1 <= value <= ID_LIMIT


def _ids(resource_id):
    for part in str(resource_id or '').split(','):
        part = part.strip()
        if part.isascii() and part.isdigit():
            yield int(part)


def prepare(plan, section: str) -> None:
    """Before the section's first write. With the archive's audit, its counter goes past every id
    the section and its audit entries name: a row given a new id never takes one of them."""
    if not keeps(plan, section):
        return
    rows = plan.rows.get(section) or []
    if any('id' not in row for row in rows):
        plan.ids_missing.add(section)
        plan.warnings.append(WITHOUT_IDS.format(section=section))
    if not plan.keep_audit_ids:
        return
    named = [row.get('id') for row in rows]
    kinds = SECTIONS[section]
    for entry in plan.rows.get('audit_logs') or []:
        if entry.get('resource_type') in kinds:
            named.extend(_ids(entry.get('resource_id')))
    named = [value for value in named if _valid(value)]
    if named:
        from ..id_counters import raise_counter
        raise_counter(section, max(named))


def take(plan, section: str, row: Dict[str, Any], model) -> Optional[int]:
    """The archived id a new row is written under, or None for a new id."""
    if not keeps(plan, section) or 'id' not in row:
        return None
    from .audit_ids import ID_LIMIT
    value = row['id']
    label = row_label(section, MANIFEST[section], row)
    taken = plan.ids_taken.setdefault(section, set())
    if not _valid(value):
        plan.warnings.append(INVALID.format(label=label, limit=ID_LIMIT))
        return None
    if not plan.keep_audit_ids and value > plan.counters_here.get(section, 0):
        plan.warnings.append(UNISSUED.format(label=label, value=value))
        return None
    with db.session.no_autoflush:
        held = value in taken or db.session.get(model, value) is not None
    if held:
        plan.warnings.append(HELD.format(label=label, value=value))
        return None
    taken.add(value)
    return value


def record(plan, section: str, row: Dict[str, Any], instance) -> None:
    """The row written for an archived one, new or found here: read by mark_foreign."""
    if keeps(plan, section):
        plan.object_rows.setdefault(section, []).append((row.get('id'), instance))


def _moved(plan) -> Dict[str, set]:
    """Per section, the ids an object does not hold here under its archived id: the archived
    one, and the one it has here."""
    moved = {}
    for section in SECTIONS:
        ids = set()
        for archived, instance in plan.object_rows.get(section, ()):
            here = instance.id
            if archived is None or here is None or archived == here:
                continue
            ids.update((here, archived))
        moved[section] = ids
    return moved


def mark_foreign(plan) -> None:
    """Mark the audit entries this restore created whose resource_id is not their object's here.

    From another installation, every one unless its object kept its archived id; from this
    database, those naming an id an object moved off or onto."""
    created = plan.audit_created
    elsewhere = not plan.same_installation
    if not created or not (elsewhere or plan.keep_object_ids):
        return
    db.session.flush()
    moved = _moved(plan)

    def foreign(entry) -> bool:
        if entry.resource_id in (None, ''):
            return False      # names nothing
        section = _SECTION_OF.get(entry.resource_type)
        kept = (section is not None and keeps(plan, section)
                and not (elsewhere and section in plan.ids_missing))
        if kept:
            return any(value in moved[section] for value in _ids(entry.resource_id))
        return elsewhere

    from services.audit.chain import chain_key
    from .audit_ids import KEYED_CHAIN
    key = chain_key()

    def sealed_here(entry) -> bool:
        return (key is not None and entry.hash_version == KEYED_CHAIN and entry.hash_key_id == key[1]
                and bool(entry.entry_hash) and hmac.compare_digest(
                    entry.compute_hash(entry.prev_hash, key[0]), entry.entry_hash))

    # Sealed under this key says where an entry was written only when the archive is this
    # database's: another installation may share the master key (a recovery with the original)
    doomed, kept_here, attested = [], 0, []
    for entry in created:
        if entry.id is None:
            continue
        if entry.foreign_resource:
            # Marked by another installation: sealed under this key, only a record accepts it
            if elsewhere and sealed_here(entry):
                attested.append(entry.id)
            continue
        if not foreign(entry):
            continue
        sealed = sealed_here(entry)
        if sealed and not elsewhere:
            kept_here += 1
            continue
        if sealed:
            attested.append(entry.id)
        doomed.append(entry.id)
        set_committed_value(entry, 'foreign_resource', True)
    from models import AuditLog
    for start in range(0, len(doomed), _BATCH):
        db.session.execute(update(AuditLog).where(AuditLog.id.in_(doomed[start:start + _BATCH]))
                           .values(foreign_resource=True).execution_options(synchronize_session=False))
    if attested:
        from services.audit.chain import attest_marks
        from .transaction import acting_user
        attest_marks(attested, username=acting_user())
    if doomed:
        plan.warnings.append(MARKED.format(count=len(doomed)))
    if kept_here:
        plan.warnings.append(SEALED_HERE.format(count=kept_here))
