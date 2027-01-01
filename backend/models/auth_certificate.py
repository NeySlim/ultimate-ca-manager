"""
Authentication Certificate Model
Store client certificates for mTLS authentication
"""
from datetime import datetime
from sqlalchemy.orm import validates

from models import db
from utils.datetime_utils import utc_now, utc_isoformat


_NOT_READ = object()


class AuthCertificate(db.Model):
    """Client certificate for mTLS authentication"""
    __tablename__ = 'auth_certificates'
    # X.509 makes a serial unique per issuer only (RFC 5280 §4.1.2.2)
    __table_args__ = (
        db.Index('uq_auth_certificates_issuer_serial', 'cert_issuer', 'cert_serial', unique=True),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    
    # Certificate data
    cert_pem = db.Column(db.LargeBinary)  # Store certificate PEM for re-download
    
    # Certificate identification
    cert_serial = db.Column(db.String(128), nullable=False, index=True)
    cert_subject = db.Column(db.Text, nullable=False)  # Full DN
    # '' rather than NULL when unknown, so the unique index still holds such rows
    cert_issuer = db.Column(db.Text, default='')
    cert_fingerprint = db.Column(db.String(128), index=True)  # SHA256
    
    # Certificate metadata
    name = db.Column(db.String(128))  # User-friendly name
    enabled = db.Column(db.Boolean, default=True, nullable=False)
    
    # Validity dates
    valid_from = db.Column(db.DateTime)
    valid_until = db.Column(db.DateTime)
    
    # Usage tracking
    created_at = db.Column(db.DateTime, default=utc_now)
    last_used_at = db.Column(db.DateTime)
    
    # Relationship
    user = db.relationship('User', backref=db.backref('auth_certificates', lazy='dynamic'))
    
    @validates('cert_issuer')
    def _issuer_never_null(self, _key, value):
        return value or ''

    @property
    def key_facts(self) -> dict:
        return self._key_facts()

    def _key_facts(self, row=_NOT_READ) -> dict:
        """Key facts of the enrolled certificate, from its stored PEM, else from its certificate row
        (``row``, looked up when the caller does not give it)."""
        from cryptography import x509
        from utils.key_facts import UNREADABLE, key_facts
        try:
            if self.cert_pem:
                return key_facts(x509.load_pem_x509_certificate(bytes(self.cert_pem)))
            from services.mtls_enrollment import certificate_row_for
            if row is _NOT_READ:
                row = certificate_row_for(self)
            return row.key_facts if row is not None else dict(UNREADABLE)
        except Exception:
            return dict(UNREADABLE)

    def to_dict(self, row=_NOT_READ):
        """Convert to dictionary; ``row``: its certificate row, when already read."""
        facts = self._key_facts(row)
        return {
            'id': self.id,
            'user_id': self.user_id,
            'cert_serial': self.cert_serial,
            'cert_subject': self.cert_subject,
            'cert_issuer': self.cert_issuer,
            'cert_fingerprint': self.cert_fingerprint,
            'name': self.name,
            'enabled': self.enabled,
            'valid_from': utc_isoformat(self.valid_from),
            'valid_until': utc_isoformat(self.valid_until),
            'created_at': utc_isoformat(self.created_at),
            'last_used_at': utc_isoformat(self.last_used_at),
            'key_type': facts['key_type'],
            'key_algorithm': facts['key_algorithm'],
            'key_size': facts['key_size'],
            'security_level': facts['security_level'],
            'post_quantum': facts['post_quantum'],
        }
