"""When a protocol last served a client and last refused one, for the state line of its page.

Only what a client asked counts: a change of settings by an administrator is not an operation."""
from sqlalchemy import func, select

from models import Certificate, db
from models.audit_log import AuditLog
from models.scep import SCEPRequest
from utils.cert_status import holds_certificate
from utils.datetime_utils import utc_isoformat


# The refusals EST records: a server key generation, then what a client certificate may not obtain
EST_REFUSALS = ('est_serverkeygen_denied', 'est_enroll_denied')


def _last(column, *where):
    return db.session.execute(select(func.max(column)).where(*where)).scalar()


def _audited(*where):
    """The last of these audit entries, and the last that failed."""
    return (_last(AuditLog.timestamp, *where),
            _last(AuditLog.timestamp, *where, AuditLog.success.is_(False)))


def _acme():
    # The server's own routes write as `acme`; the console writes under the account that acted
    return _audited(AuditLog.username == 'acme', AuditLog.action.startswith('acme.', autoescape=True))


def _scep():
    decided = func.coalesce(SCEPRequest.approved_at, SCEPRequest.created_at)
    return _last(SCEPRequest.created_at), _last(decided, SCEPRequest.status == 'rejected')


def _est():
    issued = _last(Certificate.created_at, Certificate.source == 'est', holds_certificate())
    _, refused = _audited(AuditLog.action.in_(EST_REFUSALS))
    return max((at for at in (issued, refused) if at), default=None), refused


def _tsa():
    return _audited(AuditLog.action.in_(('tsa.timestamp_issued', 'tsa.timestamp_rejected')))


_READERS = {'acme': _acme, 'scep': _scep, 'est': _est, 'tsa': _tsa}


def protocol_activity(protocol):
    """``last_operation_at`` and ``last_failure_at`` of a protocol, None where there is none."""
    operation, failure = _READERS[protocol]()
    return {'last_operation_at': utc_isoformat(operation), 'last_failure_at': utc_isoformat(failure)}
