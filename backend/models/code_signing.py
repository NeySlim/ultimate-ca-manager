"""Remote code signing (#537): who may sign with which certificate, and what was signed."""
import json
import uuid

from models import db
from utils.datetime_utils import utc_isoformat, utc_now

PENDING, SIGNED = 'pending', 'signed'


class CodeSigningProfile(db.Model):
    """One certificate and what may be signed with it. Its key leaves UCM by no route (utils/kept_keys.py)."""
    __tablename__ = 'code_signing_profiles'
    # A deleted profile's id is never handed out again: the audit names it
    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True)
    # What the profile is, whatever its name: a restore finds it by this
    refid = db.Column(db.String(36), unique=True, nullable=False, default=lambda: str(uuid.uuid4()))
    name = db.Column(db.String(100), unique=True, nullable=False)
    # By refid: a certificate renewed in place is followed
    certificate_refid = db.Column(db.String(36), nullable=False, index=True)
    digest_algorithms = db.Column(db.Text, nullable=False)  # JSON list
    file_types = db.Column(db.Text, nullable=False)         # JSON list
    program_name = db.Column(db.Text, nullable=True)
    program_url = db.Column(db.Text, nullable=True)
    # True: every signature is timestamped or refused. False: none is
    timestamp = db.Column(db.Boolean, nullable=False, default=True)
    hourly_quota = db.Column(db.Integer, nullable=False, default=60)
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=utc_now)
    created_by = db.Column(db.String(80), nullable=True)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now)
    updated_by = db.Column(db.String(80), nullable=True)

    @property
    def algorithms(self) -> list:
        return json.loads(self.digest_algorithms)

    @property
    def kinds(self) -> list:
        return json.loads(self.file_types)


class CodeSigningProfileKey(db.Model):
    """The API key a profile accepts, by the hash of its secret: SQLite gives the number of a deleted
    key to the next one, a hash never comes back."""
    __tablename__ = 'code_signing_profile_keys'

    id = db.Column(db.Integer, primary_key=True)
    profile_id = db.Column(db.Integer, db.ForeignKey('code_signing_profiles.id', ondelete='CASCADE'),
                           nullable=False, index=True)
    key_hash = db.Column(db.String(255), unique=True, nullable=False)
    # Drawn once for the key, kept when it is renamed or regenerated, never given to another: it names the
    # key in the journal and the audit
    key_reference = db.Column(db.String(36), nullable=False, index=True, default=lambda: str(uuid.uuid4()))
    created_at = db.Column(db.DateTime, default=utc_now)
    created_by = db.Column(db.String(80), nullable=True)


class CodeSignature(db.Model):
    """One signature asked and accepted, kept for good. ``pending``: its line was opened and never
    completed, so a signature may exist that was not handed out."""
    __tablename__ = 'code_signatures'
    __table_args__ = (
        db.Index('ix_code_signatures_profile_requested', 'profile_id', 'requested_at'),
        db.Index('ix_code_signatures_state_requested', 'state', 'requested_at'),
        {'sqlite_autoincrement': True},
    )

    id = db.Column(db.Integer, primary_key=True)
    refid = db.Column(db.String(36), unique=True, nullable=False)
    state = db.Column(db.String(16), nullable=False, default=PENDING)
    requested_at = db.Column(db.DateTime, nullable=False, index=True)
    completed_at = db.Column(db.DateTime, nullable=True)
    # NULL once the profile is gone; the names are those of the day
    profile_id = db.Column(db.Integer, nullable=True)
    profile_name = db.Column(db.String(100), nullable=False)
    key_reference = db.Column(db.String(36), nullable=True, index=True)
    key_name = db.Column(db.String(100), nullable=True)
    key_prefix = db.Column(db.String(20), nullable=True)
    username = db.Column(db.String(80), nullable=True)
    client_ip = db.Column(db.String(64), nullable=True)
    file_type = db.Column(db.String(16), nullable=False)
    digest_algorithm = db.Column(db.String(16), nullable=False)
    digest = db.Column(db.String(128), nullable=False, index=True)
    # Declared by the caller: UCM never sees the file
    file_name = db.Column(db.Text, nullable=True)
    certificate_refid = db.Column(db.String(36), nullable=True)
    certificate_serial = db.Column(db.String(100), nullable=True)
    certificate_sha256 = db.Column(db.String(64), nullable=True, index=True)
    timestamp_serial = db.Column(db.String(100), nullable=True)
    timestamp_time = db.Column(db.DateTime, nullable=True)

    def to_dict(self):
        shown = {name: getattr(self, name) for name in (
            'id', 'state', 'profile_id', 'profile_name', 'key_reference', 'key_name', 'key_prefix', 'username',
            'client_ip', 'file_type', 'digest_algorithm', 'digest', 'file_name', 'certificate_refid', 'certificate_serial',
            'certificate_sha256', 'timestamp_serial')}
        return {**shown, 'file_name_verified': False, 'requested_at': utc_isoformat(self.requested_at),
                'completed_at': utc_isoformat(self.completed_at),
                'timestamp_time': utc_isoformat(self.timestamp_time)}
