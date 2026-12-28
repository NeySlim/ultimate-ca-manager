"""
Email Notification Models for UCM
Includes SMTP configuration, notification rules, and logs
"""
import json
from datetime import datetime
from models import db
from utils.datetime_utils import utc_now, utc_isoformat


# The sender name of a mail server saved without one, shown before the first save
DEFAULT_FROM_NAME = 'UCM Certificate Manager'


class SMTPConfig(db.Model):
    """SMTP Configuration for email notifications"""
    __tablename__ = "smtp_config"
    
    id = db.Column(db.Integer, primary_key=True)
    smtp_host = db.Column(db.String(255))
    # 587 when left out; a None given is stored, as no port
    smtp_port = db.Column(db.Integer().evaluates_none(), default=587)
    smtp_user = db.Column(db.String(255))
    _smtp_password = db.Column('smtp_password', db.String(512))  # Encrypted
    smtp_from = db.Column(db.String(255))
    smtp_from_name = db.Column(db.String(255), default=DEFAULT_FROM_NAME)
    smtp_use_tls = db.Column(db.Boolean, default=True)
    smtp_use_ssl = db.Column(db.Boolean, default=False)
    smtp_auth = db.Column(db.Boolean, default=True)
    smtp_content_type = db.Column(db.String(10), default='html')  # html, text, both
    email_template = db.Column(db.Text)  # Custom HTML template (null = use default)
    email_text_template = db.Column(db.Text)  # Custom plain text template (null = use default)
    enabled = db.Column(db.Boolean, default=False)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now)
    updated_by = db.Column(db.String(80))

    # OAuth2 (XOAUTH2) authentication — alternative to password auth.
    # When smtp_auth_method == 'oauth2', email_service uses services.smtp_oauth
    # to mint a short-lived access token from the stored refresh_token.
    smtp_auth_method = db.Column(db.String(20), default='password', nullable=False)
    smtp_oauth_provider = db.Column(db.String(20))               # google | microsoft | custom
    smtp_oauth_tenant_id = db.Column(db.String(100))             # microsoft: 'consumers' | 'common' | tenant GUID
    smtp_oauth_client_id = db.Column(db.String(255))
    _smtp_oauth_client_secret = db.Column('smtp_oauth_client_secret', db.String(1024))  # encrypted
    _smtp_oauth_refresh_token = db.Column('smtp_oauth_refresh_token', db.String(4096))  # encrypted
    smtp_oauth_authorize_url = db.Column(db.String(512))         # custom provider only
    smtp_oauth_token_url = db.Column(db.String(512))             # custom provider only
    smtp_oauth_scope = db.Column(db.String(512))                 # custom provider only
    smtp_oauth_redirect_uri = db.Column(db.String(512))          # optional override

    @property
    def delivery_state(self):
        """``not_configured`` (no host), ``disabled``, ``incomplete`` (no port or From) or ``ready`` to send."""
        if not (self.smtp_host or '').strip():
            return 'not_configured'
        if not self.enabled:
            return 'disabled'
        return 'ready' if self.smtp_port and (self.smtp_from or '').strip() else 'incomplete'

    @property
    def smtp_oauth_client_secret(self):
        if not self._smtp_oauth_client_secret:
            return None
        try:
            from utils.encryption import decrypt_if_needed
            return decrypt_if_needed(self._smtp_oauth_client_secret)
        except Exception:
            return self._smtp_oauth_client_secret

    @smtp_oauth_client_secret.setter
    def smtp_oauth_client_secret(self, value):
        if not value:
            self._smtp_oauth_client_secret = None
            return
        try:
            from utils.encryption import encrypt_if_needed
            self._smtp_oauth_client_secret = encrypt_if_needed(value)
        except Exception:
            self._smtp_oauth_client_secret = value

    @property
    def smtp_oauth_refresh_token(self):
        if not self._smtp_oauth_refresh_token:
            return None
        try:
            from utils.encryption import decrypt_if_needed
            return decrypt_if_needed(self._smtp_oauth_refresh_token)
        except Exception:
            return self._smtp_oauth_refresh_token

    @smtp_oauth_refresh_token.setter
    def smtp_oauth_refresh_token(self, value):
        if not value:
            self._smtp_oauth_refresh_token = None
            return
        try:
            from utils.encryption import encrypt_if_needed
            self._smtp_oauth_refresh_token = encrypt_if_needed(value)
        except Exception:
            self._smtp_oauth_refresh_token = value
    
    # SECURITY: Encrypted password property
    @property
    def smtp_password(self):
        """Decrypt SMTP password"""
        if not self._smtp_password:
            return None
        try:
            from utils.encryption import decrypt_if_needed
            return decrypt_if_needed(self._smtp_password)
        except ImportError:
            # Pro module not available, return as-is
            return self._smtp_password
        except Exception:
            return self._smtp_password
    
    @smtp_password.setter
    def smtp_password(self, value):
        """Encrypt SMTP password before storing"""
        if not value:
            self._smtp_password = None
            return
        try:
            from utils.encryption import encrypt_if_needed
            self._smtp_password = encrypt_if_needed(value)
        except ImportError:
            # Pro module not available, store as-is
            self._smtp_password = value
        except Exception:
            self._smtp_password = value
    
    def to_dict(self, include_password=False):
        """Convert to dictionary"""
        data = {
            "id": self.id,
            "smtp_host": self.smtp_host,
            "smtp_port": self.smtp_port,
            "smtp_user": self.smtp_user,
            "smtp_from": self.smtp_from,
            "smtp_from_name": self.smtp_from_name,
            "smtp_use_tls": self.smtp_use_tls,
            "smtp_use_ssl": self.smtp_use_ssl,
            "enabled": self.enabled,
            "has_password": bool(self._smtp_password),
            "smtp_auth_method": self.smtp_auth_method or 'password',
            "smtp_oauth_provider": self.smtp_oauth_provider,
            "smtp_oauth_tenant_id": self.smtp_oauth_tenant_id,
            "smtp_oauth_client_id": self.smtp_oauth_client_id,
            "has_oauth_client_secret": bool(self._smtp_oauth_client_secret),
            "has_oauth_refresh_token": bool(self._smtp_oauth_refresh_token),
            "smtp_oauth_authorize_url": self.smtp_oauth_authorize_url,
            "smtp_oauth_token_url": self.smtp_oauth_token_url,
            "smtp_oauth_scope": self.smtp_oauth_scope,
            "smtp_oauth_redirect_uri": self.smtp_oauth_redirect_uri,
            "updated_at": utc_isoformat(self.updated_at),
            "updated_by": self.updated_by,
        }
        if include_password:
            data["smtp_password"] = self.smtp_password
        return data


class NotificationConfig(db.Model):
    """Notification Configuration (what to send and when)"""
    __tablename__ = "notification_config"
    
    id = db.Column(db.Integer, primary_key=True)
    type = db.Column(db.String(50), unique=True, nullable=False, index=True)
    # Types: cert_expiring, ca_expiring, crl_expiring, cert_issued, cert_revoked, ca_created, security_alert, password_changed
    enabled = db.Column(db.Boolean, default=True)
    days_before = db.Column(db.Integer)  # Largest threshold; single threshold for CRL alerts
    # cert_expiring and ca_expiring: JSON list of day thresholds, each fired once per
    # validity period (#323). days_before mirrors the largest one.
    alert_days = db.Column(db.Text)
    include_revoked = db.Column(db.Boolean, default=False)
    # cert_expiring only: skip certificates issued over ACME, which their
    # clients renew themselves (#386)
    exclude_acme = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    recipients = db.Column(db.Text)  # JSON array of email addresses
    # Never read or written: subjects are built per event. Kept for older databases.
    subject_template = db.Column(db.String(255))
    description = db.Column(db.String(512))
    # Deduplication: don't send same notification within this many hours
    cooldown_hours = db.Column(db.Integer, default=24)
    created_at = db.Column(db.DateTime, default=utc_now)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now)

    DEFAULT_ALERT_DAYS = (30, 14, 7, 1)
    # ca_expiring: moving off a CA takes months (services/ca/expiry_alerts.py)
    CA_ALERT_DAYS = (365, 180, 90, 30, 14, 7, 1)
    WITH_ALERT_DAYS = ('cert_expiring', 'ca_expiring')
    MAX_ALERT_DAYS = 3650  # larger values overflow the scheduler's timedelta arithmetic

    def get_alert_days(self):
        """Thresholds (days before expiry), largest first. Falls back to the
        legacy single days_before, then to the defaults."""
        if self.alert_days:
            try:
                days = sorted({int(d) for d in json.loads(self.alert_days)
                               if 0 < int(d) <= self.MAX_ALERT_DAYS}, reverse=True)
                if days:
                    return days
            except (TypeError, ValueError):
                pass
        if self.days_before and 0 < int(self.days_before) <= self.MAX_ALERT_DAYS:
            return [int(self.days_before)]
        return list(self.CA_ALERT_DAYS if self.type == 'ca_expiring' else self.DEFAULT_ALERT_DAYS)

    def set_alert_days(self, days):
        """Store a validated, deduplicated, descending threshold list and keep
        days_before (largest) in sync for the generic notifications screen."""
        cleaned = sorted({int(d) for d in days if 0 < int(d) <= self.MAX_ALERT_DAYS}, reverse=True)
        if not cleaned:
            raise ValueError('At least one alert threshold between 1 and 3650 days is required')
        self.alert_days = json.dumps(cleaned)
        self.days_before = cleaned[0]
        return cleaned
    
    def to_dict(self):
        """Convert to dictionary"""
        return {
            "id": self.id,
            "type": self.type,
            "enabled": self.enabled,
            "days_before": self.days_before,
            "alert_days": self.get_alert_days(),
            "include_revoked": bool(self.include_revoked),
            "exclude_acme": bool(self.exclude_acme),
            "recipients": json.loads(self.recipients) if self.recipients else [],
            "description": self.description,
            "cooldown_hours": self.cooldown_hours,
            "created_at": utc_isoformat(self.created_at),
            "updated_at": utc_isoformat(self.updated_at),
        }


class NotificationLog(db.Model):
    """Log of sent notifications"""
    __tablename__ = "notification_log"
    
    id = db.Column(db.Integer, primary_key=True)
    type = db.Column(db.String(50), nullable=False, index=True)
    recipient = db.Column(db.String(255), nullable=False)
    subject = db.Column(db.String(255))
    body_preview = db.Column(db.Text)  # First 500 chars
    status = db.Column(db.String(20), nullable=False, index=True)  # sent, failed, pending, retry
    error_message = db.Column(db.Text)
    resource_type = db.Column(db.String(50))  # certificate, ca, crl, user
    resource_id = db.Column(db.String(100))  # refid or ID
    # cert_expiring, ca_expiring: which day threshold this alert covered (#323)
    threshold_days = db.Column(db.Integer)
    retry_count = db.Column(db.Integer, default=0)
    sent_at = db.Column(db.DateTime, default=utc_now, index=True)
    
    # Composite index for deduplication queries
    __table_args__ = (
        db.Index('idx_notification_dedup', 'type', 'resource_type', 'resource_id', 'sent_at'),
        # The last mail of an address, sent or failed (services/notification/reach.py)
        db.Index('ix_notification_log_recipient', 'recipient', 'id'),
    )
    
    def to_dict(self):
        """Convert to dictionary"""
        return {
            "id": self.id,
            "type": self.type,
            "recipient": self.recipient,
            "subject": self.subject,
            "body_preview": self.body_preview[:200] + "..." if self.body_preview and len(self.body_preview) > 200 else self.body_preview,
            "status": self.status,
            "error_message": self.error_message,
            "resource_type": self.resource_type,
            "resource_id": self.resource_id,
            "retry_count": self.retry_count,
            "sent_at": utc_isoformat(self.sent_at),
        }
    
    @classmethod
    def owed_for_threshold(cls, notification_type: str, resource_type: str, resource_id: str,
                           threshold_days: int, recipients: list, since=None):
        """The addresses this threshold is still to be told to: all of *recipients* before the
        first send, then those refused and not served since; None once it is closed. An address
        added after the send is not told the past."""
        query = cls.query.with_entities(cls.recipient, cls.status).filter(
            cls.type == notification_type, cls.resource_type == resource_type,
            cls.resource_id == resource_id, cls.threshold_days == threshold_days,
            cls.status.in_(('sent', 'failed')))
        if since is not None:
            query = query.filter(cls.sent_at >= since)
        told = {status: set() for status in ('sent', 'failed')}
        for recipient, status in query:
            told[status].add(recipient)
        if not told['sent']:
            return list(recipients)
        return [r for r in recipients if r in told['failed'] - told['sent']] or None

    @classmethod
    def was_recently_sent(cls, notification_type: str, resource_type: str, resource_id: str, hours: int = 24) -> bool:
        """Check if this notification was already sent recently (for deduplication)"""
        from datetime import timedelta
        from services.scheduler_leader import cluster_utc_now
        # The writers date sent_at on the same clock (log_clock), whichever node sent
        cutoff = cluster_utc_now() - timedelta(hours=hours)
        existing = cls.query.filter(
            cls.type == notification_type,
            cls.resource_type == resource_type,
            cls.resource_id == resource_id,
            cls.status == 'sent',
            cls.sent_at >= cutoff
        ).first()
        return existing is not None
