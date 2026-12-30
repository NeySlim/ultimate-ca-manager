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
    """*values*: one row or a list. A key recorded meanwhile by another worker is left as it is."""
    if connection.dialect.name == 'postgresql':
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    connection.execute(insert(CompromisedKeyRecord.__table__)
                       .on_conflict_do_nothing(index_elements=['public_key_sha256']), values)


def exposed(row) -> bool:
    """Whether the revocation reason of a stored row says its own key is out (RFC 5280 §5.3.1): keyCompromise,
    or cACompromise of a certificate of a CA. On an end certificate the latter speaks of its issuer."""
    from utils.revocation_reasons import normalize_revocation_reason
    reason, table = normalize_revocation_reason(row.revoke_reason), row.__tablename__
    return reason == 'keyCompromise' or (reason == 'cACompromise' and (
        table in _OF_A_CA or (table == 'certificates' and _certifies_a_ca(row.crt))))


_OF_A_CA = ('certificate_authorities', 'ca_cross_certificates')


def _certifies_a_ca(crt) -> bool:
    """Whether a stored certificate (base64 PEM or DER) is one of a CA; False when it does not read."""
    import base64
    from cryptography import x509
    try:
        raw = base64.b64decode(crt or '')
        certificate = (x509.load_pem_x509_certificate if raw.lstrip().startswith(b'-----BEGIN')
                       else x509.load_der_x509_certificate)(raw)
        return certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    except Exception:  # noqa: BLE001 - whatever it holds, its revocation goes through
        return False


def key_source(certificate) -> str:
    if certificate.caref:
        return 'local'
    return certificate.source if certificate.source in ('acme_client', 'msca') else 'external'


def _source(row) -> str:
    if row.__tablename__ == 'certificates':
        return key_source(row)
    if row.__tablename__ == 'ca_cross_certificates':
        return 'local' if row.issuer_caref else 'external'
    return 'local'


def _key_digest(row):
    from utils.spki_digest import certificate_key_sha256
    return row.public_key_sha256 if row.__tablename__ == 'revoked_serials' else certificate_key_sha256(row.crt)


def remember_if_compromised(row, digest=None, session=None) -> bool:
    """Keep the key of a row revoked as compromised (one of ``_HOLDERS``); True once recorded, never raises."""
    if not getattr(row, 'revoked', True) or not exposed(row):
        return False
    return remember_compromised_key(digest or _key_digest(row), _source(row), revoked_at=row.revoked_at,
                                    cert_refid=getattr(row, 'refid', None), subject=getattr(row, 'subject', None),
                                    session=session)


# The rows naming the certificate first: a revocation record only knows the digest
_HOLDERS = ('certificates', 'certificate_authorities', 'ca_cross_certificates', 'revoked_serials')


def _newly_compromised(session):
    for row in (*session.new, *session.dirty):
        if getattr(row, '__tablename__', None) not in _HOLDERS or not exposed(row):
            continue
        state = inspect(row).attrs
        if any(name in state and state[name].history.has_changes()
               for name in ('revoke_reason', 'revoked', 'public_key_sha256')):
            yield row


_LEFT_TO_CALLER = contextvars.ContextVar('compromised_keys_left_to_caller', default=False)


@contextmanager
def kept_by_the_caller():
    """Inside the block a flushed revocation leaves no key: a restore writes the archive's register, then
    adds what it lacks (``remember_revoked_keys``)."""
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
    kept = {}
    for row in sorted(_newly_compromised(session), key=lambda row: _HOLDERS.index(row.__tablename__)):
        digest = _key_digest(row)
        if digest:
            kept.setdefault(digest, row)
    for digest in sorted(kept):
        remember_if_compromised(kept[digest], digest, session)


def _unrecorded():
    """(digest, values) of each row revoked as compromised, the certificates an earlier pass read aside: read
    in pages, without the columns no one needs."""
    from sqlalchemy import func
    from sqlalchemy.orm import load_only
    from models import CA, CACrossCertificate, Certificate
    for model in (Certificate, CA, CACrossCertificate):
        needed = [getattr(model, name) for name in (
            'crt', 'revoked', 'revoke_reason', 'revoked_at', 'subject', 'refid', 'caref', 'source', 'issuer_caref')
            if name in inspect(model).column_attrs]
        rows = model.query.options(load_only(*needed)).filter(
            model.revoked.is_(True), func.lower(model.revoke_reason).like('%compromise%'))
        if hasattr(model, 'refid'):
            # Joined, not NOT EXISTS: cert_refid has no index, SQLite then scans the register for each row
            rows = rows.outerjoin(CompromisedKeyRecord, CompromisedKeyRecord.cert_refid == model.refid).filter(
                CompromisedKeyRecord.id.is_(None))
        for row in rows.order_by(model.id).yield_per(500):
            digest = _key_digest(row) if exposed(row) else None
            if digest:
                yield digest, {
                    'public_key_sha256': digest, 'source': _source(row), 'revoked_at': row.revoked_at or utc_now(),
                    'cert_refid': getattr(row, 'refid', None), 'subject': row.subject, 'created_at': utc_now()}


def remember_revoked_keys() -> int:
    """Add the keys of the rows revoked as compromised that the register lacks: written before it followed
    every path. How many keys were read; never raises. No commit."""
    try:
        found = {}
        for digest, values in _unrecorded():
            found.setdefault(digest, values)
        if found:
            connection = db.session.connection()
            with connection.begin_nested():
                _insert_absent(connection, [found[digest] for digest in sorted(found)])
        return len(found)
    except Exception as exc:
        logger.error("Compromised keys of revoked rows not recorded: %s", exc)
        return 0


def commit_revoked_keys() -> None:
    """``remember_revoked_keys`` on its own: at each start before a request is served, then every hour."""
    try:
        remember_revoked_keys()
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        logger.error("Compromised keys of revoked rows not recorded: %s", exc)
