"""
Discovery Models — ScanProfile, ScanRun, DiscoveryHostResult, DiscoveredCertificate
"""
import base64
import binascii
import hashlib
import json
import ssl
from datetime import datetime, timezone

from sqlalchemy import event, inspect

from models import db
from models.ca import CA
from models.certificate import Certificate
from utils.datetime_utils import utc_isoformat, utc_now


class ScanProfile(db.Model):
    """Saved scan configuration with optional scheduling."""
    __tablename__ = 'discovery_scan_profiles'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False, unique=True)
    description = db.Column(db.Text)
    targets = db.Column(db.Text, nullable=False, default='[]')
    ports = db.Column(db.Text, nullable=False, default='[443]')
    schedule_enabled = db.Column(db.Boolean, nullable=False, default=False)
    schedule_interval_minutes = db.Column(db.Integer, nullable=False, default=1440)
    notify_on_new = db.Column(db.Boolean, nullable=False, default=True)
    notify_on_change = db.Column(db.Boolean, nullable=False, default=True)
    notify_on_expiry = db.Column(db.Boolean, nullable=False, default=True)
    notify_email = db.Column(db.String(255))  # empty: the SMTP sender address
    timeout = db.Column(db.Integer, nullable=False, default=5)
    max_workers = db.Column(db.Integer, nullable=False, default=20)
    resolve_dns = db.Column(db.Boolean, nullable=False, default=False)
    # STARTTLS before the handshake (smtp, imap, pop3, ldap, ftp), tls for direct; NULL: auto, by port
    protocol = db.Column(db.String(16))
    last_scan_at = db.Column(db.DateTime)
    next_scan_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=utc_now)
    updated_at = db.Column(db.DateTime, default=utc_now)

    runs = db.relationship('ScanRun', backref='profile', lazy='dynamic')
    discovered = db.relationship('DiscoveredCertificate', backref='profile', lazy='dynamic')

    @property
    def targets_list(self):
        try:
            return json.loads(self.targets) if self.targets else []
        except (json.JSONDecodeError, TypeError):
            return []

    @targets_list.setter
    def targets_list(self, val):
        self.targets = json.dumps(val) if val else '[]'

    @property
    def ports_list(self):
        try:
            return json.loads(self.ports) if self.ports else [443]
        except (json.JSONDecodeError, TypeError):
            return [443]

    @ports_list.setter
    def ports_list(self, val):
        self.ports = json.dumps(val) if val else '[443]'

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'description': self.description,
            'targets': self.targets_list,
            'ports': self.ports_list,
            'schedule_enabled': self.schedule_enabled,
            'schedule_interval_minutes': self.schedule_interval_minutes,
            'notify_on_new': self.notify_on_new,
            'notify_on_change': self.notify_on_change,
            'notify_on_expiry': self.notify_on_expiry,
            'notify_email': self.notify_email,
            'timeout': self.timeout,
            'max_workers': self.max_workers,
            'resolve_dns': self.resolve_dns,
            'protocol': self.protocol or 'auto',
            'last_scan_at': utc_isoformat(self.last_scan_at),
            'next_scan_at': utc_isoformat(self.next_scan_at),
            'created_at': utc_isoformat(self.created_at),
            'updated_at': utc_isoformat(self.updated_at),
        }


class ScanRun(db.Model):
    """Record of a single scan execution."""
    __tablename__ = 'discovery_scan_runs'

    id = db.Column(db.Integer, primary_key=True)
    scan_profile_id = db.Column(db.Integer, db.ForeignKey('discovery_scan_profiles.id', ondelete='SET NULL'))
    started_at = db.Column(db.DateTime, default=utc_now)
    completed_at = db.Column(db.DateTime)
    status = db.Column(db.String(32), nullable=False, default='running')
    total_targets = db.Column(db.Integer, nullable=False, default=0)
    targets_scanned = db.Column(db.Integer, nullable=False, default=0)
    certs_found = db.Column(db.Integer, nullable=False, default=0)
    new_certs = db.Column(db.Integer, nullable=False, default=0)
    changed_certs = db.Column(db.Integer, nullable=False, default=0)
    errors = db.Column(db.Integer, nullable=False, default=0)
    triggered_by = db.Column(db.String(32), nullable=False, default='manual')
    triggered_by_user = db.Column(db.String(100))
    timeout = db.Column(db.Integer, nullable=False, default=5)
    max_workers = db.Column(db.Integer, nullable=False, default=20)
    resolve_dns = db.Column(db.Boolean, nullable=False, default=False)
    # The node whose process runs the scan: HA recovery only fails runs of nodes gone
    node_id = db.Column(db.String(255))
    # Hosts handled so far by outcome (JSON), kept once their rows are gone; NULL: a run before #531
    outcome_counts = db.Column(db.Text)

    @property
    def outcomes(self):
        try:
            counts = json.loads(self.outcome_counts or 'null')
        except ValueError:
            return None
        return counts if isinstance(counts, dict) else None

    @property
    def duration_seconds(self):
        if self.started_at and self.completed_at:
            return (self.completed_at - self.started_at).total_seconds()
        return None

    def to_dict(self):
        return {
            'id': self.id,
            'scan_profile_id': self.scan_profile_id,
            'profile_name': self.profile.name if self.profile else None,
            'started_at': utc_isoformat(self.started_at),
            'completed_at': utc_isoformat(self.completed_at),
            'status': self.status,
            'total_targets': self.total_targets,
            'targets_scanned': self.targets_scanned,
            'certs_found': self.certs_found,
            'new_certs': self.new_certs,
            'changed_certs': self.changed_certs,
            'errors': self.errors,
            'outcomes': self.outcomes,
            'triggered_by': self.triggered_by,
            'triggered_by_user': self.triggered_by_user,
            'timeout': self.timeout,
            'max_workers': self.max_workers,
            'resolve_dns': self.resolve_dns,
            'duration_seconds': self.duration_seconds,
        }


class DiscoveryHostResult(db.Model):
    """What a scan made of one host and port (#531), written as the scan goes. Kept for the last
    scans only (services/discovery/ledger.py); ScanRun.outcome_counts outlives the rows."""
    __tablename__ = 'discovery_host_results'

    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.Integer, db.ForeignKey('discovery_scan_runs.id', ondelete='CASCADE'), nullable=False)
    target = db.Column(db.String(1024), nullable=False)
    port = db.Column(db.Integer, nullable=False)
    # Another certificate of the same address, presented for one of the names of the first
    sni_hostname = db.Column(db.String(1024), nullable=False, default='')
    outcome = db.Column(db.String(16), nullable=False)
    error = db.Column(db.Text)
    discovered_certificate_id = db.Column(
        db.Integer, db.ForeignKey('discovered_certificates.id', ondelete='SET NULL'), index=True)
    checked_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    __table_args__ = (db.Index('ix_discovery_host_results_run', 'run_id', 'outcome', 'id'),)


class DiscoveredCertificate(db.Model):
    """Certificate discovered via TLS network scan."""
    __tablename__ = 'discovered_certificates'

    id = db.Column(db.Integer, primary_key=True)
    scan_profile_id = db.Column(db.Integer, db.ForeignKey('discovery_scan_profiles.id', ondelete='SET NULL'))
    target = db.Column(db.String(1024), nullable=False)
    port = db.Column(db.Integer, nullable=False, default=443)
    sni_hostname = db.Column(db.String(1024), nullable=False, default='')
    subject = db.Column(db.Text)
    issuer = db.Column(db.Text)
    serial_number = db.Column(db.String(100))
    not_before = db.Column(db.DateTime)
    not_after = db.Column(db.DateTime)
    fingerprint_sha256 = db.Column(db.String(64), index=True)
    pem_certificate = db.Column(db.Text)
    status = db.Column(db.String(32), nullable=False, default='unmanaged')
    ucm_certificate_id = db.Column(db.Integer, db.ForeignKey('certificates.id', ondelete='SET NULL'))
    first_seen = db.Column(db.DateTime, default=utc_now)
    last_seen = db.Column(db.DateTime, default=utc_now)
    last_changed_at = db.Column(db.DateTime)
    previous_fingerprint = db.Column(db.String(64))
    # Fingerprint whose expiry the profile's notification already reported
    expiry_notified_fingerprint = db.Column(db.String(64))
    dns_hostname = db.Column(db.String(1024))
    san_dns_names = db.Column(db.Text, nullable=False, default='[]')
    san_ip_addresses = db.Column(db.Text, nullable=False, default='[]')
    san_emails = db.Column(db.Text, nullable=False, default='[]')
    san_uris = db.Column(db.Text, nullable=False, default='[]')
    scan_error = db.Column(db.Text)
    # The protocol the certificate was read with; NULL: direct TLS, as every row found before #496
    protocol = db.Column(db.String(16))
    # The handshake that presented the certificate of this fingerprint: its details are those of
    # another certificate once the two differ (a node of the release before writes none), NULL never kept
    handshake_fingerprint = db.Column(db.String(64))
    tls_version = db.Column(db.String(16))
    cipher = db.Column(db.String(64))
    # Every certificate the server sent, in its order, PEM one after the other
    presented_chain = db.Column(db.Text)

    ucm_certificate = db.relationship('Certificate', backref='discovered_instances')

    __table_args__ = (
        db.UniqueConstraint('target', 'port', 'sni_hostname', name='uq_disc_cert_target_port_sni'),
    )

    @property
    def is_expired(self):
        if not self.not_after:
            return False
        na = self.not_after
        if na.tzinfo is None:
            na = na.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) > na

    @property
    def days_until_expiry(self):
        from utils.days_remaining import days_remaining
        return days_remaining(self.not_after)

    @property
    def handshake_kept(self):
        """Whether the TLS version, cipher and chain are those of the certificate shown."""
        return bool(self.handshake_fingerprint) and self.handshake_fingerprint == self.fingerprint_sha256

    @property
    def previous_version_of(self):
        """The certificate that replaced the one seen here, when it is an earlier version UCM holds."""
        seen = self.ucm_certificate
        if seen is None or seen.version_of_id is None:
            return None
        current = db.session.get(type(seen), seen.version_of_id)
        return current and {'id': current.id, 'name': current.descr or current.subject_cn,
                            'replaced_at': utc_isoformat(seen.replaced_at)}

    def to_dict(self):
        return {
            'id': self.id,
            'scan_profile_id': self.scan_profile_id,
            'target': self.target,
            'port': self.port,
            'sni_hostname': self.sni_hostname or None,
            'subject': self.subject,
            'issuer': self.issuer,
            'serial_number': self.serial_number,
            'not_before': utc_isoformat(self.not_before),
            'not_after': utc_isoformat(self.not_after),
            'fingerprint_sha256': self.fingerprint_sha256,
            'status': self.status,
            'ucm_certificate_id': self.ucm_certificate_id,
            'previous_version_of': self.previous_version_of,
            'first_seen': utc_isoformat(self.first_seen),
            'last_seen': utc_isoformat(self.last_seen),
            'last_changed_at': utc_isoformat(self.last_changed_at),
            'previous_fingerprint': self.previous_fingerprint,
            'dns_hostname': self.dns_hostname,
            'san_dns_names': json.loads(self.san_dns_names) if self.san_dns_names else [],
            'san_ip_addresses': json.loads(self.san_ip_addresses) if self.san_ip_addresses else [],
            'san_emails': json.loads(self.san_emails) if self.san_emails else [],
            'san_uris': json.loads(self.san_uris) if self.san_uris else [],
            'is_expired': self.is_expired,
            'days_until_expiry': self.days_until_expiry,
            'scan_error': self.scan_error,
            'protocol': self.protocol or 'tls',
        }


# --- A certificate enters the inventory -------------------------------------------

def _digest(crt):
    """The SHA-256 a scan records for the certificate stored in ``crt`` (base64 of its PEM)."""
    try:
        return hashlib.sha256(ssl.PEM_cert_to_DER_cert(base64.b64decode(crt).decode('ascii').strip())).hexdigest().upper()
    except (binascii.Error, TypeError, ValueError):
        return None


def _now_held(connection, record, certificate_id):
    """The endpoints that serve *record* are known at once, whichever import or issuance stored it."""
    digest = _digest(record.crt) if record.crt else None
    if digest is None:
        return
    seen = DiscoveredCertificate.__table__
    connection.execute(seen.update().where(
        seen.c.fingerprint_sha256 == digest, seen.c.status == 'unmanaged',
    ).values(status='managed', ucm_certificate_id=certificate_id))


@event.listens_for(Certificate, 'after_insert')
@event.listens_for(CA, 'after_insert')
def _stored(_mapper, connection, record):
    _now_held(connection, record, record.id if isinstance(record, Certificate) else None)


@event.listens_for(Certificate, 'after_update')
@event.listens_for(CA, 'after_update')
def _replaced(_mapper, connection, record):
    if inspect(record).attrs.crt.history.has_changes():
        _now_held(connection, record, record.id if isinstance(record, Certificate) else None)
