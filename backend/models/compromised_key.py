"""Keys revoked as compromised, whatever CA issued their certificate.

Independent of certificates and CAs (no foreign key): deleting either never forgets a key. Every row
flushed as revoked for a compromise leaves its key here (``_remember_flushed``); a revocation written
by a bulk UPDATE calls ``remember_if_compromised`` itself.
"""
import contextvars
import logging
from contextlib import contextmanager

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from models import db
from utils.datetime_utils import utc_now, utc_isoformat

logger = logging.getLogger(__name__)


class CompromisedKeyRecord(db.Model):
    __tablename__ = 'compromised_keys'

    id = db.Column(db.Integer, primary_key=True)
    # SHA-256 of the SubjectPublicKeyInfo (utils/spki_digest.py)
    public_key_sha256 = db.Column(db.String(64), nullable=False, unique=True, index=True)
    revoked_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    # Issuer of the certificate: local (a CA held here), acme_client, msca or external
    source = db.Column(db.String(20), nullable=False)
    cert_refid = db.Column(db.String(36))
    subject = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=utc_now)

    def to_dict(self):
        return {
            'id': self.id,
            'public_key_sha256': self.public_key_sha256,
            'revoked_at': utc_isoformat(self.revoked_at),
            'source': self.source,
            'cert_refid': self.cert_refid,
            'subject': self.subject,
            'created_at': utc_isoformat(self.created_at),
        }


def remember_compromised_key(digest, source, *, revoked_at=None, cert_refid=None, subject=None,
                             session=None) -> bool:
    """Record ``digest`` once, in a savepoint of the caller's transaction; never raises: a revocation
    goes through even when its key cannot be kept."""
    if not digest:
        return False
    try:
        connection = (session or db.session).connection()
        with connection.begin_nested():
            _insert_absent(connection, {
                'public_key_sha256': digest, 'source': source, 'revoked_at': revoked_at or utc_now(),
                'cert_refid': cert_refid, 'subject': subject, 'created_at': utc_now()})
        return True
    except Exception as exc:
        logger.error("Compromised key %s not recorded: %s", digest, exc)
        return False


def _insert_absent(connection, values) -> None:
    """One statement: a key recorded meanwhile by another worker is left as it is."""
    if connection.dialect.name == 'postgresql':
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    connection.execute(insert(CompromisedKeyRecord.__table__).values(values)
                       .on_conflict_do_nothing(index_elements=['public_key_sha256']))


def is_compromise(reason) -> bool:
    """Whether a stored revocation reason says the key is compromised (RFC 5280 §5.3.1)."""
    from utils.compromised_backfill import COMPROMISES
    from utils.revocation_reasons import normalize_revocation_reason
    return normalize_revocation_reason(reason) in COMPROMISES


def key_source(certificate) -> str:
    if certificate.caref:
        return 'local'
    return certificate.source if certificate.source in ('acme_client', 'msca') else 'external'


# The other certificates of a CA's key, revoked at the issuer of each
_OF_A_CA = ('ca_cross_certificates', 'ca_previous_certificates')


def _source(row) -> str:
    table = row.__tablename__
    if table == 'certificates':
        return key_source(row)
    if table in _OF_A_CA:
        return 'local' if row.issuer_caref else 'external'
    return 'local'


def _key_digest(row):
    from utils.spki_digest import certificate_key_sha256, ssh_key_sha256
    if row.__tablename__ == 'revoked_serials':
        return row.public_key_sha256
    if row.__tablename__ == 'ssh_certificates':
        return ssh_key_sha256(row.public_key)
    return certificate_key_sha256(row.crt)


def _refid(row):
    """The refid of the certificate or CA the key was revoked with."""
    if row.__tablename__ in _OF_A_CA:
        return row.ca.refid if row.ca is not None else None
    return getattr(row, 'refid', None)


def remember_if_compromised(row, digest=None, session=None) -> bool:
    """Keep the key of a row revoked as compromised (a certificate, a CA, a cross-certificate, an SSH
    certificate, a revocation record); True once recorded, never raises."""
    if not getattr(row, 'revoked', True) or not is_compromise(row.revoke_reason):
        return False
    return remember_compromised_key(digest or _key_digest(row), _source(row), revoked_at=row.revoked_at,
                                    cert_refid=_refid(row), subject=getattr(row, 'subject', None),
                                    session=session)


# The rows naming the certificate first: a revocation record only knows the digest
_HOLDERS = ('certificates', 'certificate_authorities', 'ca_cross_certificates', 'ca_previous_certificates',
            'ssh_certificates', 'revoked_serials')


def _newly_compromised(session):
    for row in (*session.new, *session.dirty):
        if getattr(row, '__tablename__', None) not in _HOLDERS or not is_compromise(row.revoke_reason):
            continue
        state = inspect(row).attrs
        if any(name in state and state[name].history.has_changes()
               for name in ('revoke_reason', 'revoked', 'public_key_sha256')):
            yield row


_LEFT_TO_CALLER = contextvars.ContextVar('compromised_keys_left_to_caller', default=False)


@contextmanager
def kept_by_the_caller():
    """Inside the block a flushed revocation leaves no key: a restore writes the archive's register, then
    adds what it lacks (utils/compromised_backfill.py)."""
    token = _LEFT_TO_CALLER.set(True)
    try:
        yield
    finally:
        _LEFT_TO_CALLER.reset(token)


@event.listens_for(Session, 'after_flush')
def _remember_flushed(session, _context):
    """In the transaction of the revocation, whatever path wrote it. One order for every transaction:
    two revoking the same keys never wait for each other crosswise."""
    if _LEFT_TO_CALLER.get():
        return
    rows = sorted(_newly_compromised(session), key=lambda row: _HOLDERS.index(row.__tablename__))
    kept = {}
    for row in rows:
        digest = _key_digest(row)
        if digest:
            kept.setdefault(digest, row)
    for digest in sorted(kept):
        remember_if_compromised(kept[digest], digest, session)
