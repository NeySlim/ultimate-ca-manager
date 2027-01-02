"""ACME Client Account model (RFC 8555).

Replaces the legacy `acme.client.{staging,production}.account_*` SystemConfig
keys. Each row binds an ACME directory URL to its registration credentials,
making it impossible for label/URL to drift apart.
"""
from datetime import datetime
from models import db
from utils.datetime_utils import utc_isoformat


class AcmeClientAccount(db.Model):
    __tablename__ = 'acme_client_accounts'
    # Unique since migration 124: several accounts may share a directory URL,
    # the label is what tells them apart. A deleted id is never handed out again (208).
    __table_args__ = (db.Index('uq_acme_client_accounts_label', 'label', unique=True),
                      {'sqlite_autoincrement': True})

    # Defaults for per-CA timing (slow authorities need longer polls).
    DEFAULT_ORDER_POLL_TIMEOUT_SEC = 180
    DEFAULT_ORDER_POLL_INTERVAL_SEC = 3
    DEFAULT_HTTP_TIMEOUT_SEC = 60

    id = db.Column(db.Integer, primary_key=True)
    # Several accounts may share the same directory_url (#276): the row id is
    # the account identity, the URL is a plain indexed column.
    directory_url = db.Column(db.String(500), nullable=False, index=True)
    label = db.Column(db.String(100), nullable=False)  # "Let's Encrypt Production", etc.
    email = db.Column(db.String(255), nullable=False)
    account_url = db.Column(db.String(500), nullable=True)  # populated after registration
    account_key = db.Column(db.Text, nullable=True)  # PEM, encrypted at rest (ENC:...)
    account_key_algorithm = db.Column(db.String(20), nullable=False, default='ES256')  # RS256/ES256/ES384/ML-DSA-*
    # Key change under way (services/acme/account_key_change.py): the key that takes over once the CA
    # accepts it, stored like account_key, when it was last asked for, and when the CA first refused it
    next_account_key = db.Column(db.Text, nullable=True)
    key_change_at = db.Column(db.DateTime, nullable=True)
    key_change_refused_at = db.Column(db.DateTime, nullable=True)
    eab_kid = db.Column(db.String(255), nullable=True)
    _eab_hmac_key = db.Column('eab_hmac_key', db.Text, nullable=True)
    is_default = db.Column(db.Boolean, default=False, nullable=False)
    # Optional dedicated ACME proxy path: /acme/proxy/<proxy_slug>/directory
    proxy_slug = db.Column(db.String(63), unique=True, nullable=True, index=True)
    proxy_enabled = db.Column(db.Boolean, default=False, nullable=False)
    order_poll_timeout_sec = db.Column(
        db.Integer, nullable=False, default=DEFAULT_ORDER_POLL_TIMEOUT_SEC,
    )
    order_poll_interval_sec = db.Column(
        db.Integer, nullable=False, default=DEFAULT_ORDER_POLL_INTERVAL_SEC,
    )
    http_timeout_sec = db.Column(
        db.Integer, nullable=False, default=DEFAULT_HTTP_TIMEOUT_SEC,
    )
    # RFC 8555 §7.4.2 — match alternate chain by root subject CN (e.g. ISRG Root X1).
    preferred_chain = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    LE_STAGING_URL = "https://acme-staging-v02.api.letsencrypt.org/directory"
    LE_PRODUCTION_URL = "https://acme-v02.api.letsencrypt.org/directory"

    @property
    def eab_hmac_key(self):
        """EAB HMAC secret, transparently decrypted on read.

        ``decrypt_text`` passes through legacy plaintext rows so existing
        installations remain readable until migration 061 rewrites them.
        """
        if not self._eab_hmac_key:
            return self._eab_hmac_key
        from security.encryption import decrypt_text
        return decrypt_text(self._eab_hmac_key)

    @eab_hmac_key.setter
    def eab_hmac_key(self, value):
        if not value:
            self._eab_hmac_key = value
            return
        from security.encryption import encrypt_text, key_encryption
        self._eab_hmac_key = (
            value if key_encryption.is_string_encrypted(value)
            else encrypt_text(value)
        )

    def is_registered(self) -> bool:
        return bool(self.account_url and self.account_key)

    @classmethod
    def environment_of(cls, directory_url) -> str:
        """'staging'/'production' for the exact Let's Encrypt URLs, 'custom' for any other CA."""
        if directory_url == cls.LE_STAGING_URL:
            return 'staging'
        if directory_url == cls.LE_PRODUCTION_URL:
            return 'production'
        return 'custom'

    def derived_environment(self) -> str:
        """Derive 'staging'/'production'/'custom' from directory_url for UI compat."""
        return self.environment_of(self.directory_url)

    def get_order_poll_timeout_sec(self) -> int:
        val = self.order_poll_timeout_sec
        return val if val is not None else self.DEFAULT_ORDER_POLL_TIMEOUT_SEC

    def get_order_poll_interval_sec(self) -> int:
        val = self.order_poll_interval_sec
        return val if val is not None else self.DEFAULT_ORDER_POLL_INTERVAL_SEC

    def get_http_timeout_sec(self) -> int:
        val = self.http_timeout_sec
        return val if val is not None else self.DEFAULT_HTTP_TIMEOUT_SEC

    def held_key_algorithm(self):
        """Algorithm of the account key already held, None while there is no key."""
        return self._algorithm_of(self.account_key, self.account_key_algorithm)

    def next_key_algorithm(self):
        """Algorithm of the key a change under way brings, None without one."""
        return self._algorithm_of(self.next_account_key, 'unknown')

    def holds_a_key_at_the_ca(self) -> bool:
        """Registered, with a key this installation can read."""
        return bool(self.account_url) and self._algorithm_of(self.account_key, None) is not None

    def forget_registration(self):
        """Drop the keys and the account URL: the next registration starts anew."""
        self.account_url = self.account_key = self.next_account_key = self.key_change_at = None

    @staticmethod
    def _algorithm_of(stored, unread):
        if not stored:
            return None
        from cryptography.hazmat.primitives import serialization
        from security.encryption import decrypt_text
        from utils.acme_jwk import jws_alg_for_key
        try:
            key = serialization.load_pem_private_key(decrypt_text(stored).encode(), password=None)
        except Exception:
            return unread
        return jws_alg_for_key(key) or unread

    def to_dict(self, include_secrets: bool = False) -> dict:
        d = {
            'id': self.id,
            'directory_url': self.directory_url,
            'label': self.label,
            'email': self.email,
            'account_url': self.account_url,
            'account_key_algorithm': self.held_key_algorithm() or self.account_key_algorithm,
            'key_change_pending': self.next_key_algorithm(),
            'eab_kid': self.eab_kid,
            'is_default': self.is_default,
            'proxy_slug': self.proxy_slug,
            'proxy_enabled': bool(self.proxy_enabled),
            'is_registered': self.is_registered(),
            'environment': self.derived_environment(),
            'order_poll_timeout_sec': self.get_order_poll_timeout_sec(),
            'order_poll_interval_sec': self.get_order_poll_interval_sec(),
            'http_timeout_sec': self.get_http_timeout_sec(),
            'preferred_chain': self.preferred_chain,
            'created_at': utc_isoformat(self.created_at),
            'updated_at': utc_isoformat(self.updated_at),
            'eab_hmac_key_set': bool(self.eab_hmac_key),
            'account_key_set': bool(self.account_key),
        }
        if include_secrets:
            d['account_key'] = self.account_key
            d['eab_hmac_key'] = self.eab_hmac_key
        return d