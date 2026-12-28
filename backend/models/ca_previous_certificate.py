"""A certificate a CA carried before another one replaced it (services/ca/previous_certs.py).

It stays valid for the relying parties that hold it until its own end or its revocation: its
issuer answers for it until then (RFC 5280 §4.1.2.5). Exported, never served in place of ``CA.crt``.
"""
from models import db
from utils.datetime_utils import utc_now, utc_isoformat


class CAPreviousCertificate(db.Model):
    __tablename__ = 'ca_previous_certificates'

    id = db.Column(db.Integer, primary_key=True)
    ca_id = db.Column(db.Integer, db.ForeignKey('certificate_authorities.id', ondelete='CASCADE'),
                      nullable=False, index=True)
    # Base64 of the PEM, as CA.crt
    crt = db.Column(db.Text, nullable=False)
    fingerprint_sha256 = db.Column(db.String(64), nullable=False, unique=True)
    serial_number = db.Column(db.String(100))
    valid_from = db.Column(db.DateTime)
    valid_to = db.Column(db.DateTime)
    # Upgrade step 215: who signed it (as ca_cross_certificates) and its own revocation
    issuer = db.Column(db.Text)
    issuer_caref = db.Column(db.String(36), index=True)
    revoked = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    revoked_at = db.Column(db.DateTime)
    revoke_reason = db.Column(db.String(100))
    # Why it was replaced: 'serial_reissue' (a serial that was not positive), 'csr_renewal',
    # 'reinstalled', 'imported' or 'restored'
    reason = db.Column(db.String(32), nullable=False, default='serial_reissue', server_default='serial_reissue')
    replaced_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    replaced_by = db.Column(db.String(80))

    ca = db.relationship('CA', backref=db.backref('previous_certificates', cascade='all, delete-orphan',
                                                  order_by='CAPreviousCertificate.id'))

    @property
    def expired(self):
        return bool(self.valid_to and self.valid_to <= utc_now())

    def to_dict(self):
        return {
            'id': self.id,
            'ca_id': self.ca_id,
            'fingerprint_sha256': self.fingerprint_sha256,
            'serial_number': self.serial_number,
            'valid_from': utc_isoformat(self.valid_from),
            'valid_to': utc_isoformat(self.valid_to),
            'issuer': self.issuer,
            'expired': self.expired,
            'revoked': bool(self.revoked),
            'revoked_at': utc_isoformat(self.revoked_at),
            'revoke_reason': self.revoke_reason,
            'reason': self.reason,
            'replaced_at': utc_isoformat(self.replaced_at),
            'replaced_by': self.replaced_by,
        }
