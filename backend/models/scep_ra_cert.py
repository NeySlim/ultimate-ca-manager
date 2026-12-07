"""Which certificates are the registration authority (RA) of a SCEP profile (#481): the
current one, served by GetCACert, and the one it replaced, still accepted for decryption
until it expires. Each is an ordinary Certificate row (source 'scep_ra'), listed and
revocable; the pointer is archived with its profile so a restore keeps the same RA."""
from models import db
from utils.datetime_utils import utc_now

CURRENT = 'current'
PREVIOUS = 'previous'


class ScepRaCert(db.Model):
    __tablename__ = 'scep_ra_certs'
    # One row per role: two nodes rotating at once insert one current, the loser reads it
    __table_args__ = (db.UniqueConstraint('profile_id', 'role', name='uq_scep_ra_certs_profile_role'),)

    id = db.Column(db.Integer, primary_key=True)
    profile_id = db.Column(db.Integer, db.ForeignKey('scep_profiles.id', ondelete='CASCADE'),
                           nullable=False)
    certificate_id = db.Column(db.Integer, db.ForeignKey('certificates.id', ondelete='CASCADE'),
                               nullable=False, index=True)
    # Serial of that certificate: SQLite hands a deleted row's id to the next certificate
    serial_number = db.Column(db.String(100), nullable=False)
    # SHA-256 of the CA certificate that issued it: a re-issued CA certificate gets a new RA
    issuer_fingerprint = db.Column(db.String(64), nullable=False)
    role = db.Column(db.String(16), nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now)
