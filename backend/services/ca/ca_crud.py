"""
CA CRUD operations
"""
import logging
from types import SimpleNamespace
from typing import List, Optional

from models import CA, Certificate, db
from services.audit_service import AuditService
from services.deletion_blockers import ca_deletion_blockers, first_blocker, purge_ca_dependents
from .helpers import delete_ca_files

logger = logging.getLogger(__name__)


class CAcrudMixin:
    """CA Create, Read, Update, Delete operations"""

    @staticmethod
    def get_ca(ca_id: int) -> Optional[CA]:
        """Get CA by ID"""
        return db.session.get(CA, ca_id)

    @staticmethod
    def get_ca_by_refid(refid: str) -> Optional[CA]:
        """Get CA by refid"""
        return CA.query.filter_by(refid=refid).first()

    @staticmethod
    def list_cas() -> List[CA]:
        """List all CAs, ordered by creation date descending"""
        return CA.query.order_by(CA.created_at.desc()).all()

    @staticmethod
    def delete_ca(ca_id: int, username: str = 'system') -> bool:
        """
        Delete a CA and its associated files.

        Args:
            ca_id: CA ID
            username: User deleting

        Returns:
            True if deleted, False if not found

        Raises:
            ValueError: If CA is used by certificates or is parent of other CAs
        """
        ca = db.session.get(CA, ca_id)
        if not ca:
            return False

        # The same refusals as the routes, for any caller that skipped them
        blocker = first_blocker(ca_deletion_blockers(ca))
        if blocker:
            raise ValueError(blocker.message)

        staged = CAcrudMixin.stage_ca_deletion(ca, username)

        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed deleting CA {staged.id}: {_commit_err}", exc_info=True)
            # Recording the failure is safe here because the rollback has
            # emptied the session, so this commit carries nothing but the entry.
            AuditService.log_action(
                action='ca_deleted',
                resource_type='ca',
                resource_id=staged.id,
                resource_name=staged.name,
                details='Failed to delete CA; nothing on disk was touched',
                success=False,
            )
            raise

        CAcrudMixin.finish_ca_deletion(staged, username)
        return True

    @staticmethod
    def stage_ca_deletion(ca: CA, username: str, enrolments=None) -> SimpleNamespace:
        """Stage in the session everything deleting ``ca`` writes, without committing; returns
        what ``finish_ca_deletion`` needs once the caller's commit went through. ``enrolments``:
        the mTLS enrolments ``ca`` signed when the caller already looked them up, else looked up."""
        # Snapshot for the webhook payload before the row is gone
        _ca_snapshot = ca.to_dict()
        # And for the audit entry, which is written once the row actually is
        # gone. The instance is only detached by then, so attributes already
        # loaded still read back, but nothing guarantees that: a lazy column
        # or a session configured to expire on commit would raise, and the
        # entry would be lost on a deletion that succeeded. The fallback
        # chain is the one `log_ca` applied, kept here because a record whose
        # name is empty otherwise reaches the ledger with no name at all.
        _ca_id = ca.id
        _ca_descr = ca.descr
        _ca_name = _ca_descr or getattr(ca, 'subject', None) or f'CA #{_ca_id}'

        # A record that signs for its key may have published any revocation of that key (#450)
        from services.cert.local_revocation import publish_before_deletion
        publish_before_deletion(ca)

        # Its final revocations stay in force until each certificate expires (RFC 5280 §3.3)
        from services.crl.kept import keep_revocations
        kept_revocations = keep_revocations(ca)

        # Rows that must not outlive the authority. This used to sit in the
        # unit route, which is why the bulk route -- the other caller of this
        # service -- orphaned every one of them.
        purged = purge_ca_dependents(ca)
        if purged:
            logger.info(f"{purged} for CA {_ca_name}")
        # Its scope rows go too: a limited permission covers the CAs left, never every CA
        from services import rbac_scope
        scope_holders = rbac_scope.drop_ca(ca.id)
        # Its pending requests could only be issued by a CA given its number or reference later
        from services.approval_gate import close_requests_of_deleted_ca, request_snapshots
        from services.cert.mixins.lifecycle import _request_user_id
        closed = close_requests_of_deleted_ca(ca, username, _request_user_id(username))
        closed_snapshots = request_snapshots(closed)

        # The mTLS enrolments of what it signed: their status could no longer be read (#490)
        from services import mtls_enrollment
        if enrolments is None:
            enrolments = mtls_enrollment.enrolments_issued_by([ca])
        enrolments = [SimpleNamespace(id=e.id, user_id=e.user_id, name=e.name, cert_serial=e.cert_serial,
                                      cert_subject=e.cert_subject)
                      for e in enrolments]
        if enrolments:
            from models.auth_certificate import AuthCertificate
            AuthCertificate.query.filter(AuthCertificate.id.in_([e.id for e in enrolments])).delete(
                synchronize_session='fetch')

        # The files go after the commit: a refused delete (a foreign key the
        # blockers did not know) must leave the authority whole. The row is
        # expired by then, so the file helpers read a detached copy.
        _ca_files = SimpleNamespace(
            **{column.key: getattr(ca, column.key) for column in CA.__table__.columns}
        )

        db.session.delete(ca)
        return SimpleNamespace(id=_ca_id, descr=_ca_descr, name=_ca_name, snapshot=_ca_snapshot,
                               files=_ca_files, scope_holders=scope_holders, closed=closed,
                               closed_snapshots=closed_snapshots, enrolments=enrolments,
                               kept_revocations=kept_revocations)

    @staticmethod
    def finish_ca_deletion(staged: SimpleNamespace, username: str) -> None:
        """After the commit of ``stage_ca_deletion``: files, audit, webhook and notices."""
        _ca_id, _ca_name = staged.id, staged.name
        # Nothing after the commit may contradict it: a file that will not go
        # is logged, not reported as a failed deletion
        try:
            delete_ca_files(staged.files)
        except Exception as e:
            logger.warning(f"CA {_ca_name} deleted, its files could not be removed: {e}")

        # Audit after the delete has committed, not before it. `log_action`
        # commits the session it is given, so an entry written first said the
        # authority had been deleted and was durable while the deletion still
        # was not. Anything failing after it -- and the files on disk are
        # already unlinked by then -- left the trail asserting a deletion the
        # database contradicts, in the one place left that could say what
        # happened. Same fields `log_ca` would have built, read from the
        # object while it still answered.
        AuditService.log_action(
            action='ca_deleted',
            resource_type='ca',
            resource_id=_ca_id,
            resource_name=_ca_name,
            details=f'Deleted CA: {staged.descr}' + (
                f'; {staged.kept_revocations} final revocation(s) kept for a CA of its name and key'
                if staged.kept_revocations else ''),
        )

        for enrolment in staged.enrolments:
            AuditService.log_action(
                action='mtls_cert_delete', resource_type='certificate', resource_id=str(enrolment.id),
                resource_name=enrolment.name or enrolment.cert_subject,
                details=f'mTLS enrolment {enrolment.name or enrolment.cert_subject} (serial '
                        f'{enrolment.cert_serial}) of user #{enrolment.user_id} removed: its CA '
                        f'{_ca_name} was deleted')
        if staged.enrolments:
            from auth.certificate_sessions import close_certificate_sessions
            close_certificate_sessions(staged.enrolments, f'the CA {_ca_name} was deleted', username=username)

        for resource_type, holder_id, holder_name in staged.scope_holders:
            AuditService.log_action(
                action='update', resource_type=resource_type, resource_id=holder_id,
                resource_name=holder_name,
                details=f'CA {_ca_name} (#{_ca_id}) removed from the CA scope: the CA was deleted')

        from services.webhook_service import emit_ca_deleted
        from services.approval_gate import notify_rejected
        emit_ca_deleted(staged.snapshot, actor=username)
        notify_rejected(staged.closed_snapshots, reason='CA deleted', actor=username)
        from services import protocol_approval
        protocol_approval.propagate_closed(
            [a for a in staged.closed if protocol_approval.is_protocol_request(a)])
