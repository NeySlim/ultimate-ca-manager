"""Moving an installation to another database backend, or refusing to.

The sequence is deliberately rigid, and every step is allowed to stop it:

1. the target answers, and holds nothing (``preflight``);
2. the source is whole — nothing in it already breaks its own foreign keys,
   which SQLite never enforced and which PostgreSQL will (``verify``);
3. the source is snapshotted and the snapshot is read back (``snapshot``);
4. the schema is built on the target and checked, column by column;
5. the source is read through one consistent view and streamed over in
   batches (``copy``);
6. what landed is counted, joined, deduplicated and decrypted (``verify``);
7. only then does the caller persist ``ucm.env`` and restart.

What this file no longer does is as important as what it does. It does not
report success with a list of ``skipped`` tables and ``dropped_columns``; it
does not carry on when the snapshot could not be taken; it does not return
before anything has been verified. Each of those was a way for an operator to
be told that a migration had worked when it had not.
"""
import logging
import re
from typing import Dict, List, Tuple

from sqlalchemy import create_engine, inspect, text

from migration_runner import (
    PIVOT_VERSION,
    UPGRADE_MIGRATION,
    _get_state,
    major_upgrade_refusal,
    pivot_refusal,
    record_fresh_registry,
)
from utils import certificate_dates
from utils.db_url import postgres_connect_args, sqlalchemy_url

from .copy import (
    CopyError,
    consistent_live_source,
    consistent_source,
    copy_tables,
)
from .helpers import (
    _force_register_all_models,
    _reset_pg_sequences,
    carry_id_high_water,
    raise_ssh_serial_counters,
    read_id_high_water,
    _short_err,
    _topo_sort_tables,
)
from .lock import MigrationBusyError, database_migration_lock
from .preflight import (
    LEGACY_COLUMNS,
    PreflightError,
    TablePlan,
    build_copy_plan,
    check_target_is_empty,
    check_target_schema,
    dropped_columns,
    TRANSFER_MARKER,
)
from .snapshot import SnapshotError, create_source_snapshot
from .status import test_connection
from .verify import (
    VerificationError,
    check_declared_foreign_keys,
    verify_migration,
)

logger = logging.getLogger(__name__)


# Strict SQL identifier shape — letters, digits, underscore; not starting with a
# digit. Anything else is rejected before being interpolated into a query.
# Names returned by SQLAlchemy's inspect() normally satisfy this, but the
# *source* DB during a migration is operator-controlled (could be a malicious
# SQLite file or a hostile PG with crafted catalog entries) and we MUST NOT
# trust it for raw string interpolation into SQL.
_SAFE_IDENT_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')


def _display(name) -> str:
    """Render a database-supplied name for a message bound for the API.

    Same treatment as ``preflight._display`` and ``verify._display``, for the
    same reason: these names come from an operator-supplied database and can
    carry control characters, quotes or kilobytes of padding. This module was
    the one that still put the raw value in its message.
    """
    cleaned = "".join(
        char if char.isprintable() and char not in '"\\' else "?"
        for char in str(name)
    )
    return cleaned[:64] + "..." if len(cleaned) > 64 else cleaned


def _safe_ident(name: str) -> str:
    """Return *name* if it is a safe SQL identifier, else raise ValueError."""
    if not isinstance(name, str) or not _SAFE_IDENT_RE.match(name):
        raise ValueError(f"Unsafe SQL identifier: {_display(name)!r}")
    return name


# Tables that must be present on a target backend even when an admin switches
# WITHOUT migrating data, so we don't lock everyone out of the new empty DB.
# This is the SET to carry over; the ORDER to insert them in is computed from
# the target's own foreign keys in ``_bootstrap_plan``. It used to be this
# hand-written order, described as "parents before children" while ``users``
# — a child of ``pro_custom_roles`` and ``pro_sso_providers`` — sat first: on
# a PostgreSQL target with a role that cannot disable constraints, which is
# the very case the fallback exists for, a switch from an installation using
# custom roles or SSO died on a foreign key violation.
BOOTSTRAP_AUTH_TABLES = (
    # The DEKs: pro_sso_providers and system_config carry values encrypted under them
    "encryption_keys",
    "users",
    "groups",
    "group_members",
    "pro_custom_roles",
    "pro_role_permissions",
    "pro_sso_providers",
    # The providers that open each account, and the flag users.has_sso_identity reads them by
    "user_sso_identities",
    "pro_sso_sessions",
    "webauthn_credentials",
    "webauthn_challenges",
    "api_keys",
    # Keep system_config so SSO/SMTP/HSM toggles survive the switch
    "system_config",
)


def _migrations_ddl(target_is_pg: bool) -> str:
    """The one table that is not part of the SQLAlchemy metadata.

    The migration runner owns it, so ``create_all`` knows nothing about it,
    and a target without it would re-run every schema migration on first
    boot against data that already has them applied.
    """
    identity = (
        "id SERIAL PRIMARY KEY" if target_is_pg
        else "id INTEGER PRIMARY KEY AUTOINCREMENT"
    )
    # Naive UTC on both backends: the rows are copied as they are
    now = "(CURRENT_TIMESTAMP AT TIME ZONE 'UTC')" if target_is_pg else "CURRENT_TIMESTAMP"
    return f"""
        CREATE TABLE IF NOT EXISTS _migrations (
            {identity},
            name VARCHAR(255) NOT NULL UNIQUE,
            applied_at TIMESTAMP NOT NULL DEFAULT {now}
        )
    """


def _create_target_schema(target_engine, target_is_pg: bool) -> None:
    """Build the whole schema on the target before a single row is copied."""
    from models import db as _db

    _db.metadata.create_all(target_engine)
    # Its own transaction, so it commits before the bulk load begins: if the
    # copy then fails, the operator still sees a target with a schema rather
    # than one that looks half-created.
    with target_engine.begin() as tx:
        tx.execute(text(_migrations_ddl(target_is_pg)))


def _mark_unverified(target_engine, kind: str) -> None:
    """Committed before the copy and dropped only once its verification passed: a cut anywhere
    in between leaves it, and DROP TABLE is atomic, so no failure can lift it."""
    with target_engine.begin() as tx:
        tx.execute(text(f"CREATE TABLE IF NOT EXISTS {TRANSFER_MARKER} (kind VARCHAR(16))"))
        # A migration's row outweighs a switch's: its copy is refused, never verified again
        if not tx.execute(text(f"SELECT COUNT(*) FROM {TRANSFER_MARKER} WHERE kind = :k"),
                          {"k": kind}).scalar():
            tx.execute(text(f"INSERT INTO {TRANSFER_MARKER} (kind) VALUES (:k)"), {"k": kind})


def _lift_unverified(target_engine) -> None:
    with target_engine.begin() as tx:
        tx.execute(text(f"DROP TABLE IF EXISTS {TRANSFER_MARKER}"))


def _unverified_copy(target_engine):
    """None, 'switch', or 'migration' (also an empty marker: the strictest); a marker that
    cannot be read raises PreflightError, so the switch stops before writing anything."""
    try:
        if TRANSFER_MARKER not in inspect(target_engine).get_table_names():
            return None
        with target_engine.connect() as probe:
            kinds = {r[0] for r in probe.execute(text(f"SELECT kind FROM {TRANSFER_MARKER}"))}
    except Exception as exc:
        raise PreflightError(
            f"The target's transfer state could not be read ({_short_err(str(exc))}); "
            "the backend switch was not started.")
    return 'switch' if kinds == {'switch'} else 'migration'


class _Bootstrap:
    """What the steps of a switch without data hand each other."""

    def __init__(self, target_engine, target_is_pg: bool):
        self.target = target_engine
        self.is_pg = target_is_pg
        self.result = None
        self.high_water: Dict[str, int] = {}
        self.source_view = ''


def _step_registry(run: _Bootstrap) -> None:
    # Before the tables, as build_fresh_schema: a cut before them leaves a 3.0 target, never
    # tables beside an empty registry, which the start refuses as older than 2.254.
    with run.target.begin() as tx:
        tx.execute(text(_migrations_ddl(run.is_pg)))
    record_fresh_registry(run.target, run.is_pg)


def _step_schema(run: _Bootstrap) -> None:
    from models import db as _db
    _db.metadata.create_all(run.target)
    # create_all skips a table that exists: an index a cut left out (SQLite commits each
    # statement) is created here
    for table in _db.metadata.sorted_tables:
        for index in table.indexes:
            index.create(run.target, checkfirst=True)


def _step_mark(run: _Bootstrap) -> None:
    _mark_unverified(run.target, 'switch')


def _step_copy(run: _Bootstrap) -> None:
    with consistent_live_source() as (src, source_view, source_is_pg):
        plan = _bootstrap_plan(src.engine, run.target)
        run.result = copy_tables(
            src, run.target, plan,
            source_is_pg=source_is_pg, target_is_pg=run.is_pg)
        run.high_water = read_id_high_water(src, source_is_pg)
        run.source_view = source_view


def _step_sequences(run: _Bootstrap) -> None:
    if run.is_pg:
        _reset_pg_sequences(run.target, raise_only=True)


def _step_high_water(run: _Bootstrap) -> None:
    carry_id_high_water(run.target, run.high_water, run.is_pg)


# Each step is idempotent; the verification and the lift of the marker follow, then the counters
_BOOTSTRAP_STEPS = (_step_registry, _step_schema, _step_mark, _step_copy, _step_sequences)
# Replayed on a target holding accounts and no marker: they only ever raise a counter
_RESUME_STEPS = (_step_sequences, _step_high_water)


def _empty_auth_tables(target_engine) -> None:
    """One transaction, children first: a copy never verified is replaced, never reused, since
    a row count cannot see a password, role or key changed on the source since."""
    listed = _topo_sort_tables(inspect(target_engine))
    # Only the tables present (the copy builds a missing one again). A listing that failed
    # still empties every table: the list is parents first, and the only references of users
    # that point later are ON DELETE SET NULL
    order = [t for t in listed if t in set(BOOTSTRAP_AUTH_TABLES)] if listed else list(BOOTSTRAP_AUTH_TABLES)
    with target_engine.begin() as tx:
        for name in reversed(order):
            tx.execute(text(f'DELETE FROM "{_safe_ident(name)}"'))


def _source_high_water() -> Dict[str, int]:
    from models import db as _db
    with _db.engine.connect() as conn:
        return read_id_high_water(conn, _db.engine.dialect.name == 'postgresql')


def _bootstrap_plan(source_engine, target_engine) -> List[TablePlan]:
    """Which columns of the auth tables are copied by a backend switch.

    Unlike a full migration this is a fixed, ordered list of tables, but the
    same rule applies to their columns: a column present on the source and
    absent from the target is a refusal, not a line in a ``skipped`` list. A
    switch that quietly dropped ``users.totp_secret`` would lock out every
    administrator with MFA enabled.
    """
    source_insp = inspect(source_engine)
    target_insp = inspect(target_engine)
    source_tables = set(source_insp.get_table_names())
    target_tables = set(target_insp.get_table_names())

    # Parents first, from the models the target was built from: the same constraints, and an
    # order that holds when the target's cannot be read (its sort falls back to alphabetical)
    from models import db as _db
    wanted = set(BOOTSTRAP_AUTH_TABLES)
    ordered = [t.name for t in _db.metadata.sorted_tables if t.name in wanted]
    ordered += [t for t in BOOTSTRAP_AUTH_TABLES if t not in set(ordered)]

    plan: List[TablePlan] = []
    for name in ordered:
        if name not in source_tables:
            raise PreflightError(
                f"Table '{name}' is missing from the current database; "
                "the backend switch was not started.")
        if name not in target_tables:
            raise PreflightError(
                f"Table '{name}' could not be created on the target; "
                "the backend switch was not started.")

        source_cols = [c['name'] for c in source_insp.get_columns(name)]
        target_cols = {c['name'] for c in target_insp.get_columns(name)}
        # The same standing approval a full migration honours: an
        # installation still carries columns the models dropped long ago
        # (`group_members.created_at` is one, and this list copies
        # `group_members`), and the target, built from the models, has
        # nowhere to put them. Anything else missing is a refusal.
        approved = LEGACY_COLUMNS.get(name, {})
        missing = [c for c in source_cols
                   if c not in target_cols and c not in approved]
        if missing:
            raise PreflightError(
                f"Column '{name}.{missing[0]}' has no counterpart on the "
                "target; the backend switch was not started.")

        copied = [c for c in source_cols if c in target_cols]
        unquotable = [c for c in copied if not _SAFE_IDENT_RE.match(c)]
        if unquotable:
            # Filtering it out is how a switch quietly leaves an MFA secret
            # behind: a column that cannot be addressed cannot be copied, and
            # that is a refusal.
            raise PreflightError(
                f"Column '{name}.{unquotable[0]}' is not a plain SQL "
                "identifier, so it cannot be copied safely; the backend "
                "switch was not started.")

        plan.append(TablePlan(name=name, columns=tuple(copied)))

    return plan


def _source_drift(copied: Dict[str, int]) -> Dict[str, int]:
    """How far the live source moved while it was being copied.

    The copy reads a fixed image of the source — a snapshot file on SQLite, a
    ``REPEATABLE READ`` transaction on PostgreSQL — and the verification
    compares the target to what that image held. Both are then in perfect
    agreement about a target that is missing every row written since. On an
    instance still serving requests that is a certificate issued, an audit
    entry, an ACME order: real work, silently left on the old backend.

    Stopping writes for the duration is the operator's decision to make, not
    ours, so this does not refuse anything. It measures the gap and says so,
    which is the one thing nothing else in the pipeline does.
    """
    from models import db as _db

    drift: Dict[str, int] = {}
    try:
        with _db.engine.connect() as conn:
            for table, copied_rows in copied.items():
                try:
                    now = conn.execute(
                        text(f'SELECT COUNT(*) FROM "{_safe_ident(table)}"')
                    ).scalar()
                except Exception:
                    # A table that cannot be counted now says nothing about
                    # what was copied; the copy itself already succeeded.
                    continue
                if now is not None and int(now) != copied_rows:
                    drift[table] = int(now) - copied_rows
    except Exception as exc:
        logger.warning("Could not measure the source drift: %s",
                       _short_err(str(exc)))
    return drift


def _check_source_integrity() -> Dict[str, object]:
    """Refuse to copy a database that already breaks its own foreign keys.

    SQLite enforces no foreign key unless a connection asks it to, and UCM's
    never has, so an installation can carry orphan rows for years without
    anything saying so. Copying them into PostgreSQL produces a database that
    contradicts its own schema — or, with a role that cannot disable the
    constraints, a migration that dies halfway through on a driver error
    naming one row.

    Checked here rather than only after the copy, so that the operator is
    told before an hour of copying, and told about the database it is
    actually true of: their own. It is a check of the source as it stands
    now, not of the snapshot taken a moment later, so it is the fast answer
    rather than the authoritative one — that is ``verify_migration`` on the
    target, which runs on exactly what was copied.
    """
    from models import db as _db

    try:
        # Against the foreign keys the models declare, not the ones this
        # database happens to carry: the target is built from the models, so
        # those are the constraints the data will have to satisfy — including
        # the ones SQLite could never add to a table it had already created.
        return check_declared_foreign_keys(
            _db.engine, side='the current database')
    except VerificationError as exc:
        raise PreflightError(
            f"{exc}. The migration was not started: those rows cannot be "
            "copied into a database that enforces foreign keys. Remove them "
            "(or restore the rows they point at) and retry."
        ) from exc


def _check_serial_duplicates() -> None:
    """Refuse a source whose unique serial index is pending: the target's unique
    (caref, serial_number) index would stop the copy halfway."""
    from models import db as _db
    from utils.serial_duplicates import CLEANUP, describe, duplicates_in_database

    with _db.engine.connect() as conn:
        if 'certificates' not in inspect(conn).get_table_names():
            return
        duplicates = duplicates_in_database(conn)
    if duplicates:
        raise PreflightError(
            f"{len(duplicates)} serial number(s) are held by more than one certificate "
            f"of the same CA (certificate ids): {describe(duplicates)}. The migration was "
            f"not started: the target refuses them. {CLEANUP}")


def _target_has_users(target_engine) -> bool:
    """Whether the target is already a provisioned installation.

    Fail-closed: a target whose ``users`` table cannot be read is treated as
    populated, because bootstrapping over an installation that is already in
    use is the one outcome that has no undo.
    """
    try:
        if 'users' not in inspect(target_engine).get_table_names():
            return False
        with target_engine.connect() as probe:
            row = probe.execute(text('SELECT COUNT(*) FROM "users"')).fetchone()
        return bool(row and row[0])
    except Exception as exc:
        raise PreflightError(
            f"The target's users table could not be read "
            f"({_short_err(str(exc))}); the backend switch was not started.")


def _start_refusal(engine, has_users: bool):
    """Why the next start would refuse the database behind *engine*, or None; read-only."""
    state, applied = _get_state(engine)
    refusal = pivot_refusal(state, applied) or major_upgrade_refusal(state, applied, engine)
    if refusal:
        return f"The target would not start with this release. {refusal}"
    # A 2.254 registry awaits its upgrade: a fresh 3.0 registry over it would skip that upgrade
    if not has_users and state != "fresh" and UPGRADE_MIGRATION not in applied:
        return (f"The target is a {PIVOT_VERSION} database without user accounts: switching to it "
                "would skip its upgrade. Empty it before retrying. Nothing was changed.")
    return None


def start_refusal(database_url: str):
    """Why the next start would refuse *database_url*, or None. A missing SQLite file is a fresh install."""
    if database_url.startswith("sqlite:///"):
        from pathlib import Path
        if not Path(database_url[len("sqlite:///"):]).exists():
            return None
    engine = create_engine(sqlalchemy_url(database_url), hide_parameters=True,
                           connect_args=postgres_connect_args(database_url))
    try:
        state, applied = _get_state(engine)
        return pivot_refusal(state, applied) or major_upgrade_refusal(state, applied, engine)
    finally:
        engine.dispose()


def bootstrap_auth_to_target(target_url: str) -> Tuple[bool, str, dict]:
    """
    Copy auth/RBAC/SSO/MFA tables from the current DB to a fresh target so
    admins, custom roles and SSO config survive a `switch_backend` call.

    Used when the user switches backends WITHOUT a full data migration.
    Without this, the new DB has no users → nobody can log in → lockout.

    Safe to call against an empty target. If the target already has any users,
    bootstrap is skipped (we assume the operator manages that DB themselves),
    once its registry shows that this release will start on it; the counters
    of a target already upgraded are still moved up to the source's. Accounts
    an earlier attempt copied without a passed verification are copied again.

    Every table goes over in **one** transaction. It used to be one
    transaction per table, with each failure appended to a ``skipped`` list
    and the whole thing reported as a success as long as ``users`` alone had
    made it: an administrator could land on a target holding their account
    but none of their group memberships, their custom role or their SSO
    provider — locked out of everything they were not personally granted.
    """
    # Force-load every model module so db.metadata.create_all() sees them.
    # Some modules (webhooks, …) are only imported when their feature runs.
    _force_register_all_models()

    stats: Dict[str, object] = {
        "tables_bootstrapped": 0,
        "rows_copied": 0,
        "tables": {},
        "target_written": False,
    }
    target_engine = None
    try:
        target_engine = create_engine(sqlalchemy_url(target_url), pool_pre_ping=True, hide_parameters=True,
                                      connect_args=postgres_connect_args(target_url))
        target_is_pg = target_url.startswith("postgresql")

        has_users = _target_has_users(target_engine)
        # Read with or without accounts: only the auth tables can be checked again here, so a
        # full copy never verified is refused even once its accounts were removed
        unverified = _unverified_copy(target_engine)
        if unverified == 'migration':
            raise PreflightError(
                "The target holds a data migration whose verification did not pass; reset the "
                "target before retrying. Nothing was changed.")
        # Read before anything is written, ucm.env included: the start must accept the target
        refusal = _start_refusal(target_engine, has_users)
        if refusal:
            raise PreflightError(refusal)
        if unverified:
            # The marker proves only that a switch built this schema on a target without accounts:
            # whatever the auth tables hold now, with or without accounts, is replaced
            stats["target_written"] = True
            _empty_auth_tables(target_engine)
        elif has_users:
            # A copy committed by an attempt cut short before its counters: they are moved up
            # now. A target still awaiting its upgrade is no such copy and is left as it is.
            if UPGRADE_MIGRATION in _get_state(target_engine)[1]:
                run = _Bootstrap(target_engine, target_is_pg)
                run.high_water = _source_high_water()
                for step in _RESUME_STEPS:
                    step(run)
            return True, "Target already has users; bootstrap skipped.", stats

        # From here on the target carries a schema, which changes what the
        # operator has to do before retrying.
        stats["target_written"] = True
        run = _Bootstrap(target_engine, target_is_pg)
        for step in _BOOTSTRAP_STEPS:
            step(run)
        result = run.result

        stats["tables"] = dict(result.tables)
        stats["tables_bootstrapped"] = len(result.tables)
        stats["rows_copied"] = result.rows
        stats["source_view"] = run.source_view

        if not result.tables.get('users'):
            stats["refusal"] = "verification"
            return (
                False,
                "No user account reached the target: switch aborted to "
                "prevent lockout",
                stats,
            )

        report = verify_migration(
            target_engine, result.tables, target_is_pg=target_is_pg)
        stats["validation"] = report
        _lift_unverified(target_engine)
        _step_high_water(run)

        return True, "Auth tables bootstrapped to target", stats

    except (PreflightError, CopyError, VerificationError) as exc:
        logger.error("Bootstrap refused: %s", exc)
        stats["refusal"] = _refusal_kind(exc)
        # Wherever it struck: a PreflightError raised while reading the target keeps its cause
        stats["transient"] = not isinstance(exc, VerificationError) and _is_transient(exc)
        return False, f"Bootstrap failed: {exc}", stats
    except Exception as e:
        logger.exception("bootstrap_auth_to_target failed")
        stats["refusal"] = "error"
        stats["transient"] = _is_transient(e)
        return False, f"Bootstrap failed: {_short_err(str(e))}", stats
    finally:
        if target_engine is not None:
            target_engine.dispose()


def migrate_data(target_url: str) -> Tuple[bool, str, dict]:
    """
    Migrate all data from current backend → target_url.

    Steps, in order, each of which can stop the migration:
      1. the target answers and is empty (no UCM table holds a row, no
         unknown table, no partial UCM table);
      2. the source does not already break its own foreign keys;
      3. the source is snapshotted and the snapshot is read back;
      4. the schema is created on the target and checked;
      5. every table is streamed over from one consistent view of the source;
      6. counts, foreign keys, unique constraints, sequences, schema and
         secret decryption are checked on the target.

    On failure: the target is left in whatever state it reached, the caller
    must NOT persist the URL, and the source is untouched. The message says
    whether the target has to be reset, and names the snapshot when one was
    taken and verified before the failure.
    """
    # Force-load every model module so db.metadata.create_all() sees them.
    _force_register_all_models()

    stats: Dict[str, object] = {
        "tables_migrated": 0,
        "rows_migrated": 0,
        "snapshot": None,
        "tables": {},
        "dropped_columns": {},
        "source_drift": {},
        "target_written": False,
    }

    ok, msg = test_connection(target_url)
    if not ok:
        stats["refusal"] = "preflight"
        return False, f"Target unreachable: {msg}", stats

    target_engine = None
    try:
        target_engine = create_engine(sqlalchemy_url(target_url), pool_pre_ping=True, hide_parameters=True,
                                      connect_args=postgres_connect_args(target_url))
        target_is_pg = target_url.startswith("postgresql")
        if target_is_pg:
            # The schema the URL's search_path lands in: the one a reset must name
            with target_engine.connect() as conn:
                stats["target_schema"] = conn.execute(text("SELECT current_schema()")).scalar()

        # 1. Nothing is touched until the target is known to be empty.
        # Kept as a count rather than a table-by-table listing: what the
        # operator (and the audit entry) needs is that every table was looked
        # at, not sixty lines of zeroes.
        inspected = check_target_is_empty(target_engine)
        stats["target_inspected"] = {
            'tables': len(inspected), 'rows': sum(inspected.values())}

        # 2. The source has to be copyable before it is worth dumping.
        _check_serial_duplicates()
        stats["source_integrity"] = _check_source_integrity()

        # 3. No migration without a rollback point that has been read back.
        snapshot = create_source_snapshot()
        # The proof names the snapshot; where the instance keeps it is not
        # the caller's business, and these statistics go to the audit log.
        stats["snapshot"] = snapshot.as_proof()

        # 4. Schema first, checked before a row is inserted. From here on
        # the target has been written to, which changes what the operator
        # has to do before retrying.
        stats["target_written"] = True
        _create_target_schema(target_engine, target_is_pg)
        check_target_schema(target_engine)
        _mark_unverified(target_engine, 'migration')

        # 5. One consistent view of the source, streamed over in batches.
        with consistent_source(snapshot) as (src, source_view, source_is_pg):
            plan = build_copy_plan(src.engine, target_engine)
            # What the standing approval in preflight.LEGACY_COLUMNS costs on
            # this particular database. Reported rather than merely allowed:
            # an operator who is told which columns were left behind, and
            # why, can check the claim.
            stats["dropped_columns"] = dropped_columns(src.engine, target_engine)
            result = copy_tables(
                src, target_engine, plan,
                source_is_pg=source_is_pg, target_is_pg=target_is_pg)
            high_water = read_id_high_water(src, source_is_pg)

        stats["source_view"] = source_view
        stats["tables"] = dict(result.tables)
        stats["tables_migrated"] = len(result.tables)
        stats["rows_migrated"] = result.rows

        # Sequences are reset before they are verified: a sequence left
        # behind the data is a primary-key violation on the first insert
        # after the switch, and the check below is what makes it blocking.
        if target_is_pg:
            _reset_pg_sequences(target_engine)
        # A deleted account's id stays unused on the target too
        carry_id_high_water(target_engine, high_water, target_is_pg)
        raise_ssh_serial_counters(target_engine)

        # A database that was on a PostgreSQL outside UTC hands its shifted dates over with its rows
        with target_engine.begin() as tx:
            stats["dates_corrected"] = certificate_dates.correct(tx).corrected

        # 6. What landed is checked before the caller is told it can switch.
        stats["validation"] = verify_migration(
            target_engine, result.tables, target_is_pg=target_is_pg)
        _lift_unverified(target_engine)

        # Measured last, so it covers the whole copy and its verification.
        drift = _source_drift(result.tables)
        stats["source_drift"] = drift

        message = "Data migrated and verified"
        if drift:
            written = sum(count for count in drift.values() if count > 0)
            message += (
                f". {written} row(s) reached the source after the snapshot "
                f"was taken ({len(drift)} table(s) moved) and are NOT on the "
                "target: stop writing to this instance before switching, or "
                "migrate again from a quiet source"
            )
        return True, message, stats

    except (PreflightError, SnapshotError, CopyError, VerificationError) as exc:
        logger.error("Migration refused: %s", exc)
        stats["refusal"] = _refusal_kind(exc)
        return False, f"{exc}{_rollback_hint(target_url, stats)}", stats
    except Exception as e:
        logger.exception("Data migration failed")
        stats["refusal"] = "error"
        return False, (
            f"Migration failed: {_short_err(str(e))}."
            f"{_rollback_hint(target_url, stats)}"
        ), stats
    finally:
        if target_engine is not None:
            target_engine.dispose()


# What kind of refusal the caller is looking at. The HTTP layer turns a
# refusal that happened before anything was written into 409 Conflict and a
# failure during the work into 500, and it must not do that by matching on
# the wording of a message.
_REFUSAL_KINDS = (
    (PreflightError, 'preflight'),
    (SnapshotError, 'snapshot'),
    (CopyError, 'copy'),
    (VerificationError, 'verification'),
)


def _refusal_kind(exc: Exception) -> str:
    for kind, name in _REFUSAL_KINDS:
        if isinstance(exc, kind):
            return name
    return 'error'


# Codes a retry can clear, from the PostgreSQL documentation, appendix A "PostgreSQL Error Codes":
# class 08 (connection), serialization, deadlock, too many connections, server shut down
_TRANSIENT_SQLSTATES = ('08', '40001', '40P01', '53300', '57P01', '57P02', '57P03')
_TRANSIENT_SQLITE = ('database is locked',)


def _is_transient(exc: BaseException) -> bool:
    """Whether the failure, or one it was raised from, is one the same retry can clear."""
    from sqlalchemy import exc as sa_exc
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, (ConnectionError, TimeoutError, sa_exc.DisconnectionError,
                            sa_exc.TimeoutError)):
            return True
        if isinstance(exc, sa_exc.DBAPIError):
            if exc.connection_invalidated:
                return True
            orig = exc.orig
            state = str(getattr(orig, 'sqlstate', None) or getattr(orig, 'pgcode', None) or '')
            if state.startswith(_TRANSIENT_SQLSTATES):
                return True
            if isinstance(exc, sa_exc.OperationalError) and any(
                    marker in str(orig).lower() for marker in _TRANSIENT_SQLITE):
                return True
        exc = exc.__cause__ or exc.__context__
    return False


def _rollback_hint(target_url: str, stats: dict) -> str:
    """What the operator has to do next, and what they still have.

    The snapshot is named only when one was actually taken and verified:
    pointing at a rollback point that does not exist is how an operator
    deletes the database they still needed.
    """
    hint = " The source database is untouched."

    # Only tell the operator to reset the target if the migration got far
    # enough to write to it: sending someone to drop a schema that this
    # migration never created is how an unrelated database gets dropped.
    if stats.get("target_written"):
        if target_url.startswith("postgresql"):
            from sqlalchemy.dialects import postgresql
            schema = postgresql.dialect().identifier_preparer.quote(
                stats.get("target_schema") or "public")
            cleanup = f'DROP SCHEMA {schema} CASCADE; CREATE SCHEMA {schema};'
        else:
            cleanup = 'delete the target SQLite file'
        hint += f" Reset the target before retrying: {cleanup}"

    snapshot = stats.get("snapshot") or {}
    if snapshot.get("name"):
        hint += f" A verified snapshot of the source was kept ({snapshot['name']})."
    return hint


__all__ = [
    'BOOTSTRAP_AUTH_TABLES',
    'MigrationBusyError',
    'bootstrap_auth_to_target',
    'database_migration_lock',
    'migrate_data',
    'start_refusal',
]
