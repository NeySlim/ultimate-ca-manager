"""Devices allowed to obtain a certificate by ACME device attestation (draft-ietf-acme-device-attest)."""
import hashlib
import json

from models import db
from utils.datetime_utils import utc_isoformat, utc_now

HOLDER_PREFIX = 'acme-device:'


def _json_list(value):
    try:
        found = json.loads(value or '[]')
    except (TypeError, ValueError):
        return []
    return [v for v in found if isinstance(v, str)] if isinstance(found, list) else []


class AcmeDevice(db.Model):
    """One device of the authorized list: the identity its certificates carry is the entry's."""
    __tablename__ = 'acme_devices'

    id = db.Column(db.Integer, primary_key=True)
    # The serial number or UDID the device attests, compared octet for octet; never changed
    identifier = db.Column(db.String(255), unique=True, nullable=False)
    name = db.Column(db.String(64), nullable=False)  # the CN of its certificates (ub-common-name)
    san_dns = db.Column(db.Text)    # JSON array
    san_email = db.Column(db.Text)  # JSON array
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now)
    last_issued_at = db.Column(db.DateTime)
    created_by = db.Column(db.String(255))

    @staticmethod
    def holder_of(identifier: str) -> str:
        """``certificates.subject_holder`` of a device: the device, not the ACME account of the day.
        A digest: the serial number stays out of the certificate rows (draft §7)."""
        return HOLDER_PREFIX + hashlib.sha256(identifier.encode('utf-8')).hexdigest()

    @property
    def subject_holder(self) -> str:
        return self.holder_of(self.identifier)

    @property
    def dns_names(self) -> list:
        return _json_list(self.san_dns)

    @property
    def emails(self) -> list:
        return _json_list(self.san_email)

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'identifier': self.identifier,
            'name': self.name,
            'san_dns': self.dns_names,
            'san_email': self.emails,
            'enabled': bool(self.enabled),
            'created_at': utc_isoformat(self.created_at),
            'updated_at': utc_isoformat(self.updated_at),
            'last_issued_at': utc_isoformat(self.last_issued_at),
            'created_by': self.created_by,
        }

    def __repr__(self):
        return f'<AcmeDevice {self.id}>'
