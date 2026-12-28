"""The final revocations of a deleted CA, kept for its issuer: a CA name and its key.

No foreign key, as ``crl_number_counters``: a CA deleted then imported again takes its entries back
(``services/crl/kept.py``) and its next CRL lists them (RFC 5280 §3.3).
"""
from models import db
from utils.datetime_utils import utc_now


class KeptRevocation(db.Model):
    __tablename__ = 'kept_revocations'
    __table_args__ = (db.UniqueConstraint('issuer_key', 'serial_number', name='uq_kept_revocations_issuer_serial'),)

    id = db.Column(db.Integer, primary_key=True)
    # utils/crl_issuer.py: SHA-256 of the subject DER and the SPKI DER
    issuer_key = db.Column(db.String(64), nullable=False)
    # The columns of revoked_serials
    serial_number = db.Column(db.String(100), nullable=False)
    revoked_at = db.Column(db.DateTime, nullable=False)
    revoke_reason = db.Column(db.String(100))
    invalidity_at = db.Column(db.DateTime)
    valid_to = db.Column(db.DateTime, nullable=False)
    public_key_sha256 = db.Column(db.String(64))
    published = db.Column(db.Boolean)
    created_at = db.Column(db.DateTime, default=utc_now)
