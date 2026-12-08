"""Deleting a CA with the sub-CAs and certificates below it (#490), all or nothing.

The tree is the CA and every CA whose ``caref`` leads to it; its certificates are those whose
``caref`` names a CA of the tree. One transaction deletes them leaves first (a CA's certificates,
then the CA, each sub-CA before its parent); the files and every audit entry follow the commit.
"""
import logging
from time import monotonic

from auth import ca_scope
from models import CA, Certificate, db
from services.audit_service import AuditService
from services.deletion_blockers import ca_deletion_blockers

logger = logging.getLogger(__name__)

OUT_OF_SCOPE = 'Outside your scope: your permission to delete certificates does not cover this CA.'

# One request deletes this many certificates at most; past a third of the worker timeout the
# staging gives up, so the worker is never killed mid-transaction
MAX_TREE_CERTIFICATES = 2000
ONE_BY_ONE = 'delete its sub-CAs one by one first, each with what it issued, then this CA.'


class TreeRefused(Exception):
    """A deletion refused before anything was written: status, message and the blockers."""

    def __init__(self, status, message, blockers=()):
        super().__init__(message)
        self.status = status
        self.message = message
        self.blockers = list(blockers)


def ca_name(ca) -> str:
    """The name the confirmation is typed against: the CA's name, else its common name."""
    return (ca.descr or '').strip() or ca.common_name or f'CA #{ca.id}'


def tree_of(root) -> list:
    """``root`` and every CA below it through ``caref``, each CA after all those below it."""
    order, seen, stack = [], {root.id}, [(root, False)]
    while stack:
        ca, expanded = stack.pop()
        if expanded:
            order.append(ca)
            continue
        stack.append((ca, True))
        children = CA.query.filter(CA.caref == ca.refid).order_by(CA.id.desc()).all() if ca.refid else []
        for child in children:
            if child.id not in seen:  # a loop of carefs is walked once
                seen.add(child.id)
                stack.append((child, False))
    return order


def _certificates_of(ca) -> list:
    return Certificate.query.filter(Certificate.caref == ca.refid).order_by(Certificate.id).all() \
        if ca.refid else []


def _count_certificates(cas) -> int:
    refids = [ca.refid for ca in cas if ca.refid]
    return Certificate.query.filter(Certificate.caref.in_(refids)).count() if refids else 0


def tree_blockers(cas) -> list:
    """What still forbids deleting the tree, root first: the CAs the caller's delete:certificates
    does not cover, and every blocker of a single CA but its sub-CAs and certificates."""
    deletable = ca_scope.scope_of('delete:certificates')
    readable = ca_scope.scope_of('read:cas')
    found = []
    refids = {ca.refid for ca in cas if ca.refid}
    for ca in reversed(cas):
        if not ca_scope.covers(deletable, ca.id):
            # A CA the caller does not read is named by number only, and nothing more is said
            shown = ca_name(ca) if ca_scope.covers(readable, ca.id) else f'CA #{ca.id}'
            found.append({'ca_id': ca.id, 'ca_name': shown, 'reason': 'out_of_scope',
                          'message': OUT_OF_SCOPE, 'names': [], 'count': 0})
            continue
        for blocker in ca_deletion_blockers(ca, tree=True, tree_refids=refids):
            found.append({'ca_id': ca.id, 'ca_name': ca_name(ca), 'reason': 'binding',
                          'message': blocker.message, 'names': list(blocker.names), 'count': blocker.count})
    return found


def _enrolments_preview(cas) -> dict:
    """The mTLS enrolments the deletion withdraws: their count, whether the caller's own is one,
    and the accounts by name for a caller who reads users."""
    from flask import g
    from auth.unified import has_permission
    from services.mtls_enrollment import enrolments_issued_by
    enrolments = enrolments_issued_by(cas)
    caller = getattr(getattr(g, 'current_user', None), 'id', None)
    found = {'mtls_enrolments': len(enrolments),
             'includes_own_enrolment': any(e.user_id == caller for e in enrolments)}
    if has_permission('read:users', getattr(g, 'permissions', None) or []):
        from models import User
        ids = sorted({e.user_id for e in enrolments})
        found['mtls_accounts'] = sorted(u for (u,) in db.session.query(User.username).filter(User.id.in_(ids))) \
            if ids else []
    return found


def _size_blocker(root, certificates):
    """The refusal of a tree holding more certificates than one request deletes, or None."""
    if certificates <= MAX_TREE_CERTIFICATES:
        return None
    return {'ca_id': root.id, 'ca_name': ca_name(root), 'reason': 'too_large', 'names': [], 'count': certificates,
            'max_certificates': MAX_TREE_CERTIFICATES,
            'message': f'The tree holds {certificates} certificates, more than the '
                       f'{MAX_TREE_CERTIFICATES} one deletion takes: {ONE_BY_ONE}'}


def preview(root) -> dict:
    """What deleting ``root`` with what it issued would remove, and what refuses it. Reads only."""
    cas = tree_of(root)
    certificates = _count_certificates(cas)
    size = _size_blocker(root, certificates)
    blockers = ([size] if size else []) + tree_blockers(cas)
    return {'id': root.id, 'name': ca_name(root), 'cas': len(cas), 'sub_cas': len(cas) - 1,
            'certificates': certificates, **_enrolments_preview(cas),
            'blockers': blockers, 'can_delete': not blockers}


def _lock_tree(root) -> list:
    """The tree read again under the lock of every CA in it, by ascending id (FOR UPDATE on
    PostgreSQL, the database write lock on SQLite). Guaranteed: a sub-CA written through the ORM
    locks its parent's row at its flush (models.ca_parent_lock), so it waits for this commit and
    is then refused, or committed first and is found here. Not guaranteed by the locks alone under
    READ COMMITTED: a row given a parent outside the ORM; ``_grown`` checks for it before the commit."""
    from services.import_service import lock_ca_row
    locked = set()
    while True:
        cas = tree_of(root)
        ids = sorted({ca.id for ca in cas} - locked)
        if not ids:
            return cas
        for ca_id in ids:
            if lock_ca_row(ca_id) is None:
                raise TreeRefused(409, 'A CA of the tree was deleted meanwhile. Try again.')
            locked.add(ca_id)


def _grown(cas) -> bool:
    """Whether a CA outside ``cas`` names one of them as parent: the tree grew while it was staged."""
    refids = [ca.refid for ca in cas if ca.refid]
    ids = [ca.id for ca in cas]
    return bool(refids) and db.session.query(CA.id).filter(
        CA.caref.in_(refids), CA.id.notin_(ids)).first() is not None


RETRY = 'The tree changed while it was being deleted: nothing was deleted. Try again.'


def _fail_audit(root_id, root_name, username, reason):
    AuditService.log_action(
        action='ca_tree_deleted', resource_type='ca', resource_id=root_id, resource_name=root_name,
        details=f'Failed to delete CA {root_name} with what it issued: {reason}; nothing was deleted',
        success=False, username=username)


def delete_tree(root_id: int, confirm, username: str) -> dict:
    """Delete the CA ``root_id``, its sub-CAs and their certificates, or nothing.

    ``confirm`` is the CA's name as the caller typed it. Raises ``TreeRefused`` (404, 400, 409)
    before anything is written; any failure while staging or committing rolls the whole back.
    """
    from services.ca_service import CAService
    from services.cert_service import CertificateService

    root = db.session.get(CA, root_id)
    if root is None:
        raise TreeRefused(404, 'CA not found')
    root_name = ca_name(root)
    if not isinstance(confirm, str) or confirm.strip() != root_name:
        raise TreeRefused(400, 'Type the name of the CA exactly to confirm the deletion.')

    try:
        cas = _lock_tree(root)
        size = _size_blocker(root, _count_certificates(cas))
        if size:
            raise TreeRefused(409, size['message'], [size])
        blockers = tree_blockers(cas)
        if blockers:
            raise TreeRefused(409, f'Cannot delete CA {root_name} with what it issued: '
                                   f'{len(blockers)} blocker(s) remain.', blockers)
        from worker_timeout import worker_timeout
        from services import mtls_enrollment
        budget_ends = monotonic() + worker_timeout() / 3

        def within_budget():
            if monotonic() > budget_ends:
                raise TreeRefused(409, f'Deleting CA {root_name} with what it issued takes too long: '
                                       f'nothing was deleted; {ONE_BY_ONE}')
        # One pass over the enrolments for the whole tree, each one under the CA that signed it
        enrolments = mtls_enrollment.enrolments_by_issuer(cas)
        staged_certs, staged_cas = [], []
        for ca in cas:
            for cert in _certificates_of(ca):
                within_budget()
                staged = CertificateService.stage_certificate_deletion(cert, username, strict=True)
                CertificateService.stage_certificate_row_removal(cert, staged)
                staged_certs.append(staged)
            # The certificates' deletes reach the database before their CA's (foreign key)
            db.session.flush()
            staged_cas.append(CAService.stage_ca_deletion(ca, username, enrolments.get(ca.refid, [])))
            db.session.flush()
            within_budget()
        if _grown(cas):
            raise TreeRefused(409, RETRY)
        db.session.commit()
    except TreeRefused:
        db.session.rollback()
        raise
    except Exception as e:
        from utils.db_transaction import is_deadlock
        if is_deadlock(e):
            # Another writer took the rows in the other order: PostgreSQL aborted this side
            db.session.rollback()
            raise TreeRefused(409, RETRY) from None
        db.session.rollback()
        logger.error(f'Deleting CA {root_id} with what it issued failed: {e}', exc_info=True)
        _fail_audit(root_id, root_name, username, 'the database refused the deletion')
        raise

    # Committed: the files and the ledger follow, leaves first as they were deleted
    for staged in staged_certs:
        CertificateService.finish_certificate_deletion(staged, username)
    for staged in staged_cas:
        CAService.finish_ca_deletion(staged, username)
    counts = {'cas': len(staged_cas), 'sub_cas': len(staged_cas) - 1,
              'certificates': len(staged_certs),
              'mtls_enrolments': sum(len(staged.enrolments) for staged in staged_cas)}
    AuditService.log_action(
        action='ca_tree_deleted', resource_type='ca', resource_id=root_id, resource_name=root_name,
        details=(f"Deleted CA {root_name} with what it issued: {counts['sub_cas']} sub-CA(s) and "
                 f"{counts['certificates']} certificate(s)"),
        username=username)
    return counts
