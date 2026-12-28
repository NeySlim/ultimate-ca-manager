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
    """A deletion refused before anything was deleted: status, message, the blockers, and the
    certificates of CAs in CA/Browser Forum mode revoked first, which stay revoked."""

    def __init__(self, status, message, blockers=(), revoked=0):
        super().__init__(message)
        self.status = status
        self.message = message
        self.blockers = list(blockers)
        self.revoked = revoked


DEFAULT_REVOCATION_REASON = 'cessationOfOperation'


def _cabf_refids(cas) -> list:
    """Refids of the CAs of ``cas`` in CA/Browser Forum mode."""
    from services.cabf.revocation import in_mode
    return [ca.refid for ca in cas if ca.refid and in_mode(ca)]


def _cabf_rows(cas, refids=None, only_id=None) -> list:
    """The certificates not expired that a CA of ``cas`` in CA/Browser Forum mode issued and that
    revoke_certificate would revoke: not revoked, by their row or their serial's record, or only
    held (the BR allow no hold for a subscriber: the cascade revokes them for good)."""
    from services.cert.issued_lookup import gravest_revocation, persisted_revocations_of
    from utils.datetime_utils import utc_now
    from utils.revocation_reasons import HOLD_REASONS
    refids = _cabf_refids(cas) if refids is None else refids
    if not refids:
        return []
    query = Certificate.query
    if only_id is not None:
        query = query.filter(Certificate.id == only_id)
    rows = query.filter(
        Certificate.caref.in_(refids),
        db.or_(Certificate.revoked.isnot(True), Certificate.revoke_reason.in_(HOLD_REASONS)),
        db.or_(Certificate.valid_to.is_(None), Certificate.valid_to > utc_now())).order_by(Certificate.id).all()
    records = persisted_revocations_of(rows)
    found = []
    for row in rows:
        holder = gravest_revocation(row if row.revoked else None, records.get(row.id))
        if holder is None or holder.revoke_reason in HOLD_REASONS:
            found.append(row)
    return found


def _cabf_to_revoke(cas) -> list:
    """Ids of the certificates the cascade revokes before deleting them (``_cabf_rows``)."""
    return [row.id for row in _cabf_rows(cas)]


REVOKE_OUT_OF_SCOPE = ('Outside your scope: your permission to revoke certificates does not cover this CA, '
                       'whose valid certificates are revoked before the deletion (CA/Browser Forum mode).')
POLICY_FAILED = 'The revocation policies could not be evaluated: nothing was revoked or deleted.'


class PolicyEvaluationFailed(Exception):
    """A revocation policy could not be weighed: the cascade revokes nothing (fails closed)."""


def _approval_policies_exist() -> bool:
    from models.policy import CertificatePolicy
    return any(p.applies_to('revocation')
               for p in CertificatePolicy.query.filter_by(is_active=True, requires_approval=True))


def revocation_blockers(cas, actor, within_budget=None) -> list:
    """What forbids the caller the revocations the cascade makes first: a CA in CA/Browser Forum
    mode its write:certificates does not cover, or (for anyone but an administrator, no actor
    included) a revocation policy requiring approval. Every certificate is weighed here, first."""
    rows = _cabf_rows(cas)
    if not rows:
        return []
    from services import approval_gate
    from services.deletion_blockers import _may_read
    from services.mtls_enrollment import _revocation_held
    by_refid = {}
    for row in rows:
        by_refid.setdefault(row.caref, []).append(row)
    writable = ca_scope.scope_of('write:certificates')
    readable = ca_scope.scope_of('read:cas')
    # No actor is no administrator: held like any other caller
    held = (actor is None or _revocation_held(actor)) and _approval_policies_exist()
    found = []
    for ca in reversed(cas):
        mine = by_refid.get(ca.refid)
        if not mine:
            continue
        shown = ca_name(ca) if ca_scope.covers(readable, ca.id) else f'CA #{ca.id}'
        if not ca_scope.covers(writable, ca.id):
            found.append({'ca_id': ca.id, 'ca_name': shown, 'reason': 'revoke_out_of_scope',
                          'message': REVOKE_OUT_OF_SCOPE, 'names': [], 'count': len(mine)})
            continue
        if not held:
            continue
        policies = []
        for row in mine:
            if within_budget is not None:
                within_budget()
            try:
                policy = approval_gate.revocation_policy_for(row)
            except Exception as e:
                logger.error(f'Revocation policy of certificate {row.id} not evaluated: {e}', exc_info=True)
                raise PolicyEvaluationFailed() from e
            if policy is not None:
                policies.append(policy.name)
        if policies:
            names = sorted(set(policies))
            named = _may_read('read:policies')
            said = 'policy ' + ', '.join(f'"{n}"' for n in names) if named else 'a revocation policy'
            found.append({'ca_id': ca.id, 'ca_name': shown, 'reason': 'approval', 'names': names if named else [],
                          'count': len(policies),
                          'message': f'Revoking {len(policies)} certificate(s) of this CA requires approval per '
                                     f'{said}: request their revocation through the approval workflow, then '
                                     'delete once they are revoked.'})
    return found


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


def kept_revocations(cas) -> int:
    """How many final revocations of unexpired certificates outlive the deletion of ``cas``."""
    from services.crl.kept import to_keep
    return sum(len(to_keep(ca)) for ca in cas)


def preview(root, actor) -> dict:
    """What deleting ``root`` with what it issued would remove, and what refuses it, ``actor``
    weighed against the revocation policies. Reads only."""
    cas = tree_of(root)
    certificates = _count_certificates(cas)
    size = _size_blocker(root, certificates)
    blockers = ([size] if size else []) + tree_blockers(cas)
    try:
        blockers += revocation_blockers(cas, actor)
    except PolicyEvaluationFailed:
        blockers.append({'ca_id': root.id, 'ca_name': ca_name(root), 'reason': 'policy_error',
                         'message': POLICY_FAILED, 'names': [], 'count': 0})
    to_revoke = _cabf_to_revoke(cas)
    return {'id': root.id, 'name': ca_name(root), 'cas': len(cas), 'sub_cas': len(cas) - 1,
            'certificates': certificates, 'cabf_to_revoke': len(to_revoke),
            'kept_revocations': kept_revocations(cas) + len(to_revoke),
            **_enrolments_preview(cas), 'blockers': blockers, 'can_delete': not blockers}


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
FAILED = 'Failed to delete the CA with what it issued: nothing was deleted.'


def _fail_audit(root_id, root_name, username, reason):
    AuditService.log_action(
        action='ca_tree_deleted', resource_type='ca', resource_id=root_id, resource_name=root_name,
        details=f'Failed to delete CA {root_name} with what it issued: {reason}; nothing was deleted',
        success=False, username=username)


def _refusals(root, cas, actor, within_budget=None):
    """The size bound, then the blockers, the revocations' included: TreeRefused (409) when one
    holds the tree, (500) when a revocation policy cannot be evaluated."""
    size = _size_blocker(root, _count_certificates(cas))
    if size:
        raise TreeRefused(409, size['message'], [size])
    blockers = tree_blockers(cas)
    try:
        blockers += revocation_blockers(cas, actor, within_budget)
    except PolicyEvaluationFailed:
        raise TreeRefused(500, POLICY_FAILED) from None
    if blockers:
        raise TreeRefused(409, f'Cannot delete CA {ca_name(root)} with what it issued: '
                               f'{len(blockers)} blocker(s) remain.', blockers)


def _revoke_cabf_first(root, reason, username, actor) -> int:
    """Revoke, each through the normal path (its own commit, audit, webhook, CRL, sessions), the
    valid certificates of the tree's CAs in CA/Browser Forum mode; returns how many. Only once
    nothing refuses the tree, the caller's right to revoke each of them weighed first, and within a
    third of the worker timeout, that weighing included (409 past it: sent again, the request goes
    on with those left). Their pending revocation requests stay open: only a deletion that commits
    closes them; a refused or failed one leaves them pending, and approving one later closes it
    with ``already_revoked``."""
    from services.cert_service import CertificateService
    from worker_timeout import worker_timeout
    cas = tree_of(root)
    to_revoke = _cabf_to_revoke(cas)
    if not to_revoke:
        return 0
    budget_ends = monotonic() + worker_timeout() / 3
    revoked = 0
    refids = _cabf_refids(cas)  # read now: after a rollback the CA objects may be gone

    def within_budget():
        if monotonic() > budget_ends:
            raise TreeRefused(409, 'Revoking the certificates of CAs in CA/Browser Forum mode takes too '
                                   'long: nothing was deleted. Send the request again to go on.', revoked=revoked)
    _refusals(root, cas, actor, within_budget)
    db.session.rollback()  # each revocation commits: nothing of this read is kept
    for cert_id in to_revoke:
        within_budget()
        try:
            # Each one, earlier versions included, is in the list
            CertificateService.revoke_certificate(cert_id, reason=reason, username=username, revoke_related=False,
                                                  revoke_previous=False,
                                                  close_revocation_requests=False)
        except ValueError:
            continue  # revoked or deleted meanwhile
        except Exception as e:
            db.session.rollback()
            # Counted only once revoked for good: a held row is revoked already, and a failure
            # before the commit leaves it held, so it is still one the cascade must revoke
            if db.session.get(Certificate, cert_id) is not None \
                    and not _cabf_rows(None, refids=refids, only_id=cert_id):
                # Failed after its commit (cache, sessions): the revocation stands and counts
                logger.error(f'Certificate {cert_id} revoked before deleting CA {root.id}, then: {e}', exc_info=True)
                revoked += 1
                continue
            logger.error(f'Revoking certificate {cert_id} before deleting CA {root.id} failed: {e}', exc_info=True)
            raise TreeRefused(500, 'The revocation of a certificate failed: nothing was deleted.',
                              revoked=revoked) from None
        revoked += 1
    return revoked


def _with_revoked(refused, revoked):
    """``refused`` saying that the revocations made before it stay."""
    if revoked and not refused.revoked:
        refused.revoked = revoked
    if refused.revoked:
        refused.message = (f'{refused.message} {refused.revoked} certificate(s) of CAs in CA/Browser Forum '
                           'mode were revoked first and stay revoked.')
    return refused


def delete_tree(root_id: int, confirm, username: str, revocation_reason=None, *, actor) -> dict:
    """Delete the CA ``root_id``, its sub-CAs and their certificates, or nothing.

    ``confirm`` is the CA's name as the caller typed it; ``actor`` (the user) is weighed against
    the revocation policies, an administrator excepted (None is held too). The valid certificates of CAs in
    CA/Browser Forum mode are revoked first for ``revocation_reason`` (default
    cessationOfOperation). Raises ``TreeRefused`` (404, 400, 409) before anything is deleted, or
    (500, ``revoked`` set) when a revocation, or the deletion after revocations, failed; any failure
    while staging or committing rolls the deletion back, the revocations stay, and their pending
    revocation requests with them (closed as revoked when approved later).
    """
    from services.ca_service import CAService
    from services.cabf.revocation import SUBSCRIBER_REASONS
    from services.cert_service import CertificateService

    root = db.session.get(CA, root_id)
    if root is None:
        raise TreeRefused(404, 'CA not found')
    root_name = ca_name(root)
    if not isinstance(confirm, str) or confirm.strip() != root_name:
        raise TreeRefused(400, 'Type the name of the CA exactly to confirm the deletion.')
    reason = DEFAULT_REVOCATION_REASON if revocation_reason in (None, '') else revocation_reason
    if reason not in SUBSCRIBER_REASONS:
        raise TreeRefused(400, f'revocation_reason must be one of {", ".join(SUBSCRIBER_REASONS)}.')

    try:
        revoked = _revoke_cabf_first(root, reason, username, actor)
    except TreeRefused as refused:
        db.session.rollback()
        raise _with_revoked(refused, 0)
    if revoked:
        root = db.session.get(CA, root_id)
        if root is None:
            raise _with_revoked(TreeRefused(409, 'A CA of the tree was deleted meanwhile. Try again.'), revoked)

    try:
        cas = _lock_tree(root)
        _refusals(root, cas, actor)
        if _cabf_to_revoke(cas):
            # Issued (or unrevoked) since the revocations: never deleted without revocation
            raise TreeRefused(409, RETRY)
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
    except TreeRefused as refused:
        db.session.rollback()
        raise _with_revoked(refused, revoked)
    except Exception as e:
        from utils.db_transaction import is_deadlock
        if is_deadlock(e):
            # Another writer took the rows in the other order: PostgreSQL aborted this side
            db.session.rollback()
            raise _with_revoked(TreeRefused(409, RETRY), revoked) from None
        db.session.rollback()
        logger.error(f'Deleting CA {root_id} with what it issued failed: {e}', exc_info=True)
        _fail_audit(root_id, root_name, username, 'the database refused the deletion')
        if revoked:
            raise _with_revoked(TreeRefused(500, FAILED), revoked) from None
        raise

    # Committed: the files and the ledger follow, leaves first as they were deleted
    for staged in staged_certs:
        CertificateService.finish_certificate_deletion(staged, username)
    for staged in staged_cas:
        CAService.finish_ca_deletion(staged, username)
    counts = {'cas': len(staged_cas), 'sub_cas': len(staged_cas) - 1,
              'certificates': len(staged_certs),
              'mtls_enrolments': sum(len(staged.enrolments) for staged in staged_cas),
              'revoked': revoked}
    first = (f"; {revoked} certificate(s) revoked first ({reason}), their CA in CA/Browser Forum mode"
             if revoked else '')
    AuditService.log_action(
        action='ca_tree_deleted', resource_type='ca', resource_id=root_id, resource_name=root_name,
        details=(f"Deleted CA {root_name} with what it issued: {counts['sub_cas']} sub-CA(s) and "
                 f"{counts['certificates']} certificate(s){first}"),
        username=username)
    return counts
