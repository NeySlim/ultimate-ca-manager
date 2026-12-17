"""A change made inside a caller's transaction, and what it leaves for that caller (#504)."""
import logging

logger = logging.getLogger(__name__)


class Deferred:
    """Audit entries the caller stages before its own commit, and the work
    (files, events, sessions) that may only run once that commit holds."""

    def __init__(self):
        self.audits = []
        self._after = []
        # Whether the CA was pending as read under its row lock, set by complete_external_ca
        self.was_pending = None

    def note_audit(self, action, resource_type, resource_id, resource_name, details):
        self.audits.append(dict(action=action, resource_type=resource_type, resource_id=str(resource_id),
                                resource_name=resource_name, details=details))

    def after_commit(self, fn, *args, **kwargs):
        self._after.append((fn, args, kwargs))

    def run_after_commit(self):
        """Run once the caller committed; the change stands whatever one of them raises."""
        after, self._after = self._after, []
        for fn, args, kwargs in after:
            try:
                fn(*args, **kwargs)
            except Exception as e:  # noqa: BLE001 - the change is committed, the rest is best effort
                logger.error(f"Work after the commit failed ({getattr(fn, '__name__', fn)}): {e}", exc_info=True)
                # A database error leaves the transaction aborted (PostgreSQL): the next step starts clean
                from models import db
                db.session.rollback()
