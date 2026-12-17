"""
SSH Certificate Authority Models

SSH CAs are separate from X.509 CAs — they use the OpenSSH certificate format
(PROTOCOL.certkeys) rather than X.509v3. Two models:

- SSHCertificateAuthority: stores CA key pair, type (user/host), serial counter
- SSHCertificate: stores issued SSH certificates with principals, extensions, etc.

Uses `cryptography` library's native SSHCertificateBuilder (v46+).
"""

import json
import uuid
from utils.datetime_utils import utc_now, utc_isoformat

try:
    from models import db
except ImportError:
    db = None


class SSHCertificateAuthority(db.Model if db else object):
    """SSH Certificate Authority — manages OpenSSH CA key pairs"""

    __tablename__ = 'ssh_cas'
    # One HSM key backs one SSH CA at most (migration 163); NULLs stay distinct. An id is
    # never handed out again (199): the audit names a deleted CA by it
    __table_args__ = (db.Index('uq_ssh_cas_hsm_key_id', 'hsm_key_id', unique=True),
                      {'sqlite_autoincrement': True}) if db else ()

    id = db.Column(db.Integer, primary_key=True)
    refid = db.Column(db.String(36), unique=True, nullable=False, index=True,
                      default=lambda: str(uuid.uuid4()))
    descr = db.Column(db.String(255), nullable=False)

    # CA type: 'user' or 'host'
    ca_type = db.Column(db.String(10), nullable=False, index=True)

    # Key material — public key in OpenSSH format, private key base64-encoded (optionally encrypted)
    public_key = db.Column(db.Text, nullable=False)
    # An HSM-backed CA stores no private key: the column stays an empty string
    private_key = db.Column(db.Text, nullable=False)
    # 'software' (private_key above) or 'hsm' (the key lives on the token; hsm_key_id points at it)
    key_source = db.Column(db.String(20), nullable=False, default='software', server_default='software')
    hsm_key_id = db.Column(db.Integer, db.ForeignKey('hsm_keys.id'), nullable=True)
    hsm_key = db.relationship('HsmKey', backref='ssh_certificate_authorities')

    # Key metadata
    key_type = db.Column(db.String(20), nullable=False)  # ed25519, rsa, ecdsa-p256, ecdsa-p384, ecdsa-p521
    fingerprint = db.Column(db.String(100), nullable=False, index=True)  # SHA256:base64

    # Serial counter — atomically incremented for each issued cert
    serial_counter = db.Column(db.Integer, default=0, nullable=False)

    # Default validity (seconds) — overridable per cert
    default_ttl = db.Column(db.BigInteger, default=86400)  # 24h for user, 31536000 for host

    # Max allowed validity (seconds) — 0 means unlimited
    max_ttl = db.Column(db.BigInteger, default=0)

    # Default extensions for user certs (JSON list of extension names)
    default_extensions = db.Column(db.Text)

    # JSON list of allowed principal patterns (fnmatch)
    allowed_principals = db.Column(db.Text)
    # An empty list signs for nothing unless this says any principal will do
    allow_any_principal = db.Column(db.Boolean, default=False, nullable=False)
    # Off: the CA names every certificate principals@CA, as sshd will log it
    allow_custom_key_id = db.Column(db.Boolean, default=False, nullable=False)

    # Comment / notes
    comment = db.Column(db.Text)

    # Audit
    created_at = db.Column(db.DateTime, default=utc_now)
    created_by = db.Column(db.String(80))

    # Ownership
    # No access control reads it; kept for older databases and backups
    owner_group_id = db.Column(db.Integer, db.ForeignKey('groups.id'), nullable=True)
    owner_group = db.relationship('Group', backref='owned_ssh_cas')

    # Relationships
    certificates = db.relationship('SSHCertificate', backref='ca', lazy='dynamic',
                                   cascade='all, delete-orphan')
    published_krl = db.relationship('SSHKRL', uselist=False, cascade='all, delete-orphan')

    VALID_CA_TYPES = ['user', 'host']
    VALID_KEY_TYPES = ['ed25519', 'rsa', 'ecdsa-p256', 'ecdsa-p384', 'ecdsa-p521']

    # Standard OpenSSH user cert extensions
    STANDARD_EXTENSIONS = [
        'permit-pty',
        'permit-user-rc',
        'permit-agent-forwarding',
        'permit-port-forwarding',
        'permit-X11-forwarding',
    ]

    def get_default_extensions(self):
        """Get default extensions list.

        An unset column (NULL — the policy was never configured) serves the
        standard OpenSSH extension set, so pre-existing CAs keep issuing
        unchanged. A stored empty list ('[]') is an explicit "no extensions"
        policy and returns []. Since signing.py enforces this list as the
        allow-list for caller-requested extensions, the distinction is a
        security boundary: without it, clearing the policy re-inflated to the
        full standard set (permit-port-forwarding and permit-agent-forwarding
        included).
        """
        if not self.default_extensions:
            return list(self.STANDARD_EXTENSIONS)
        try:
            return json.loads(self.default_extensions)
        except (json.JSONDecodeError, TypeError):
            return list(self.STANDARD_EXTENSIONS)

    def set_default_extensions(self, extensions):
        """Set default extensions from list.

        ``None`` clears the column back to "unset" (standard set applies).
        An empty list is persisted as ``'[]'`` — an explicit "nothing
        permitted" policy. It used to collapse to ``None`` (``if extensions``
        is falsy for ``[]``), which the getter re-inflated to the full
        standard set: an admin clearing the policy silently got allow-all.
        """
        self.default_extensions = (
            json.dumps(extensions) if extensions is not None else None
        )

    def get_allowed_principals(self):
        """Get allowed principals list"""
        if not self.allowed_principals:
            return []
        try:
            return json.loads(self.allowed_principals)
        except (json.JSONDecodeError, TypeError):
            return []

    def set_allowed_principals(self, principals):
        """Set allowed principals from list"""
        self.allowed_principals = json.dumps(principals) if principals else None

    def to_dict(self):
        """Convert to dict for API response"""
        cert_count = self.certificates.count() if self.certificates else 0
        revoked_count = self.certificates.filter_by(revoked=True).count() if self.certificates else 0

        return {
            'id': self.id,
            'refid': self.refid,
            'descr': self.descr,
            'name': self.descr,
            'ca_type': self.ca_type,
            'public_key': self.public_key,
            'key_type': self.key_type,
            'key_source': self.key_source or 'software',
            'hsm_key_id': self.hsm_key_id,
            'hsm_key_label': self.hsm_key.label if self.hsm_key else None,
            'fingerprint': self.fingerprint,
            'serial_counter': self.serial_counter,
            'default_ttl': self.default_ttl,
            'max_ttl': self.max_ttl,
            'default_extensions': self.get_default_extensions(),
            'allowed_principals': self.get_allowed_principals(),
            'allow_any_principal': bool(self.allow_any_principal),
            'allow_custom_key_id': bool(self.allow_custom_key_id),
            'comment': self.comment,
            'created_at': utc_isoformat(self.created_at),
            'created_by': self.created_by,
            'owner_group_name': self.owner_group.name if self.owner_group else None,
            'cert_count': cert_count,
            'revoked_count': revoked_count,
        }

    def __repr__(self):
        return f'<SSHCertificateAuthority {self.descr} ({self.ca_type})>'


class SSHCertificate(db.Model if db else object):
    """SSH Certificate — issued by an SSH CA"""

    __tablename__ = 'ssh_certificates'
    # A KRL revokes by serial (PROTOCOL.krl): a non-zero serial once per CA; rows issued twice
    # before 3.0 keep their number, marked by upgrade step 168 (utils/ssh_serials.py). An id is
    # never handed out again (199): the audit names a deleted certificate by it
    __table_args__ = (db.Index('uq_ssh_certificates_ca_serial', 'ssh_ca_id', 'serial', unique=True,
                               sqlite_where=db.text('serial <> 0 AND NOT serial_duplicate'),
                               postgresql_where=db.text('serial <> 0 AND NOT serial_duplicate')),
                      {'sqlite_autoincrement': True}) if db else ()

    id = db.Column(db.Integer, primary_key=True)
    refid = db.Column(db.String(36), unique=True, nullable=False, index=True,
                      default=lambda: str(uuid.uuid4()))
    descr = db.Column(db.String(255))

    # FK to SSH CA
    ssh_ca_id = db.Column(db.Integer, db.ForeignKey('ssh_cas.id'), nullable=False, index=True)

    # Certificate type: 'user' (1) or 'host' (2)
    cert_type = db.Column(db.String(10), nullable=False, index=True)

    # OpenSSH certificate key_id field; principals@CA name has no fixed bound
    key_id = db.Column(db.Text, nullable=False)

    # The subject's public key (OpenSSH format)
    public_key = db.Column(db.Text, nullable=False)

    # The signed certificate (OpenSSH format: "ssh-...-cert-v01@openssh.com AAAA...")
    certificate = db.Column(db.Text, nullable=False)

    # Principals (JSON array of strings)
    principals = db.Column(db.Text, nullable=False)

    # Serial number assigned by the CA
    serial = db.Column(db.Integer, nullable=False, index=True)
    # Shares its serial with another certificate of its CA: out of the unique index, shown with its remedy
    serial_duplicate = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())

    # Validity window (stored as UTC datetime for easy querying)
    valid_from = db.Column(db.DateTime, nullable=False)
    valid_to = db.Column(db.DateTime, nullable=False, index=True)

    # Key metadata
    key_type = db.Column(db.String(20), nullable=False)  # ed25519, rsa, ecdsa-p256, etc.
    fingerprint = db.Column(db.String(100), nullable=False, index=True)  # Subject key fingerprint

    # Extensions and critical options (JSON dicts)
    extensions = db.Column(db.Text)
    critical_options = db.Column(db.Text)

    # Revocation
    revoked = db.Column(db.Boolean, default=False, index=True)
    revoked_at = db.Column(db.DateTime)
    revoke_reason = db.Column(db.String(255))

    # Source: 'web', 'api', 'auto'
    source = db.Column(db.String(20), default='web')

    # Audit
    created_at = db.Column(db.DateTime, default=utc_now)
    created_by = db.Column(db.String(80))

    # Ownership
    # No access control reads it; kept for older databases and backups
    owner_group_id = db.Column(db.Integer, db.ForeignKey('groups.id'), nullable=True)
    owner_group = db.relationship('Group', backref='owned_ssh_certificates')

    VALID_CERT_TYPES = ['user', 'host']

    def get_principals(self):
        """Get principals as list"""
        if not self.principals:
            return []
        try:
            return json.loads(self.principals)
        except (json.JSONDecodeError, TypeError):
            return []

    def set_principals(self, principals):
        """Set principals from list"""
        self.principals = json.dumps(principals)

    def get_extensions(self):
        """Get extensions as dict"""
        if not self.extensions:
            return {}
        try:
            return json.loads(self.extensions)
        except (json.JSONDecodeError, TypeError):
            return {}

    def set_extensions(self, extensions):
        """Set extensions from dict"""
        self.extensions = json.dumps(extensions) if extensions else None

    def get_critical_options(self):
        """Get critical options as dict"""
        if not self.critical_options:
            return {}
        try:
            return json.loads(self.critical_options)
        except (json.JSONDecodeError, TypeError):
            return {}

    def set_critical_options(self, options):
        """Set critical options from dict"""
        self.critical_options = json.dumps(options) if options else None

    @property
    def is_expired(self):
        """Check if certificate has expired"""
        if not self.valid_to:
            return False
        return self.valid_to < utc_now()

    @property
    def no_expiry(self):
        """valid_before all-1s, stored as 9999-12-31T23:59:59 (#497)."""
        from utils.validity import is_no_expiry
        return is_no_expiry(self.valid_to)

    @property
    def status(self):
        """Compute certificate status"""
        if self.revoked:
            return 'revoked'
        if self.is_expired:
            return 'expired'
        return 'valid'

    @staticmethod
    def shared_serials():
        """{(ssh_ca_id, serial): ids} of every serial two certificates of one CA hold; one query."""
        marked = (db.session.query(SSHCertificate.ssh_ca_id, SSHCertificate.serial)
                  .filter(SSHCertificate.serial_duplicate.is_(True)).distinct().subquery())
        rows = (db.session.query(SSHCertificate.id, SSHCertificate.ssh_ca_id, SSHCertificate.serial)
                .join(marked, db.and_(SSHCertificate.ssh_ca_id == marked.c.ssh_ca_id,
                                      SSHCertificate.serial == marked.c.serial))
                .order_by(SSHCertificate.id))
        shared = {}
        for row_id, ca_id, serial in rows:
            shared.setdefault((ca_id, serial), []).append(row_id)
        return shared

    def to_dict(self, shared=None):
        """API form; *shared*: ``shared_serials()`` read once for a page of certificates."""
        return {
            'id': self.id,
            'refid': self.refid,
            'descr': self.descr,
            'ssh_ca_id': self.ssh_ca_id,
            'ca_name': self.ca.descr if self.ca else None,
            'ca_fingerprint': self.ca.fingerprint if self.ca else None,
            'cert_type': self.cert_type,
            'key_id': self.key_id,
            'public_key': self.public_key,
            'certificate': self.certificate,
            'principals': self.get_principals(),
            'serial': self.serial,
            # Ids of the other certificates of this CA holding this serial: a KRL revokes them all
            'serial_shared_with': [i for i in (SSHCertificate.shared_serials() if shared is None else shared)
                                   .get((self.ssh_ca_id, self.serial), []) if i != self.id] if self.serial else [],
            'valid_from': utc_isoformat(self.valid_from),
            'valid_to': utc_isoformat(self.valid_to),
            'no_expiry': self.no_expiry,
            'key_type': self.key_type,
            'fingerprint': self.fingerprint,
            'extensions': self.get_extensions(),
            'critical_options': self.get_critical_options(),
            'revoked': self.revoked,
            'revoked_at': utc_isoformat(self.revoked_at),
            'revoke_reason': self.revoke_reason,
            'source': self.source,
            'status': self.status,
            'created_at': utc_isoformat(self.created_at),
            'created_by': self.created_by,
            'owner_group_name': self.owner_group.name if self.owner_group else None,
        }

    def __repr__(self):
        return f'<SSHCertificate {self.key_id} ({self.cert_type})>'


class SSHKRL(db.Model if db else object):
    """The KRL an SSH CA publishes, in the database so every node serves the same bytes (HA).
    ``digest`` covers the CA key and its revocation lines: a new set is a new KRL and version."""

    __tablename__ = 'ssh_krls'

    ssh_ca_id = db.Column(db.Integer, db.ForeignKey('ssh_cas.id', ondelete='CASCADE'),
                          primary_key=True, autoincrement=False)
    # PROTOCOL.krl krl_version: grows with every change, never with a download
    version = db.Column(db.BigInteger, nullable=False)
    digest = db.Column(db.String(64), nullable=False)
    data = db.Column(db.LargeBinary, nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False)


class SSHRevocationTombstone(db.Model if db else object):
    """The KRL line of a revoked certificate without expiry that was deleted (#497): nothing
    else would ever end it, so its revocation outlives the row, as revoked_serials does in X.509."""

    __tablename__ = 'ssh_revocation_tombstones'

    id = db.Column(db.Integer, primary_key=True)
    refid = db.Column(db.String(36), unique=True, nullable=False, default=lambda: str(uuid.uuid4()))
    ssh_ca_id = db.Column(db.Integer, db.ForeignKey('ssh_cas.id', ondelete='CASCADE'),
                          nullable=False, index=True)
    serial = db.Column(db.Integer, nullable=False, default=0)
    key_id = db.Column(db.Text)
    # The ssh-keygen KRL specification line the certificate was revoked by
    line = db.Column(db.Text, nullable=False)
    revoked_at = db.Column(db.DateTime)
    revoke_reason = db.Column(db.String(255))
    deleted_at = db.Column(db.DateTime, nullable=False, default=utc_now)


class SSHHostEnrollmentToken(db.Model if db else object):
    """A single-use, short-lived token an administrator hands to one server: exchanged once for
    a host certificate of its CA, for the principals it lists. Only the SHA-256 of it is kept."""

    __tablename__ = 'ssh_host_enrollment_tokens'

    id = db.Column(db.Integer, primary_key=True)
    ssh_ca_id = db.Column(db.Integer, db.ForeignKey('ssh_cas.id', ondelete='CASCADE'), nullable=False, index=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    token_prefix = db.Column(db.String(16), nullable=False)
    descr = db.Column(db.String(255))
    principals = db.Column(db.Text, nullable=False)
    # None: the CA's default validity
    validity_seconds = db.Column(db.BigInteger)
    renew_percent = db.Column(db.Integer, nullable=False, default=30, server_default='30')
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime)
    used_by_host_id = db.Column(db.Integer)
    revoked_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    created_by = db.Column(db.String(80))

    ca = db.relationship('SSHCertificateAuthority')

    def get_principals(self):
        try:
            return json.loads(self.principals or '[]')
        except (json.JSONDecodeError, TypeError):
            return []

    @property
    def state(self):
        if self.revoked_at:
            return 'revoked'
        if self.used_at:
            return 'used'
        if self.expires_at <= utc_now():
            return 'expired'
        return 'active'

    def to_dict(self):
        return {
            'id': self.id,
            'ssh_ca_id': self.ssh_ca_id,
            'ca_name': self.ca.descr if self.ca else None,
            'token_prefix': self.token_prefix,
            'descr': self.descr,
            'principals': self.get_principals(),
            'validity_seconds': self.validity_seconds,
            'renew_percent': self.renew_percent,
            'expires_at': utc_isoformat(self.expires_at),
            'used_at': utc_isoformat(self.used_at),
            'used_by_host_id': self.used_by_host_id,
            'revoked_at': utc_isoformat(self.revoked_at),
            'state': self.state,
            'created_at': utc_isoformat(self.created_at),
            'created_by': self.created_by,
        }


class SSHHost(db.Model if db else object):
    """A server enrolled with a host CA: its host key, the principals it was enrolled for and
    the certificate it presents now, renewed by proof of possession of that key."""

    __tablename__ = 'ssh_hosts'
    # An id is never handed out again (199): the audit names a host deleted with its CA by it
    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True)
    refid = db.Column(db.String(36), unique=True, nullable=False, default=lambda: str(uuid.uuid4()))
    ssh_ca_id = db.Column(db.Integer, db.ForeignKey('ssh_cas.id', ondelete='CASCADE'), nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False)
    principals = db.Column(db.Text, nullable=False)
    public_key = db.Column(db.Text, nullable=False)
    key_type = db.Column(db.String(20), nullable=False)
    fingerprint = db.Column(db.String(100), nullable=False, index=True)
    validity_seconds = db.Column(db.BigInteger)
    renew_percent = db.Column(db.Integer, nullable=False, default=30, server_default='30')
    certificate_id = db.Column(db.Integer, db.ForeignKey('ssh_certificates.id', ondelete='SET NULL'))
    auto_renew = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    revoked_at = db.Column(db.DateTime)
    enrolled_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    enrolled_ip = db.Column(db.String(45))
    token_id = db.Column(db.Integer)
    last_renewed_at = db.Column(db.DateTime)
    last_seen_at = db.Column(db.DateTime)
    # Reported by the agent's KRL download (?host=<refid>), never inferred
    last_krl_sync_at = db.Column(db.DateTime)
    # The pending renewal challenge: single use, minutes long
    challenge = db.Column(db.String(64))
    challenge_expires_at = db.Column(db.DateTime)

    ca = db.relationship('SSHCertificateAuthority')
    certificate = db.relationship('SSHCertificate')

    def get_principals(self):
        try:
            return json.loads(self.principals or '[]')
        except (json.JSONDecodeError, TypeError):
            return []

    @property
    def state(self):
        if self.revoked_at:
            return 'revoked'
        cert = self.certificate
        # A host certificate is deleted only once expired
        if cert is None or cert.is_expired:
            return 'expired' if not (cert and cert.revoked) else 'revoked'
        if cert.revoked:
            return 'revoked'
        return 'valid'

    def to_dict(self):
        cert = self.certificate
        return {
            'id': self.id,
            'refid': self.refid,
            'ssh_ca_id': self.ssh_ca_id,
            'ca_name': self.ca.descr if self.ca else None,
            'name': self.name,
            'principals': self.get_principals(),
            'key_type': self.key_type,
            'fingerprint': self.fingerprint,
            'validity_seconds': self.validity_seconds,
            'renew_percent': self.renew_percent,
            'auto_renew': bool(self.auto_renew) and not self.revoked_at,
            'state': self.state,
            'certificate_id': self.certificate_id,
            'certificate_serial': cert.serial if cert else None,
            'valid_from': utc_isoformat(cert.valid_from) if cert else None,
            'valid_to': utc_isoformat(cert.valid_to) if cert else None,
            'revoked_at': utc_isoformat(self.revoked_at),
            'enrolled_at': utc_isoformat(self.enrolled_at),
            'enrolled_ip': self.enrolled_ip,
            'last_renewed_at': utc_isoformat(self.last_renewed_at),
            'last_seen_at': utc_isoformat(self.last_seen_at),
            'last_krl_sync_at': utc_isoformat(self.last_krl_sync_at),
        }
