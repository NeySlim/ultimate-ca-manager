"""Making a restore a replacement rather than a merge.

The wiki has always said a restore *replaces* the instance, and it did not:
every restorer upserted what the archive held and left everything else alone.
Restoring after a compromise therefore kept the administrator account, the API
key or the client certificate that was added after the snapshot — the very
rows the restore was meant to remove.

What is removed is deliberately narrow: only sections the archive actually
carries, only rows that can be identified, and never a section the archive
does not mention at all (an archive taken without the optional histories must
not wipe them).

The removal runs before the archive's rows are written, so a name or a slug a
removed row held is free for the row that replaces it. What points at a removed
row is decided here, the same way on every database engine: see
`DEPENDENT_TABLES`.
"""
import logging
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy import delete, select, true, update

from models import db

from ..export_generic import load_model
from ..manifest import SECTIONS
from . import audit_ids
from .conflict import RestoreConflictError, describe_row
from .plan import (
    _UNBOUND_TAKEN, RestorePlan, _normalise, _temporal_identity, shared_identity_warning,
    sso_identity_key, unbound_of_known_idp,
)

logger = logging.getLogger(__name__)

# Rows that exist for the instance itself rather than for its data: removing
# them would lock the operator out of the server they are restoring.
PROTECTED = {
    'users': lambda row: False,          # handled by the caller's own guard
}

# Sections a replacing restore merges and never prunes, and why.
MERGED_ONLY: Dict[str, str] = {
    'compromised_keys': 'a block list: a key known here as compromised stays refused, archived or not',
    'generated_keys': 'a block list: a key UCM generated stays refused in CA/Browser Forum mode, archived or not',
    'crl_number_counters': 'a CRL number published here stays used, archived or not (RFC 5280 §5.2.3)',
    'uploaded_crls': 'a CRL served here is replaced by a newer one only (RFC 5280 §5.2.3)',
    'code_signatures': 'what was signed here stays told, archived or not',
    'kept_revocations': 'the revocations of a CA deleted here stay final, archived or not (RFC 5280 §3.3)',
}

# Which section a table belongs to, and which sections each one points into.
# Built once: the mappers do not change between restores.
_SECTION_OF_TABLE: Dict[str, str] = {}
_POINTS_AT: Dict[str, Set[str]] = {}


def _index_tables() -> None:
    if _SECTION_OF_TABLE:
        return
    for name, section in SECTIONS.items():
        try:
            _SECTION_OF_TABLE[load_model(section).__table__.name] = name
        except Exception:
            continue


def _points_at(section_name: str) -> Set[str]:
    """The sections a row of this one holds a foreign key into.

    Taken from the tables themselves rather than from the manifest's
    `references`, which is a smaller set on purpose: a column that already
    says the same thing on every installation is not a reference and is not
    declared as one. `acme_client_orders.account_id` is exactly that, an ACME
    account id the protocol defines, and it is also a real foreign key into
    `acme_accounts`. Ordering the deletions by the declarations alone put the
    accounts first and left PostgreSQL refusing the delete, taking a
    replacing restore with it.
    """
    cached = _POINTS_AT.get(section_name)
    if cached is not None:
        return cached

    section = SECTIONS[section_name]
    targets = set(section.references.values())
    try:
        table = load_model(section).__table__
    except Exception:
        _POINTS_AT[section_name] = targets
        return targets

    for column in table.columns:
        for foreign_key in column.foreign_keys:
            named = _SECTION_OF_TABLE.get(foreign_key.column.table.name)
            if named is not None and named != section_name:
                targets.add(named)
    _POINTS_AT[section_name] = targets
    return targets


def deletion_order(section_names: Set[str]) -> List[str]:
    """Sections ordered so that a row is removed before what it points at."""
    _index_tables()
    remaining = set(section_names)
    ordered: List[str] = []
    while remaining:
        # A section can go once nothing left points at it
        free = [name for name in remaining
                if not any(name in _points_at(other)
                           for other in remaining
                           if other != name)]
        if not free:
            # A cycle: order within it cannot be decided, so take the rest as
            # they come and let the database complain if it must.
            ordered.extend(sorted(remaining))
            break
        for name in sorted(free):
            ordered.append(name)
            remaining.discard(name)
    return ordered


def rows_to_remove(section_name: str, archived_rows: List[Dict[str, Any]],
                   plan: RestorePlan) -> List[Any]:
    """Primary keys of the rows here that the archive does not carry."""
    section = SECTIONS[section_name]
    if section.identity == ('id',):
        return []          # singleton configuration: nothing to prune
    if section_name == audit_ids.SECTION and plan.keep_audit_ids:
        return audit_ids.rows_to_remove(archived_rows, plan)

    archived = Counter()
    for row in archived_rows:
        archived.update(_archived_identities(section_name, section, row, plan))
    present = plan.target_ids.get(section_name) or {}
    shared = plan.shared.get(section_name) or {}
    doomed = [target_id for key, target_id in present.items()
              if key not in archived and key not in shared]
    # An identity several rows share keeps, oldest first, as many as the archive carries
    for key, ids in shared.items():
        gone = ids[archived.get(key, 0):]
        doomed.extend(gone)
        taken = _UNBOUND_TAKEN if unbound_of_known_idp(section_name, key) else None
        plan.warnings.append(shared_identity_warning(section_name, key, ids, 'removed', gone, taken=taken))
    # No archived row can be one whose identity misses a part
    incomplete = plan.incomplete.get(section_name) or []
    if incomplete:
        doomed.extend(incomplete)
        plan.warnings.append(
            f"{section_name}: {len(incomplete)} row(s) here without a complete "
            f"{'/'.join(section.identity)} (id {', '.join(map(str, incomplete))}) are removed, "
            "then those the archive carries are restored from it as new rows")
    return doomed


def _archived_identities(section_name: str, section, row: Dict[str, Any],
                        plan: RestorePlan) -> Set[Tuple]:
    """Every spelling of an archived row's identity that could match here.

    A section identified by what it points at carries the source's numbers;
    they are a spelling here only when `plan.source_numbers_hold` says the
    archive is this database's and the numbers still name the same rows.
    """
    if section_name == 'user_sso_identities':
        return _archived_sso_identities(row, plan)
    resolved, raw = [], []
    for field_name in section.identity:
        raw.append(row.get(field_name))
        if field_name in section.references:
            resolved.append(plan.resolve(section_name, row, field_name))
        else:
            resolved.append(row.get(field_name))

    temporal = _temporal_identity(section_name)
    by_reference = any(name in section.references for name in section.identity)
    spellings = set()
    if not by_reference or plan.source_numbers_hold(section_name, row):
        spellings.add(tuple(_normalise(value, name in temporal)
                            for name, value in zip(section.identity, raw)))
    if any(value is not None for value in resolved):
        spellings.add(tuple(_normalise(value, name in temporal)
                            for name, value in zip(section.identity, resolved)))
    return spellings


def _archived_sso_identities(row: Dict[str, Any], plan: RestorePlan) -> Set[Tuple]:
    """The spellings of an archived identity row, in the key its rows here are indexed by."""
    section = 'user_sso_identities'
    spellings = set()
    candidates = [(plan.resolve(section, row, 'user_id'), plan.resolve(section, row, 'provider_id'))]
    if plan.source_numbers_hold(section, row):
        candidates.append((row.get('user_id'), row.get('provider_id')))
    for user_id, provider_id in candidates:
        if user_id is not None:
            spellings.add(sso_identity_key(user_id, provider_id, row.get('orphan_of'),
                                           row.get('external_id')))
    return spellings


# Tables a replacing restore does not prune itself, and why their rows may go.
# A row pointing at a removed row loses that link where the column allows it,
# and goes with the row otherwise (see REMOVED_WITH_TARGET).
DEPENDENT_TABLES: Dict[str, str] = {
    'crl_metadata': 'regenerated from the authorities',
    'crls': 'legacy CRL rows, named by the refid of their authority',
    'ocsp_responses': 'a response cache',
    'est_signer_certs': 'which certificate signs EST key packages; a new one is issued on first use',
    'user_sessions': 'live sessions, revoked after every restore anyway',
    'pro_sso_sessions': 'live SSO sessions',
    'webauthn_challenges': 'single-use challenges',
    'acme_orders': 'in-flight protocol state of the ACME server',
    'acme_authorizations': 'in-flight protocol state, tied to orders and accounts',
    'acme_challenges': 'in-flight protocol state, tied to authorizations',
    'acme_proxy_dns_challenges': 'expected TXT values of in-flight proxy orders',
    'acme_proxy_challenge_links': 'which in-flight proxy order a challenge belongs to',
    # Carried by default since 2.250, so pruned with the rest; listed for an
    # archive without them (older, or an include map). Unlinked as deleting
    # the certificate, account or user they name does.
    'acme_client_orders': 'carried since 2.250; an older archive lacks them',
    'approval_requests': 'carried since 2.250; an older archive lacks them',
    'key_recovery_requests': 'carried since 2.250; an older archive lacks them',
    # Optional sections, absent from an archive unless asked for.
    'msca_requests': 'history, carried only when asked for',
    'scep_requests': 'history, carried only when asked for',
    'discovery_scan_runs': 'history, carried only when asked for',
    'discovered_certificates': 'history, carried only when asked for',
    'discovery_host_results': 'what the last scans made of each host, removed with its scan',
    'revoked_serials': 'a revocation outlives its certificate; the serial stays revoked',
    # Queues: a pending delivery would reach whichever row takes the number
    'webhook_deliveries': 'delivery queue, removed with its endpoint as deleting it does',
    'deploy_deliveries': 'delivery queue, removed with its binding as deleting it does',
    'auto_renewal_failures': 'state of the last auto-renewal pass, removed with its certificate',
    'pro_sso_saml_message_ids': 'replay cache of SAML message ids',
    'pro_sso_sign_in_tests': 'sign-in tests: reports minutes long, emptied rows kept a day',
    # 3.0 only: a 2.254 archive carries the provider on the account row instead
    'user_sso_identities': 'not in a 2.254 archive; removed with its account, orphaned with its provider',
    'ssh_krls': 'the published KRL of an SSH CA, rebuilt from its revoked certificates',
    'ssh_host_enrollment_tokens': 'single-use tokens valid for hours, removed with their CA as deleting it does',
    # Not in an archive before 3.5: removed with their role, group or CA, a narrower scope
    'custom_role_ca_scopes': 'not in an archive before 3.5; removed with the role or CA it names',
    'group_ca_scopes': 'not in an archive before 3.5; removed with the group or CA it names',
    # Not in an archive before 3.7, or left out by an include map (#481)
    'scep_ra_certs': 'not in an archive before 3.7; removed with the profile or certificate it names',
    # Not in an archive before 3.17 (#537)
    'code_signing_profiles': 'not in an archive before 3.17; removed with the certificate it signs with',
    'code_signing_profile_keys': 'not in an archive before 3.17; removed with the profile or API key it binds',
    'code_signatures': 'not in an archive before 3.17; a line keeps the name of its profile',
}

# Links the schema holds without a foreign key, handled as if it had one: SQLite
# hands a removed row's id to the next row inserted, and a refid outlives its row.
SOFT_LINKS = (
    ('crls', 'caref', 'certificate_authorities', 'refid'),
    ('certificates', 'related_certificate_id', 'certificates', 'id'),
    ('certificates', 'version_of_id', 'certificates', 'id'),
    ('certificates', 'windows_profile_id', 'windows_enrollment_profiles', 'id'),
    ('deploy_bindings', 'attention_successor_id', 'certificates', 'id'),
    ('auto_renewal_failures', 'certificate_id', 'certificates', 'id'),
    ('scep_profiles', 'template_id', 'certificate_templates', 'id'),
    ('scep_requests', 'profile_id', 'scep_profiles', 'id'),
    ('acme_eab_credentials', 'created_by_user_id', 'users', 'id'),
    ('acme_eab_credentials', 'revoked_by_user_id', 'users', 'id'),
    ('acme_dns_update_keys', 'created_by_user_id', 'users', 'id'),
    ('acme_proxy_dns_challenges', 'acme_client_account_id', 'acme_client_accounts', 'id'),
    ('pro_sso_saml_message_ids', 'provider_id', 'pro_sso_providers', 'id'),
    ('pro_sso_sign_in_tests', 'provider_id', 'pro_sso_providers', 'id'),
    ('pro_sso_sign_in_tests', 'user_id', 'users', 'id'),
    ('revoked_serials', 'certificate_id', 'certificates', 'id'),
    ('key_recovery_requests', 'cert_id', 'certificates', 'id'),
    # The CA a request is filtered by (#464): a removed CA leaves it to global holders only
    ('approval_requests', 'ca_id', 'certificate_authorities', 'id'),
    ('webhook_deliveries', 'endpoint_id', 'webhook_endpoints', 'id'),
    ('deploy_deliveries', 'binding_id', 'deploy_bindings', 'id'),
    ('deploy_deliveries', 'binding_id', 'crl_deploy_bindings', 'id'),
    ('code_signing_profiles', 'certificate_refid', 'certificates', 'refid'),
    ('code_signing_profile_keys', 'key_hash', 'api_keys', 'key_hash'),
    ('code_signatures', 'profile_id', 'code_signing_profiles', 'id'),
    ('ssh_host_enrollment_tokens', 'used_by_host_id', 'ssh_hosts', 'id'),
    ('ssh_hosts', 'token_id', 'ssh_host_enrollment_tokens', 'id'),
)

# An optional link the schema never enforced is emptied wherever it lives.
_SOFT_COLUMNS = {(table, column) for table, column, _target, _key in SOFT_LINKS}

# A link whose column names one table or another, told apart by a second column.
_SOFT_SCOPE = {
    ('deploy_deliveries', 'binding_id', 'deploy_bindings'): ('binding_type', 'certificate'),
    ('deploy_deliveries', 'binding_id', 'crl_deploy_bindings'): ('binding_type', 'crl'),
}


def link_scope(dependent, column, named):
    """The condition a row of `dependent` meets to point into `named`'s table."""
    scope = _SOFT_SCOPE.get((dependent.name, column.name, named.table.name))
    return dependent.c[scope[0]] == scope[1] if scope else true()

# A request still open on a removed certificate is closed, never repointed.
CLOSED_WITH_TARGET = {('key_recovery_requests', 'cert_id')}

# An approval request outlives the certificate it produced, as when the certificate is deleted.
KEPT_WITHOUT_CERTIFICATE = ('approval_requests', 'certificate_id')
# Nor does one still open go on without its account: cancelled, as when the account is deleted.
CANCELLED_WITH_REQUESTER = ('approval_requests', 'requester_id')

# Links whose row goes with the row it names although the column allows none:
# an ACME authorization of an order or account that is gone, as deleting the account does.
REMOVED_WITH_TARGET = {('acme_authorizations', 'order_id'), ('acme_authorizations', 'account_id')}

# An identity row whose provider goes keeps that provider's IdP key, as deleting the provider
# does: only a provider for the exact same IdP takes it back (OIDC Core §5.7).
ORPHANED_WITH_PROVIDER = ('user_sso_identities', 'provider_id')

# Rows removed only after the writes, once their deletion blockers have nothing to say: the
# rows they would leave dangling (SQLite enforces no key) are known only then.
BLOCKED_DELETIONS = {'ad_connector': 'connector_deletion_blockers'}

_CHUNK = 500
_FOREIGN_KEYS_INTO: Optional[Dict[str, List[Tuple[Any, Any, Any]]]] = None


def _foreign_keys_into(table_name: str) -> List[Tuple[Any, Any, Any]]:
    """(dependent table, its column, the column it names) for every key into a table."""
    global _FOREIGN_KEYS_INTO
    if _FOREIGN_KEYS_INTO is None:
        from services.database_admin.helpers import _force_register_all_models
        _force_register_all_models()
        index: Dict[str, List[Tuple[Any, Any, Any]]] = {}
        tables = db.metadata.tables
        for table in tables.values():
            for column in table.columns:
                for foreign_key in column.foreign_keys:
                    index.setdefault(foreign_key.column.table.name, []).append(
                        (table, column, foreign_key.column))
        for name, column, target, key in SOFT_LINKS:
            if name in tables and target in tables:
                index.setdefault(target, []).append(
                    (tables[name], tables[name].c[column], tables[target].c[key]))
        _FOREIGN_KEYS_INTO = index
    return _FOREIGN_KEYS_INTO.get(table_name, [])


def _chunks(values: Iterable[Any]) -> Iterable[List[Any]]:
    values = list(values)
    for start in range(0, len(values), _CHUNK):
        yield values[start:start + _CHUNK]


def _table_of(section_name: str):
    return load_model(SECTIONS[section_name]).__table__


def _primary(table):
    columns = list(table.primary_key.columns)
    return columns[0] if len(columns) == 1 else None


def _select(columns, where_column, values, scope=None) -> List[Tuple]:
    found = []
    scope = true() if scope is None else scope
    for chunk in _chunks(values):
        found.extend(db.session.execute(
            select(*columns).where(where_column.in_(chunk), scope)).all())
    return found


@dataclass
class Replacement:
    """What a replacing restore removes, decided before the first write."""

    order: List[str]
    doomed: Dict[str, Set[Any]]
    pruned: Set[str]
    deferred: Dict[str, Set[Any]] = field(default_factory=dict)
    # Rows that give their name up to an archived row: they must go before the writes
    displaced: Dict[str, Set[Any]] = field(default_factory=dict)
    # Rows the archive carries under another name: renamed in place once the names are free
    renamed_here: Dict[str, Dict[Any, Tuple[str, str]]] = field(default_factory=dict)
    removed: Dict[str, int] = field(default_factory=dict)
    cleared: Dict[str, int] = field(default_factory=dict)
    unlinked: Dict[str, int] = field(default_factory=dict)
    closed: Dict[str, int] = field(default_factory=dict)

    def report(self) -> Dict[str, Any]:
        return {'removed': dict(self.removed), 'cleared_dependents': dict(self.cleared),
                'unlinked_dependents': dict(self.unlinked),
                'closed_dependents': dict(self.closed)}


def plan_replacement(backup_data: Dict[str, Any], plan: RestorePlan, sections: Set[str], *,
                     keep: Optional[Dict[str, Set[Any]]] = None,
                     displaced: Optional[Dict[str, Set[Any]]] = None,
                     renamed_here: Optional[Dict[str, Dict[Any, Tuple[str, str]]]] = None
                     ) -> Replacement:
    """The rows each pruned section loses, in the order they can go."""
    _index_tables()
    keep = {name: set(ids) for name, ids in (keep or {}).items()}
    displaced = displaced or {}
    renamed_here = {name: dict(rows) for name, rows in (renamed_here or {}).items() if rows}
    for name, rows in renamed_here.items():
        keep.setdefault(name, set()).update(rows)
    pruned = {name for name in sections
              if isinstance(backup_data.get(name), list) and name not in MERGED_ONLY}
    doomed: Dict[str, Set[Any]] = {}
    for name in pruned:
        ids = set(rows_to_remove(name, backup_data[name], plan)) | set(displaced.get(name, ()))
        ids -= set(keep.get(name, ()))
        if ids:
            doomed[name] = ids
    return Replacement(order=[name for name in deletion_order(set(doomed))],
                       doomed=doomed, pruned=pruned,
                       displaced={name: set(ids) for name, ids in displaced.items() if ids},
                       renamed_here=renamed_here)


def remove_before_writes(replacement: Replacement) -> Replacement:
    """Detach or clear what points at the doomed rows, then remove them.

    A doomed row that a kept row names through a column that cannot be empty
    waits for the writes, which point that row elsewhere.
    """
    _index_tables()
    db.session.flush()
    _defer_what_kept_rows_need(replacement)
    for name, ids in replacement.displaced.items():
        waiting = ids & replacement.deferred.get(name, set())
        if waiting:
            # The archived row would be written over it, and then removed with it
            raise RestoreConflictError(
                f"Refusing to restore: {describe_row(name, next(iter(waiting)))} gives its "
                "name up to an archived row, but a row the restore keeps still points at it. "
                "Nothing has been changed.")
    for name in replacement.order:
        table = _table_of(name)
        _detach_kept_rows(replacement, name, table)
        _release_dependents(replacement, table, _primary(table), replacement.doomed[name], name)
    for name in replacement.order:
        _delete(replacement, name, replacement.doomed[name] - replacement.deferred.get(name, set()))
    _rename_in_place(replacement)
    _release_waiting_hsm_keys(replacement)
    db.session.expire_all()
    return replacement


def _rename_in_place(replacement: Replacement) -> None:
    """Each kept row takes the archive's name, freed by the deletions just made.

    Through a unique placeholder first, so rows trading names never collide.
    """
    for name, rows in replacement.renamed_here.items():
        table = _table_of(name)
        primary = _primary(table)
        for final in (False, True):
            for row_id, (column, value) in sorted(rows.items()):
                value = value if final else f'restore-{uuid.uuid4().hex}'
                db.session.execute(table.update().where(primary == row_id).values({column: value}))


# An authority that waits for the writes goes with them: its HSM key is free for an archived one now
_HSM_KEY_HOLDERS = ('certificate_authorities', 'ssh_cas')


def _release_waiting_hsm_keys(replacement: Replacement) -> None:
    for name in _HSM_KEY_HOLDERS:
        waiting = replacement.deferred.get(name)
        if not waiting:
            continue
        table = _table_of(name)
        for chunk in _chunks(waiting):
            db.session.execute(table.update().where(_primary(table).in_(chunk)).values(hsm_key_id=None))


def remove_after_writes(replacement: Replacement) -> Replacement:
    """Remove the rows that had to wait; refused if something still needs one."""
    if not any(replacement.deferred.values()):
        return replacement
    _index_tables()
    db.session.flush()
    for name in replacement.order:
        waiting = replacement.deferred.get(name)
        if not waiting:
            continue
        table = _table_of(name)
        primary = _primary(table)
        _refuse_blocked(name, waiting)
        for dependent, column, named in _foreign_keys_into(table.name):
            dependent_section = _SECTION_OF_TABLE.get(dependent.name)
            if dependent_section not in replacement.pruned or _primary(dependent) is None:
                continue
            values = {row[0] for row in _select([named], primary, waiting)}
            dependent_primary = _primary(dependent)
            later = replacement.deferred.get(dependent_section, set())
            for row in _select([dependent_primary, column], column, values):
                if row[0] in later:
                    continue
                holder = next(key for key, value in _select([primary, named], named, [row[1]]))
                raise RestoreConflictError(
                    f"Refusing to restore: {describe_row(dependent_section, row[0])} "
                    f"still points at {describe_row(name, holder)}, which the restore "
                    "removes. Nothing has been changed.")
        _delete(replacement, name, waiting)
    db.session.expire_all()
    return replacement


def _refuse_blocked(name: str, ids: Set[Any]) -> None:
    """Refused when a deletion blocker of the section still holds one of these rows."""
    if name not in BLOCKED_DELETIONS:
        return
    from services import deletion_blockers
    blockers = getattr(deletion_blockers, BLOCKED_DELETIONS[name])
    model = load_model(SECTIONS[name])
    for row_id in sorted(ids):
        blocker = deletion_blockers.first_blocker(blockers(db.session.get(model, row_id)))
        if blocker is not None:
            raise RestoreConflictError(
                f"Refusing to restore: the archive removes {describe_row(name, row_id)}. "
                f"{blocker.message} Nothing has been changed.")


def _defer_what_kept_rows_need(replacement: Replacement) -> None:
    """Doomed rows a kept row names through a required column, and what they need."""
    deferred = defaultdict(set)
    for name, ids in replacement.doomed.items():
        table = _table_of(name)
        primary = _primary(table)
        for dependent, column, named in _foreign_keys_into(table.name):
            dependent_section = _SECTION_OF_TABLE.get(dependent.name)
            if (dependent_section not in replacement.pruned or column.nullable
                    or _primary(dependent) is None
                    or (dependent.name, column.name) in CLOSED_WITH_TARGET):
                continue    # a carried recovery request keeps its status from the archive
            by_value = defaultdict(set)
            for key, value in _select([primary, named], primary, ids):
                by_value[value].add(key)
            gone = replacement.doomed.get(dependent_section, set())
            for key, value in _select([_primary(dependent), column], column, by_value):
                if key not in gone:
                    deferred[name].update(by_value[value])

    for name, ids in replacement.doomed.items():
        if name in BLOCKED_DELETIONS:
            deferred[name].update(ids - replacement.displaced.get(name, set()))

    # A row that waits keeps what it points at waiting too.
    pending = [(name, set(ids)) for name, ids in deferred.items()]
    while pending:
        name, ids = pending.pop()
        table = _table_of(name)
        primary = _primary(table)
        for column in table.columns:
            for foreign_key in column.foreign_keys:
                target = _SECTION_OF_TABLE.get(foreign_key.column.table.name)
                if target is None or target not in replacement.doomed:
                    continue
                values = {row[0] for row in _select([column], primary, ids) if row[0] is not None}
                target_table = foreign_key.column.table
                needed = {row[0] for row in _select([_primary(target_table)],
                                                    foreign_key.column, values)}
                needed &= replacement.doomed[target]
                fresh = needed - deferred[target]
                if fresh:
                    deferred[target].update(fresh)
                    pending.append((target, fresh))
    replacement.deferred = {name: ids for name, ids in deferred.items() if ids}


def _detach_kept_rows(replacement: Replacement, name: str, table) -> None:
    """Kept rows naming a doomed row through an optional column: the writes set it again.
    A kept identity of a removed provider becomes an orphan of its IdP instead: the writes
    add the archive's row beside it."""
    primary = _primary(table)
    ids = replacement.doomed[name]
    for dependent, column, named in _foreign_keys_into(table.name):
        dependent_section = _SECTION_OF_TABLE.get(dependent.name)
        if (dependent_section not in replacement.pruned or not column.nullable
                or _primary(dependent) is None):
            continue
        values = [row[0] for row in _select([named], primary, ids)]
        gone = replacement.doomed.get(dependent_section, set())
        dependent_primary = _primary(dependent)
        kept = [row[0] for row in _select([dependent_primary], column, values)
                if row[0] not in gone]
        if (dependent.name, column.name) == ORPHANED_WITH_PROVIDER:
            _orphan_identities(replacement, dependent, values, only=kept)
            continue
        for chunk in _chunks(kept):
            db.session.execute(update(dependent).where(dependent_primary.in_(chunk))
                               .values({column.name: None}))


def _release_dependents(replacement: Replacement, table, key_column, keys, owner: str) -> None:
    """Rows of the tables this archive does not prune that point at rows about to go."""
    if not keys:
        return
    for dependent, column, named in _foreign_keys_into(table.name):
        dependent_section = _SECTION_OF_TABLE.get(dependent.name)
        if dependent_section in replacement.pruned:
            continue    # pruned itself, or detached above
        if dependent is table:
            continue    # a row naming another of the same table goes in the same statement
        values = [row[0] for row in _select([named], key_column, keys)]
        if not values:
            continue
        scope = link_scope(dependent, column, named)
        pointing = _select([column], column, values, scope)
        if not pointing:
            continue
        unenforced = (dependent.name, column.name) in _SOFT_COLUMNS and column.nullable
        if dependent.name not in DEPENDENT_TABLES and not unenforced:
            holder = _select([key_column], named, [pointing[0][0]])[0][0]
            raise RestoreConflictError(
                f"Refusing to restore: the archive removes {describe_row(owner, holder)}, "
                f"which {len(pointing)} row(s) of '{dependent.name}' still point at, and "
                "this archive does not carry that table. Nothing has been changed.")
        if (dependent.name, column.name) in CLOSED_WITH_TARGET:
            _close_requests(replacement, dependent, column, values)
            continue
        if (dependent.name, column.name) == ORPHANED_WITH_PROVIDER:
            _orphan_identities(replacement, dependent, values)
            continue
        if (dependent.name, column.name) == KEPT_WITHOUT_CERTIFICATE:
            from services.approval_evidence import release_certificates
            for chunk in _chunks(values):
                _count(replacement.unlinked, f'{dependent.name}.{column.name}', release_certificates(chunk))
            db.session.flush()
            continue
        if (dependent.name, column.name) == CANCELLED_WITH_REQUESTER:
            from models import User
            from services.approval_evidence import release_account
            for (user_id,) in set(map(tuple, pointing)):
                release_account(db.session.get(User, user_id), 'system')
            _count(replacement.unlinked, f'{dependent.name}.{column.name}', len(pointing))
            continue
        if column.nullable and (dependent.name, column.name) not in REMOVED_WITH_TARGET:
            for chunk in _chunks(values):
                result = db.session.execute(update(dependent).where(column.in_(chunk), scope)
                                            .values({column.name: None}))
                _count(replacement.unlinked, f'{dependent.name}.{column.name}', result.rowcount)
            continue
        # The rows go: first whatever points at them in turn
        dependent_primary = _primary(dependent)
        if dependent_primary is not None:
            doomed_here = [row[0] for row in _select([dependent_primary], column, values, scope)]
            _release_dependents(replacement, dependent, dependent_primary, doomed_here,
                                dependent.name)
        for chunk in _chunks(values):
            result = db.session.execute(delete(dependent).where(column.in_(chunk), scope))
            _count(replacement.cleared, dependent.name, result.rowcount)


def _orphan_identities(replacement: Replacement, table, provider_ids, only=None) -> None:
    """The identity rows of removed providers become orphans of their IdP; *only* names the
    rows concerned when some of them are removed too."""
    from models.sso import SSOProvider

    for provider in SSOProvider.query.filter(SSOProvider.id.in_(provider_ids)):
        mine = table.c.provider_id == provider.id
        scopes = [mine] if only is None else [mine & _primary(table).in_(chunk)
                                              for chunk in _chunks(only)]
        for scope in scopes:
            result = db.session.execute(update(table).where(scope)
                                        .values(provider_id=None, orphan_of=provider.idp_key()))
            _count(replacement.unlinked, f'{table.name}.provider_id', result.rowcount)


def _close_requests(replacement: Replacement, table, column, values) -> None:
    """Open key recovery requests on a removed certificate are cancelled, with a note."""
    from models.key_recovery import STATUS_APPROVED, STATUS_CANCELLED, STATUS_PENDING
    from utils.datetime_utils import utc_now

    for chunk in _chunks(values):
        result = db.session.execute(
            update(table).where(column.in_(chunk),
                                table.c.status.in_([STATUS_PENDING, STATUS_APPROVED]))
            .values(status=STATUS_CANCELLED, decided_by='restore', decided_at=utc_now(),
                    decision_note='Cancelled by a restore that removed the certificate'))
        _count(replacement.closed, table.name, result.rowcount)


def _delete(replacement: Replacement, name: str, ids: Set[Any]) -> None:
    if not ids:
        return
    table = _table_of(name)
    primary = _primary(table)
    count = 0
    for chunk in _chunks(sorted(ids)):
        count += db.session.execute(delete(table).where(primary.in_(chunk))).rowcount
    replacement.removed[name] = replacement.removed.get(name, 0) + count
    logger.info("Restore: removed %d row(s) from '%s' that the archive does not carry",
                count, name)


def _count(counter: Dict[str, int], key: str, value: int) -> None:
    if value:
        counter[key] = counter.get(key, 0) + value
        logger.info("Restore: %s: %d row(s) pointing at a removed row", key, value)


def replace_sections(backup_data: Dict[str, Any], plan: RestorePlan,
                     sections: Set[str], *, keep: Dict[str, Set[Any]] = None
                     ) -> Dict[str, int]:
    """Remove, from the sections the archive carries, what it does not hold.

    Both phases at once, for a caller with nothing to write in between.
    """
    replacement = plan_replacement(backup_data, plan, sections, keep=keep)
    remove_before_writes(replacement)
    remove_after_writes(replacement)
    return replacement.removed
