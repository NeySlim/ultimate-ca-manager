"""Persistent revocation records.

One row per serial a CA has revoked. It outlives the certificate row, so the
CRL and the OCSP responder keep answering "revoked" once the certificate is
deleted. Deleting the CA purges its rows (services/deletion_blockers.py), the final ones kept for its
name and key (services/crl/kept.py).
"""
from datetime import datetime

from sqlalchemy.orm import validates

from models import db
from utils.datetime_utils import utc_now, utc_isoformat


# ``valid_to`` of a revocation read from a CRL whose certificate UCM does not hold: unknown expiry is
# not expiry. The value RFC 5280 §4.1.2.5 gives a certificate with no well-defined expiration date
NO_KNOWN_EXPIRY = datetime(9999, 12, 31, 23, 59, 59)


class RevokedSerial(db.Model):
    __tablename__ = 'revoked_serials'
    # Same keyword as migration 078: a row id is never reused
    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    caref = db.Column(db.String(36), db.ForeignKey('certificate_authorities.refid'),
                      nullable=False, index=True)
    serial_number = db.Column(db.String(100), nullable=False, index=True)
    revoked_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    revoke_reason = db.Column(db.String(100))
    invalidity_at = db.Column(db.DateTime)
    # The CRL keeps the entry until one issued after this date (NO_KNOWN_EXPIRY: not known)
    valid_to = db.Column(db.DateTime, nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now,
                           server_default=db.text('CURRENT_TIMESTAMP'))
    # Application link only: no FK, the row must survive the certificate
    certificate_id = db.Column(db.Integer, index=True)
    # SHA-256 of the revoked key's SubjectPublicKeyInfo: a compromise outlives the certificate row
    public_key_sha256 = db.Column(db.String(64), index=True)
    # True: UCM signed for the CA at a write (CRL or OCSP may carry it); False: nothing published
    # it, it may be lifted; NULL: written before upgrade step 176, unknown (issue #450)
    published = db.Column(db.Boolean, nullable=True)

    @validates('serial_number')
    def _canonical_serial_number(self, key, value):
        # Same spelling as certificates.serial_number, which revocations are matched against
        from utils.serial_format import canonical_serial
        return canonical_serial(value)

    @property
    def expiry_known(self) -> bool:
        return self.valid_to is not None and self.valid_to < NO_KNOWN_EXPIRY

    def to_dict(self):
        return {
            'id': self.id,
            'caref': self.caref,
            'serial_number': self.serial_number,
            'revoked_at': utc_isoformat(self.revoked_at),
            'revoke_reason': self.revoke_reason,
            'invalidity_at': utc_isoformat(self.invalidity_at),
            'valid_to': utc_isoformat(self.valid_to) if self.expiry_known else None,
            'certificate_id': self.certificate_id,
            'public_key_sha256': self.public_key_sha256,
            'published': self.published,
            'created_at': utc_isoformat(self.created_at),
        }

    def __repr__(self):
        return f'<RevokedSerial {self.caref}:{self.serial_number}>'


def _published_on_flush(session, flush_context):
    # A CA that comes back takes the revocations kept since its deletion, then one that comes to sign
    # for its key publishes every record of that key (issue #450)
    from services.cert.local_revocation import publish_on_flush
    from services.crl.kept import on_flush
    on_flush(session)
    publish_on_flush(session)


def _listen():
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    if not event.contains(Session, 'after_flush', _published_on_flush):
        event.listen(Session, 'after_flush', _published_on_flush)


_listen()
