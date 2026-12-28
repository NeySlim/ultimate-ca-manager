"""The certificates scheduled auto-renewal could not renew, one row each, kept by the pass itself."""
from models import db
from utils.datetime_utils import utc_now


class AutoRenewalFailure(db.Model):
    """Holds for the certificate the row carries under ``serial_number`` only: any renewal, whoever
    makes it, ends the failure without a write here (services/auto_renewal_failures.py)."""
    __tablename__ = 'auto_renewal_failures'

    id = db.Column(db.Integer, primary_key=True)
    # No foreign key: ids are never reused, and deleting a certificate must not wait for this row
    certificate_id = db.Column(db.Integer, nullable=False, unique=True, index=True)
    serial_number = db.Column(db.String(100))
    error = db.Column(db.Text)
    first_failed_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    last_failed_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    # When its e-mail reached someone; NULL while it is still to be sent
    emailed_at = db.Column(db.DateTime)
