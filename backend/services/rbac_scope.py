"""The CA scope of a custom role or a group (#464): validation, storage, audit wording.

A holder gives ``permissions`` on every CA and ``scoped_permissions`` on its ``ca_ids`` only. A
permission in both lists is refused on write (ambiguous), read as global if a restore brings it.
"""
from models import CA, db
from models.ca_scope import CustomRoleCAScope, GroupCAScope

MAX_SCOPED_CAS = 1000
HOLDERS = {'rbac_role': (CustomRoleCAScope, 'role_id'), 'group': (GroupCAScope, 'group_id')}


class ScopeError(ValueError):
    """A 400 naming what the request got wrong."""


def ca_ids_of(resource_type, holder_id) -> list:
    model, column = HOLDERS[resource_type]
    if holder_id is None:
        return []
    return sorted(row.ca_id for row in model.query.filter(getattr(model, column) == holder_id))


def ca_ids_by(resource_type, holder_ids) -> dict:
    """``{holder id: sorted CA ids}`` for a whole list, read in one statement."""
    model, column = HOLDERS[resource_type]
    wanted = [i for i in holder_ids if i is not None]
    found = {i: [] for i in wanted}
    if wanted:
        for row in model.query.filter(getattr(model, column).in_(wanted)):
            found[getattr(row, column)].append(row.ca_id)
    return {i: sorted(ids) for i, ids in found.items()}


def clean_scoped(value, scopable, normalize=lambda p: p) -> list:
    """The ``scoped_permissions`` of a request, or ScopeError."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ScopeError('scoped_permissions must be a list')
    allowed, kept = set(scopable), []
    for perm in value:
        if not isinstance(perm, str) or not perm.strip():
            raise ScopeError('scoped_permissions must be non-empty strings')
        perm = normalize(perm)
        if perm not in allowed:
            raise ScopeError(f'Permission cannot be limited to CAs: {perm}')
        if perm not in kept:
            kept.append(perm)
    return kept


def clean_ca_ids(value) -> list:
    """The ``ca_ids`` of a request: existing CAs, or ScopeError."""
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_SCOPED_CAS:
        raise ScopeError(f'ca_ids must be a list of at most {MAX_SCOPED_CAS} CA ids')
    ids = []
    for ca_id in value:
        if isinstance(ca_id, bool) or not isinstance(ca_id, int):
            raise ScopeError('ca_ids must be integers')
        if ca_id not in ids:
            ids.append(ca_id)
    found = {row.id for row in CA.query.filter(CA.id.in_(ids))} if ids else set()
    missing = [ca_id for ca_id in ids if ca_id not in found]
    if missing:
        raise ScopeError(f'CA not found: {missing[0]}')
    return sorted(ids)


def check_overlap(permissions, scoped):
    both = [p for p in scoped if p in set(permissions or [])]
    if both:
        raise ScopeError(f'Permission both global and limited to CAs: {both[0]}')


# Held on every CA, write:cas reads every CA too (#504): a read:cas limited beside it is not a limit.
# A wildcard a role or group stores grants nothing (never grantable), so it never widens a limit.
def holds_write_cas(permissions) -> bool:
    return 'write:cas' in (permissions or ())


def fold_read_cas(permissions, scoped):
    """(permissions, scoped) with a read:cas limited beside write:cas moved to ``permissions``;
    None when nothing moves. A read:cas the holder does not limit is never added."""
    permissions, scoped = list(permissions or []), list(scoped or [])
    if 'read:cas' not in scoped or not holds_write_cas(permissions):
        return None
    return (permissions if 'read:cas' in permissions else permissions + ['read:cas'],
            [p for p in scoped if p != 'read:cas'])


def write_ca_ids(resource_type, holder_id, ca_ids):
    """Replace the holder's CA rows with ``ca_ids``, in the caller's transaction."""
    model, column = HOLDERS[resource_type]
    wanted = set(ca_ids)
    for row in model.query.filter(getattr(model, column) == holder_id).all():
        if row.ca_id in wanted:
            wanted.discard(row.ca_id)
        else:
            db.session.delete(row)
    db.session.add_all(model(**{column: holder_id, 'ca_id': ca_id}) for ca_id in sorted(wanted))


def drop_holder(resource_type, holder_id):
    """The holder's CA rows, deleted with it (SQLite enforces no foreign key)."""
    model, column = HOLDERS[resource_type]
    model.query.filter(getattr(model, column) == holder_id).delete(synchronize_session=False)


def drop_ca(ca_id) -> list:
    """Stage the removal of a deleted CA from every scope: [(resource_type, id, name)] touched."""
    from models.group import Group
    from models.rbac import CustomRole
    touched = []
    for resource_type, owner in (('rbac_role', CustomRole), ('group', Group)):
        model, column = HOLDERS[resource_type]
        holder_ids = [row[0] for row in db.session.query(getattr(model, column)).filter(model.ca_id == ca_id)]
        for holder in owner.query.filter(owner.id.in_(holder_ids)).all() if holder_ids else []:
            touched.append((resource_type, holder.id, holder.name))
        model.query.filter(model.ca_id == ca_id).delete(synchronize_session=False)
    return touched


def describe(scoped, ca_ids) -> str:
    """Audit wording of a scope."""
    if not scoped:
        return 'no permission limited to CAs'
    return f"{', '.join(scoped)} limited to CA(s) {', '.join(map(str, ca_ids)) or 'none'}"
