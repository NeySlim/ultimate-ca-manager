"""
ACME Protocol Models (RFC 8555)
Automatic Certificate Management Environment
"""
from datetime import datetime, timedelta, timezone
from . import db
import ipaddress
import logging
import re
import secrets
import json
from utils.datetime_utils import utc_now, utc_isoformat

logger = logging.getLogger(__name__)


class AcmeAccount(db.Model):
    """ACME Account - RFC 8555 Section 7.1.2"""
    __tablename__ = 'acme_accounts'
    
    id = db.Column(db.Integer, primary_key=True)
    account_id = db.Column(db.String(64), unique=True, nullable=False, index=True, default=lambda: secrets.token_urlsafe(32))
    jwk = db.Column(db.Text, nullable=False)  # JSON Web Key (public key)
    jwk_thumbprint = db.Column(db.String(128), unique=True, nullable=False, index=True)
    contact = db.Column(db.Text)  # JSON array of contact URIs (mailto:)
    status = db.Column(db.String(20), default='valid', nullable=False)  # valid, deactivated, revoked
    terms_of_service_agreed = db.Column(db.Boolean, default=False)
    external_account_binding = db.Column(db.Text)  # EAB for external account binding
    # Set at creation by /acme/device/new-account, never changed: such an account orders
    # permanent-identifier only, any other account never does (device attestation)
    device_attestation = db.Column(db.Boolean, default=False, server_default=db.false(), nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now)
    
    # Relationships
    orders = db.relationship('AcmeOrder', back_populates='account', lazy='dynamic', cascade='all, delete-orphan')
    
    @property
    def contact_list(self):
        """Parse contact JSON to list.

        Admin-created accounts used to store the bare e-mail instead of the
        RFC 8555 JSON array; treat any non-JSON value as that legacy format
        so those accounts keep showing their address.
        """
        if not self.contact:
            return []
        try:
            parsed = json.loads(self.contact)
        except Exception:
            return [f'mailto:{self.contact}']
        if isinstance(parsed, list):
            return parsed
        # json.loads accepts bare scalars; a legacy plain e-mail is not a list
        return [f'mailto:{self.contact}']
    
    def to_dict(self):
        """Convert to ACME account object"""
        return {
            'status': self.status,
            'contact': self.contact_list,
            'termsOfServiceAgreed': self.terms_of_service_agreed,
            'orders': f'/acme/acct/{self.account_id}/orders',
            'createdAt': utc_isoformat(self.created_at)
        }
    
    def __repr__(self):
        return f'<AcmeAccount {self.account_id}>'


class AcmeOrder(db.Model):
    """ACME Order - RFC 8555 Section 7.1.3"""
    __tablename__ = 'acme_orders'
    # The dashboard queue lists the orders that failed recently (migration 139); a certificate's
    # orders are found by certificate_id (upgrade step 157, the ACME routes, revocation)
    __table_args__ = (db.Index('ix_acme_orders_status_created_at', 'status', 'created_at'),
                      db.Index('ix_acme_orders_certificate_id', 'certificate_id'))
    
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.String(64), unique=True, nullable=False, index=True, default=lambda: secrets.token_urlsafe(32))
    account_id = db.Column(db.String(64), db.ForeignKey('acme_accounts.account_id'), nullable=False)
    status = db.Column(db.String(20), default='pending', nullable=False)
    # Status: pending → ready → processing → valid/invalid
    
    identifiers = db.Column(db.Text, nullable=False)  # JSON array of identifier objects
    not_before = db.Column(db.DateTime)  # Requested validity start
    not_after = db.Column(db.DateTime)   # Requested validity end
    replaces = db.Column(db.String(255), index=True)  # RFC 9773 replacement CertID
    profile = db.Column(db.String(64))  # ACME Profiles Extension: selected profile name
    
    error = db.Column(db.Text)  # JSON error object if status=invalid
    csr = db.Column(db.Text)  # Certificate Signing Request (PEM)
    
    # Certificate reference when issued
    certificate_id = db.Column(db.Integer, db.ForeignKey('certificates.id'))
    certificate_url = db.Column(db.String(512))  # URL to download certificate
    # The one order this certificate exempted from approval as its renewal (#514), or the deleted
    # order that closed its exemption
    renewal_exempted_order = db.Column(db.String(64))
    
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    expires = db.Column(db.DateTime, default=lambda: utc_now() + timedelta(days=7), nullable=False)
    
    @property
    def device_identifier(self):
        """The permanent-identifier of a device attestation order, None for any other order."""
        return next((i.get('value') for i in self.identifiers_list
                     if isinstance(i, dict) and i.get('type') == 'permanent-identifier'), None)

    # Relationships
    account = db.relationship('AcmeAccount', back_populates='orders')
    authorizations = db.relationship('AcmeAuthorization', back_populates='order', lazy='dynamic', cascade='all, delete-orphan')
    certificate = db.relationship('Certificate', foreign_keys=[certificate_id])
    
    @property
    def identifiers_list(self):
        """Parse identifiers JSON to list"""
        if not self.identifiers:
            return []
        try:
            return json.loads(self.identifiers)
        except Exception:
            return []
    
    def set_identifiers_list(self, identifiers):
        """Set identifiers from array"""
        self.identifiers = json.dumps(identifiers)
    
    @property
    def authorization_urls(self):
        """Get list of authorization URLs"""
        return [f'/acme/authz/{authz.authz_id}' for authz in self.authorizations]
    
    def to_dict(self):
        """Convert to ACME order object"""
        result = {
            'status': self.status,
            'identifiers': self.identifiers_list,
            'authorizations': self.authorization_urls,
            'finalize': f'/acme/order/{self.order_id}/finalize',
            'expires': utc_isoformat(self.expires)
        }
        
        if self.not_before:
            result['notBefore'] = self.not_before.isoformat() + 'Z'
        if self.not_after:
            result['notAfter'] = self.not_after.isoformat() + 'Z'
        if self.error:
            result['error'] = json.loads(self.error) if isinstance(self.error, str) else self.error
        if self.certificate_url:
            result['certificate'] = self.certificate_url
            
        return result
    
    def __repr__(self):
        return f'<AcmeOrder {self.order_id} status={self.status}>'


class AcmeAuthorization(db.Model):
    """ACME Authorization - RFC 8555 Section 7.1.4"""
    __tablename__ = 'acme_authorizations'
    
    id = db.Column(db.Integer, primary_key=True)
    authorization_id = db.Column(db.String(64), unique=True, nullable=False, index=True, default=lambda: secrets.token_urlsafe(32))
    # Indexed: the order purge finds an order's authorizations by it (migration 171)
    order_id = db.Column(db.String(64), db.ForeignKey('acme_orders.order_id'), nullable=True, index=True)
    account_id = db.Column(db.String(64), db.ForeignKey('acme_accounts.account_id'), nullable=True)
    
    identifier = db.Column(db.Text, nullable=False)  # JSON of {"type": "dns", "value": "example.com"}
    
    status = db.Column(db.String(20), default='pending', nullable=False)
    # Status: pending → valid/invalid/deactivated/expired/revoked
    
    expires = db.Column(db.DateTime, default=lambda: utc_now() + timedelta(days=7), nullable=False)
    wildcard = db.Column(db.Boolean, default=False)
    # What a verified device attestation leaves: the SHA-256 of the attested key's
    # SubjectPublicKeyInfo and the statement format, never the statement (draft §7.2)
    attested_key_sha256 = db.Column(db.String(64))
    attestation_format = db.Column(db.String(20))
    
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    
    # Relationships
    order = db.relationship('AcmeOrder', back_populates='authorizations')
    challenges = db.relationship('AcmeChallenge', back_populates='authorization', lazy='dynamic', cascade='all, delete-orphan')

    @classmethod
    def proven(cls):
        """SQL: a challenge proved this authorization. An auto-approved one lists none, or up to 3.0 every
        type its name allows, dated valid no later than their creation. A copy of a proof made before 3.15
        is dated so too, but lists only what the client answered: a wildcard, dns-01 either way, stays in doubt."""
        def valid(*kinds):
            return cls.challenges.any(db.and_(AcmeChallenge.status == 'valid', *(
                AcmeChallenge.type == kind for kind in kinds)))
        every_type = db.and_(valid('dns-01'), db.or_(cls.wildcard.is_(True),
                                                     db.and_(valid('http-01'), valid('tls-alpn-01'))))
        return db.or_(cls.challenges.any(db.and_(AcmeChallenge.status == 'valid',
                                                 AcmeChallenge.validated > AcmeChallenge.created_at)),
                      db.and_(valid(), db.not_(every_type)))

    @property
    def identifier_obj(self):
        """Return identifier as a dict: {'type': 'dns', 'value': 'example.com'}."""
        if isinstance(self.identifier, dict):
            return self.identifier
        try:
            return json.loads(self.identifier or '{}')
        except (TypeError, ValueError):
            return {}

    @property
    def identifier_value(self):
        """Return the ACME identifier value (domain) for audit/logging code."""
        return self.identifier_obj.get('value', '')

    @property
    def identifier_type(self):
        """Return the ACME identifier type (usually 'dns')."""
        return self.identifier_obj.get('type', '')
    
    def to_dict(self):
        """Convert to ACME authorization object"""
        identifier_obj = self.identifier_obj
        
        result = {
            'identifier': identifier_obj,
            'status': self.status,
            'expires': utc_isoformat(self.expires),
            'challenges': [challenge.to_dict() for challenge in self.challenges]
        }
        
        if self.wildcard:
            result['wildcard'] = True
            
        return result
    
    def __repr__(self):
        return f'<AcmeAuthorization {self.authorization_id} status={self.status}>'


class AcmeChallenge(db.Model):
    """ACME Challenge - RFC 8555 Section 7.1.5"""
    __tablename__ = 'acme_challenges'
    
    id = db.Column(db.Integer, primary_key=True)
    challenge_id = db.Column(db.String(64), unique=True, nullable=False, index=True, default=lambda: secrets.token_urlsafe(32))
    # Indexed: the order purge finds an authorization's challenges by it (migration 171)
    authorization_id = db.Column(db.String(64), db.ForeignKey('acme_authorizations.authorization_id'), nullable=False, index=True)
    
    type = db.Column(db.String(20), nullable=False)  # http-01, dns-01, tls-alpn-01, device-attest-01
    status = db.Column(db.String(20), default='pending', nullable=False)
    # Status: pending → processing → valid/invalid
    
    token = db.Column(db.String(64), nullable=False, default=lambda: secrets.token_urlsafe(32))
    url = db.Column(db.String(512))  # Challenge URL
    
    validated = db.Column(db.DateTime)
    error = db.Column(db.Text)  # JSON error object
    
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    
    # Relationships
    authorization = db.relationship('AcmeAuthorization', back_populates='challenges')

    def mark_validated(self):
        """The client proved it now: dated after its creation, which another node's clock may have written."""
        self.status = 'valid'
        self.validated = max(utc_now(), self.created_at + timedelta(microseconds=1))
    
    def to_dict(self):
        """Convert to ACME challenge object"""
        result = {
            'type': self.type,
            'status': self.status,
            'url': self.url or f'/acme/chall/{self.challenge_id}',
            'token': self.token
        }
        
        if self.validated:
            result['validated'] = self.validated.isoformat() + 'Z'
        if self.error:
            result['error'] = json.loads(self.error) if isinstance(self.error, str) else self.error
            
        return result
    
    def __repr__(self):
        return f'<AcmeChallenge {self.type} status={self.status}>'


class AcmeNonce(db.Model):
    """ACME Nonce - Anti-replay protection (RFC 8555 Section 6.5)"""
    __tablename__ = 'acme_nonces'
    
    id = db.Column(db.Integer, primary_key=True)
    token = db.Column(db.String(64), unique=True, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    used = db.Column(db.Boolean, default=False)
    used_at = db.Column(db.DateTime)
    
    # Index for cleanup
    __table_args__ = (
        db.Index('idx_nonce_expires', 'expires_at'),
    )
    
    @staticmethod
    def cleanup_expired():
        """Remove expired nonces"""
        expired = AcmeNonce.query.filter(AcmeNonce.expires_at < utc_now()).delete()
        db.session.commit()
        return expired
    
    def __repr__(self):
        return f'<AcmeNonce {self.token[:16]}...>'


# =============================================================================
# ACME Client Models (UCM as ACME client towards Let's Encrypt)
# =============================================================================

class DnsProvider(db.Model):
    """DNS Provider for automated DNS-01 challenge validation"""
    __tablename__ = 'dns_providers'
    # Unique since migration 124: a restore tells providers apart by name.
    __table_args__ = (db.Index('uq_dns_providers_name', 'name', unique=True),)
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    provider_type = db.Column(db.String(50), nullable=False)  # ovh, cloudflare, hetzner, manual, etc.
    # Encrypted-at-rest JSON with the provider API keys/tokens (domain-control
    # credentials). Stored via the ``credentials`` property below, which mirrors
    # the EAB HMAC key pattern (utils.encryption Fernet). DB column name is kept
    # as ``credentials`` so no schema migration is needed; migration 052 encrypts
    # any pre-existing plaintext rows.
    _credentials = db.Column('credentials', db.Text)
    # Never read: domains map to providers in acme_domains. Kept for older databases.
    zones = db.Column(db.Text)
    is_default = db.Column(db.Boolean, default=False)
    enabled = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now)

    # Relationships
    client_orders = db.relationship('AcmeClientOrder', back_populates='dns_provider', lazy='dynamic')

    @property
    def credentials(self):
        """Decrypted JSON credentials string (transparently reads legacy plaintext)."""
        if not self._credentials:
            return self._credentials
        try:
            from utils.encryption import decrypt_if_needed
            return decrypt_if_needed(self._credentials)
        except Exception:
            return self._credentials

    @credentials.setter
    def credentials(self, value):
        if value:
            from utils.encryption import encrypt_if_needed
            self._credentials = encrypt_if_needed(value)
        else:
            self._credentials = None

    def to_dict(self, include_credentials=False):
        """Convert to dictionary for API responses"""
        result = {
            'id': self.id,
            'name': self.name,
            'provider_type': self.provider_type,
            'is_default': self.is_default,
            'enabled': self.enabled,
            'created_at': utc_isoformat(self.created_at),
            'updated_at': utc_isoformat(self.updated_at),
        }
        if include_credentials and self.credentials:
            # Only return credential keys, not values (for UI display)
            try:
                creds = json.loads(self.credentials)
                result['credential_keys'] = list(creds.keys())
            except Exception:
                result['credential_keys'] = []
        return result
    
    def __repr__(self):
        return f'<DnsProvider {self.name} ({self.provider_type})>'


class AcmeClientOrder(db.Model):
    """ACME Client Order - Orders initiated BY UCM to external ACME (Let's Encrypt)"""
    __tablename__ = 'acme_client_orders'

    # From this many failed scheduled renewals on, one attempt a day
    RENEWAL_FAILURES_BEFORE_DAILY = 5
    # The problem type that names the CSR itself (RFC 8555 §6.7)
    BAD_CSR = 'urn:ietf:params:acme:error:badCSR'
    SAME_REQUEST_AFTER = timedelta(days=1)
    
    id = db.Column(db.Integer, primary_key=True)
    
    # Domain(s) to request certificate for
    domains = db.Column(db.Text, nullable=False)  # JSON array of domains
    
    # Challenge configuration
    challenge_type = db.Column(db.String(20), nullable=False, default='dns-01')  # http-01, dns-01, tls-alpn-01
    environment = db.Column(db.String(20), nullable=False, default='staging')  # staging, production, custom (derived from the account URL)
    # Set at order creation from the request or acme.client.key_type; NULL when the key is not generated.
    key_type = db.Column(db.String(20))
    key_source = db.Column(db.String(20), default='generate', nullable=False)  # generate, reuse, csr
    csr_pem = db.Column(db.Text)  # PEM CSR when key_source=csr
    source_certificate_id = db.Column(db.Integer, db.ForeignKey('certificates.id'))  # reuse key from this cert
    
    # Order status
    status = db.Column(db.String(20), default='pending', nullable=False)
    # Status: pending → processing → validating → valid → issued / invalid / expired
    
    # Let's Encrypt references
    order_url = db.Column(db.String(500))  # LE order URL
    account_url = db.Column(db.String(500))  # LE account URL
    finalize_url = db.Column(db.String(500))  # LE finalize URL
    certificate_url = db.Column(db.String(500))  # LE certificate download URL
    
    # Challenge data (for display and verification)
    challenges_data = db.Column(db.Text)  # JSON with challenge tokens, values, etc.
    
    # DNS Provider for DNS-01 challenges
    dns_provider_id = db.Column(db.Integer, db.ForeignKey('dns_providers.id'))
    
    # External ACME CA account that issued/will renew this order. Links to
    # acme_client_accounts (the external CA: Let's Encrypt, Actalis, ZeroSSL...).
    # Distinct from `account_id` below, which is the *local* proxy AcmeAccount.
    # Nullable for legacy rows pre-migration 047 — resolution then falls back to
    # the environment/default account.
    acme_client_account_id = db.Column(
        db.Integer, db.ForeignKey('acme_client_accounts.id'), nullable=True, index=True
    )
    
    # Resulting certificate (after issuance); indexed for the work queue (migration 139)
    certificate_id = db.Column(db.Integer, db.ForeignKey('certificates.id'), index=True)
    
    # Auto-renewal settings
    renewal_enabled = db.Column(db.Boolean, default=True)
    last_renewal_at = db.Column(db.DateTime)
    renewal_failures = db.Column(db.Integer, default=0)
    
    # Error tracking
    error_message = db.Column(db.Text)
    last_error_at = db.Column(db.DateTime)

    # Key sent in a finalize request, kept until its certificate is imported (``pending_key``)
    _pending_key = db.Column('pending_key', db.Text)
    # PEM of the CSR last sent in a finalize request, and the CA's refusal of that request (step 225)
    sent_csr = db.Column(db.Text)
    _finalize_problem = db.Column('finalize_problem', db.Text)  # JSON, through ``finalize_problem``
    # Lease of the renewal or finalization running on this order (services/acme/order_lease.py)
    renewal_claimed_at = db.Column(db.DateTime)
    # JSON list of replaced certificates whose revocation the CA has not confirmed yet
    upstream_revocations = db.Column(db.Text)
    # JSON list of {certificate_id, serial, fingerprint} a renewal moved off into a new row:
    # still this account's. Matched by serial and SHA-256 fingerprint, the id is informative
    replaced_certificates = db.Column(db.Text)
    # On the order a renewal opens: the order it renews
    renewal_of_order_id = db.Column(
        db.Integer, db.ForeignKey('acme_client_orders.id', ondelete='SET NULL'), nullable=True, index=True)
    
    # Proxy order fields
    is_proxy_order = db.Column(db.Boolean, default=False)
    dns_records_created = db.Column(db.Text)  # JSON array of record IDs
    client_jwk_thumbprint = db.Column(db.String(64))
    upstream_order_url = db.Column(db.Text)
    upstream_authz_urls = db.Column(db.Text)  # JSON array of authorization URLs
    # Upstream authz URLs this order's client deactivated (RFC 8555 §7.5.2), JSON array
    deactivated_authz_urls = db.Column(db.Text)
    # Link to local AcmeAccount (the proxy client account that initiated this order).
    # Nullable for direct (non-proxy) client orders or legacy rows pre-migration 021.
    account_id = db.Column(db.String(64), db.ForeignKey('acme_accounts.account_id'),
                           nullable=True, index=True)
    
    # Timestamps
    expires_at = db.Column(db.DateTime)  # Order expiration
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now)
    
    # Relationships
    dns_provider = db.relationship('DnsProvider', back_populates='client_orders')
    certificate = db.relationship('Certificate', foreign_keys=[certificate_id])
    account = db.relationship('AcmeAccount', foreign_keys=[account_id])
    # SQLite does not honour the link's ondelete: the ORM deletes them with the order
    proxy_links = db.relationship('AcmeProxyChallengeLink', cascade='all, delete-orphan')
    acme_client_account = db.relationship(
        'AcmeClientAccount', foreign_keys=[acme_client_account_id]
    )
    
    @property
    def pending_key(self):
        """PEM private key awaiting its certificate; None when there is none.
        Stored like ``Certificate.prv``, under the master key when it is enabled."""
        if not self._pending_key:
            return None
        from utils.key_codec import load_pem_bytes
        try:
            return load_pem_bytes(self._pending_key, context=f'ACME order {self.id}').decode()
        except ValueError as exc:  # under another master key, or damaged: no usable key
            logger.warning("Pending key of ACME order %s not readable: %s", self.id, exc)
            return None

    @pending_key.setter
    def pending_key(self, value):
        if value:
            from utils.key_codec import store_pem_bytes
            self._pending_key = store_pem_bytes(value.encode())
        else:
            self._pending_key = None

    @property
    def holds_sent_key(self) -> bool:
        """A key sent to the CA, which may have certified it: this row is the only place it is kept."""
        return bool(self._pending_key) and not self.csr_refused

    @property
    def awaits_certificate(self) -> bool:
        """A request was sent and not refused: the CA may have issued, even for a key held elsewhere (the
        certificate it is reused from, an external CSR)."""
        return (self.status != 'issued' and bool(self._pending_key or self.sent_csr)) and not self.csr_refused

    def renewed_since(self, parent) -> bool:
        """Whether ``parent``, the order this one was opened to renew, was renewed by another one since."""
        return parent is not None and parent.last_renewal_at is not None and self.created_at < parent.last_renewal_at

    @property
    def finalize_problem(self):
        """The CA's refusal of the last finalize request, None without one:
        ``{type, detail, status, key_type, csr_refused, at}``."""
        try:
            problem = json.loads(self._finalize_problem) if self._finalize_problem else None
        except ValueError:
            return None
        return problem if isinstance(problem, dict) else None

    @finalize_problem.setter
    def finalize_problem(self, value):
        self._finalize_problem = json.dumps(value) if value else None

    @property
    def csr_refused(self) -> bool:
        """The CA refused the CSR for certain, and no other key was sent since: a key held here that is
        not that CSR's was sent by a node that does not read refusals, or came with an archive."""
        if not (self.finalize_problem or {}).get('csr_refused'):
            return False
        from utils.acme_csr import csr_carries_key
        return not self._pending_key or csr_carries_key(self.sent_csr, self.pending_key)

    @property
    def refusal_may_pass(self) -> bool:
        """The refusal may have another cause than the key (malformed, badPublicKey): the same request
        may be sent again. badCSR names the CSR: only another key is."""
        return self.csr_refused and self.finalize_problem.get('type') != self.BAD_CSR

    def may_send_again(self, asked: bool) -> bool:
        """Whether a refused request goes to the CA again: when a user asks, else a day after the refusal."""
        if not self.refusal_may_pass:
            return False
        if asked:
            return True
        try:
            refused_at = datetime.fromisoformat(self.finalize_problem['at'].rstrip('Z'))
        except (KeyError, ValueError, AttributeError):
            return True
        return utc_now() - refused_at >= self.SAME_REQUEST_AFTER

    @property
    def can_change_key(self) -> bool:
        """Another key may be chosen here: not on the order a renewal opened, driven by the order it
        renews, nor on one the CA made invalid."""
        return (self.status not in ('invalid', 'expired') and not self.is_proxy_order
                and self.renewal_of_order_id is None and self.csr_refused)

    @property
    def can_send_again(self) -> bool:
        """The same request may be sent again here, by the user who judges the key is not the reason."""
        return self.can_change_key and self.refusal_may_pass

    def csr_for_api(self):
        """``{pem, key_type}`` of the CSR sent to the CA, or provided for the order; None without one."""
        from utils.acme_csr import csr_view
        return csr_view(self.sent_csr or self.csr_pem)

    @staticmethod
    def parse_upstream_revocations(text):
        try:
            entries = json.loads(text) if text else []
        except ValueError:
            return []
        return entries if isinstance(entries, list) else []

    @property
    def upstream_revocations_list(self):
        return self.parse_upstream_revocations(self.upstream_revocations)

    @upstream_revocations_list.setter
    def upstream_revocations_list(self, entries):
        self.upstream_revocations = json.dumps(entries) if entries else None

    @staticmethod
    def _fingerprint(certificate) -> str:
        return (getattr(certificate, 'thumbprint_sha256', '') or '').replace(':', '').lower()

    def _replaced_entries(self) -> list:
        try:
            entries = json.loads(self.replaced_certificates) if self.replaced_certificates else []
        except ValueError:
            return []
        return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []

    def names_replaced(self, certificate) -> bool:
        """Whether a renewal of this order moved off ``certificate``.

        Serial and fingerprint survive a restore elsewhere; an entry without a
        fingerprint (written before 2.253) falls back on the row number.
        """
        fingerprint = self._fingerprint(certificate)
        for entry in self._replaced_entries():
            if entry.get('serial') != certificate.serial_number:
                continue
            if entry.get('fingerprint') and fingerprint:
                if entry['fingerprint'] == fingerprint:
                    return True
            elif entry.get('certificate_id') == certificate.id:
                return True
        return False

    def add_replaced(self, certificate) -> None:
        if certificate is None or self.names_replaced(certificate):
            return
        entries = self._replaced_entries()
        entries.append({'certificate_id': certificate.id, 'serial': certificate.serial_number,
                        'fingerprint': self._fingerprint(certificate) or None})
        self.replaced_certificates = json.dumps(entries)

    @property
    def domains_list(self):
        """Parse domains JSON to list"""
        if not self.domains:
            return []
        try:
            return json.loads(self.domains)
        except Exception:
            return []
    
    def set_domains_list(self, domains):
        """Set domains from array"""
        self.domains = json.dumps(domains)
    
    @property
    def challenges_dict(self):
        """Parse challenges JSON to dict"""
        if not self.challenges_data:
            return {}
        try:
            return json.loads(self.challenges_data)
        except Exception:
            return {}
    
    def set_challenges_dict(self, challenges):
        """Set challenges from dict"""
        self.challenges_data = json.dumps(challenges)

    # Proxy challenge states written with the server's naive local time before they were UTC
    _LOCAL_TIME_STATES = ('submitted_at', 'abandoned_at', 'failed_at')

    def challenges_for_api(self):
        """challenges_dict with each proxy challenge state's time in UTC, ending in Z."""
        from utils.datetime_utils import utc_iso_text
        challenges = self.challenges_dict
        for state in challenges.values() if isinstance(challenges, dict) else ():
            if not isinstance(state, dict):
                continue
            for key in ('started_at',) + self._LOCAL_TIME_STATES:
                value = state.get(key)
                if not isinstance(value, str):
                    continue
                try:
                    moment = datetime.fromisoformat(value.replace('Z', '+00:00'))
                except ValueError:
                    continue
                if moment.tzinfo is None and key in self._LOCAL_TIME_STATES:
                    state[key] = utc_isoformat(moment.astimezone(timezone.utc))
                else:
                    state[key] = utc_iso_text(value)
        return challenges

    @property
    def deactivated_authz_list(self):
        """Upstream authz URLs deactivated by this order's client."""
        try:
            urls = json.loads(self.deactivated_authz_urls or '[]')
        except (TypeError, ValueError):
            return []
        return [url for url in urls if isinstance(url, str)] if isinstance(urls, list) else []

    def mark_authz_deactivated(self, authz_url):
        urls = self.deactivated_authz_list
        if authz_url not in urls:
            self.deactivated_authz_urls = json.dumps(urls + [authz_url])
    
    @property
    def renewal_retry_daily(self):
        """True once failed scheduled renewals have slowed to one attempt a day."""
        return (self.renewal_failures or 0) >= self.RENEWAL_FAILURES_BEFORE_DAILY

    @property
    def primary_domain(self):
        """Get the primary (first) domain"""
        domains = self.domains_list
        return domains[0] if domains else None
    
    @property
    def is_wildcard(self):
        """Check if order includes wildcard domains"""
        return any(d.startswith('*.') for d in self.domains_list)

    def _generates_key(self):
        """False when the key comes from an external CSR or a stored certificate."""
        source = (self.key_source or 'generate').lower()
        return source == 'generate' or (source == 'reuse' and not self.source_certificate_id)

    def to_dict(self):
        """Convert to dictionary for API responses"""
        # Resolve linked local AcmeAccount info (proxy orders only).
        # Falls back gracefully when no account is linked or relationship not loaded.
        account_email = None
        account_short_id = None
        try:
            if self.account is not None:
                account_email = (self.account.contact_list or [None])[0]
                if account_email and account_email.startswith('mailto:'):
                    account_email = account_email[len('mailto:'):]
                account_short_id = (self.account_id or '')[:12]
        except Exception:
            pass
        ca_account_label = None
        try:
            if self.acme_client_account is not None:
                ca_account_label = self.acme_client_account.label
        except Exception:
            pass
        problem = self.finalize_problem
        return {
            'id': self.id,
            'domains': self.domains_list,
            'primary_domain': self.primary_domain,
            'challenge_type': self.challenge_type,
            'environment': self.environment,
            'key_type': self.key_type if self._generates_key() else None,
            'key_source': self.key_source or 'generate',
            'has_csr': bool(self.csr_pem),
            'source_certificate_id': self.source_certificate_id,
            'status': self.status,
            'order_url': self.order_url,
            'challenges': self.challenges_for_api(),
            'dns_provider_id': self.dns_provider_id,
            'dns_provider_name': self.dns_provider.name if self.dns_provider else None,
            'certificate_id': self.certificate_id,
            'renewal_enabled': self.renewal_enabled,
            'opened_by_renewal': self.renewal_of_order_id is not None,
            'renewal_failures': self.renewal_failures or 0,
            'renewal_retry_daily': self.renewal_retry_daily,
            'upstream_revocations_owed': len(self.upstream_revocations_list),
            'last_renewal_at': utc_isoformat(self.last_renewal_at),
            'last_error_at': utc_isoformat(self.last_error_at),
            'error_message': self.error_message,
            'finalize_problem': problem and {**problem, 'csr_refused': self.csr_refused},
            'can_change_key': self.can_change_key,
            'can_send_again': self.can_send_again,
            'holds_sent_key': self.holds_sent_key,
            'is_proxy_order': bool(self.is_proxy_order),
            'acme_client_account_id': self.acme_client_account_id,
            'acme_client_account_label': ca_account_label,
            'account_id': self.account_id,
            'account_email': account_email,
            'account_short_id': account_short_id,
            'expires_at': utc_isoformat(self.expires_at),
            'created_at': utc_isoformat(self.created_at),
            'updated_at': utc_isoformat(self.updated_at),
        }
    
    def __repr__(self):
        return f'<AcmeClientOrder {self.primary_domain} status={self.status}>'


class AcmeProxyChallengeLink(db.Model):
    """Which proxy order, identifier and authorization an upstream challenge belongs to,
    per requester: shared by every worker and node, unlike a process cache."""
    __tablename__ = 'acme_proxy_challenge_links'
    # Ids never reused, as step 142 creates the table
    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True)
    # SHA-256 of (challenge URL, requester account, requester thumbprint)
    key_sha256 = db.Column(db.String(64), unique=True, nullable=False)
    order_id = db.Column(db.Integer, db.ForeignKey('acme_client_orders.id', ondelete='CASCADE'),
                         nullable=False, index=True)
    identifier = db.Column(db.String(255))
    authz_url = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False, index=True)


class AcmeDomain(db.Model):
    """ACME Domain - Maps domains to DNS providers and issuing CAs"""
    __tablename__ = 'acme_domains'
    
    id = db.Column(db.Integer, primary_key=True)
    domain = db.Column(db.String(255), unique=True, nullable=False, index=True)
    dns_provider_id = db.Column(db.Integer, db.ForeignKey('dns_providers.id'), nullable=False)
    issuing_ca_id = db.Column(db.Integer, db.ForeignKey('certificate_authorities.id'), nullable=True)
    is_wildcard_allowed = db.Column(db.Boolean, default=True)
    # auto_approve=True makes UCM skip challenge validation for matching
    # identifiers (authorizations are pre-marked valid). Default is False —
    # admins must opt in per domain. See issue #69 / migration 019.
    auto_approve = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now)
    created_by = db.Column(db.String(80))
    
    # Relationships
    dns_provider = db.relationship('DnsProvider', backref=db.backref('domains', lazy='dynamic'))
    issuing_ca = db.relationship('CA', foreign_keys='AcmeDomain.issuing_ca_id')
    
    def to_dict(self):
        """Convert to dictionary for API responses"""
        return {
            'id': self.id,
            'domain': self.domain,
            'dns_provider_id': self.dns_provider_id,
            'dns_provider_name': self.dns_provider.name if self.dns_provider else None,
            'dns_provider_type': self.dns_provider.provider_type if self.dns_provider else None,
            'issuing_ca_id': self.issuing_ca_id,
            'issuing_ca_name': self.issuing_ca.common_name if self.issuing_ca else None,
            'is_wildcard_allowed': self.is_wildcard_allowed,
            'auto_approve': self.auto_approve,
            'created_at': utc_isoformat(self.created_at),
            'updated_at': utc_isoformat(self.updated_at),
            'created_by': self.created_by,
        }
    
    def __repr__(self):
        return f'<AcmeDomain {self.domain} -> {self.dns_provider.name if self.dns_provider else "?"}>'


class AcmeLocalDomain(db.Model):
    """Local ACME Domain - Maps domains to issuing CAs for the local ACME server"""
    __tablename__ = 'acme_local_domains'
    
    id = db.Column(db.Integer, primary_key=True)
    domain = db.Column(db.String(255), unique=True, nullable=False, index=True)
    issuing_ca_id = db.Column(db.Integer, db.ForeignKey('certificate_authorities.id'), nullable=False)
    # See AcmeDomain.auto_approve — same semantics (skip challenges). Opt-in.
    auto_approve = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now)
    created_by = db.Column(db.String(80))
    
    issuing_ca = db.relationship('CA', foreign_keys='AcmeLocalDomain.issuing_ca_id')
    
    def to_dict(self):
        return {
            'id': self.id,
            'domain': self.domain,
            'issuing_ca_id': self.issuing_ca_id,
            'issuing_ca_name': self.issuing_ca.common_name if self.issuing_ca else None,
            'auto_approve': self.auto_approve,
            'created_at': utc_isoformat(self.created_at),
            'updated_at': utc_isoformat(self.updated_at),
            'created_by': self.created_by,
        }
    
    def __repr__(self):
        return f'<AcmeLocalDomain {self.domain} -> CA#{self.issuing_ca_id}>'


class AcmeEabCredential(db.Model):
    """ACME External Account Binding credential (RFC 8555 §7.3.4)

    A pre-shared HMAC credential issued by UCM admins and given to an
    ACME client (cert-manager, certbot, lego...) so it can register an
    account on this server. Single-use by design — once an account has
    been bound to a credential, the credential transitions to ``used``
    and cannot register another account.
    """
    __tablename__ = 'acme_eab_credentials'

    id = db.Column(db.Integer, primary_key=True)
    kid = db.Column(db.String(255), unique=True, nullable=False, index=True)
    # Encrypted at rest via Fernet (utils.encryption). Column name preserved
    # for backwards compatibility — older rows stored plaintext base64 are
    # transparently returned by decrypt_if_needed().
    _hmac_key_b64 = db.Column('hmac_key_b64', db.Text, nullable=False)
    label = db.Column(db.String(255))
    created_by_user_id = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    expires_at = db.Column(db.DateTime)
    used_at = db.Column(db.DateTime)
    used_by_account_id = db.Column(db.String(64))
    revoked_at = db.Column(db.DateTime)
    revoked_by_user_id = db.Column(db.Integer)
    status = db.Column(db.String(20), default='active', nullable=False, index=True)
    notes = db.Column(db.Text, nullable=True)
    # JSON list of domain patterns; NULL = unrestricted, [] = nothing allowed.
    _allowed_domains = db.Column('allowed_domains', db.Text, nullable=True)
    # JSON lists (#491): validation types (dv, ov, iv, ev, none) and ACME profile names,
    # NULL = unrestricted, [] = nothing; quota rules {count, window_seconds, validation_type}.
    _allowed_validation_types = db.Column('allowed_validation_types', db.Text, nullable=True)
    _allowed_profiles = db.Column('allowed_profiles', db.Text, nullable=True)
    _quotas = db.Column('quotas', db.Text, nullable=True)

    # --- Encrypted property accessor ---

    @property
    def hmac_key_b64(self):
        if not self._hmac_key_b64:
            return None
        try:
            from utils.encryption import decrypt_if_needed
            return decrypt_if_needed(self._hmac_key_b64)
        except Exception:
            return self._hmac_key_b64

    @hmac_key_b64.setter
    def hmac_key_b64(self, value):
        if value:
            # Fail-closed: never silently store the HMAC secret in plaintext
            # if encryption is unavailable.
            from utils.encryption import encrypt_if_needed
            self._hmac_key_b64 = encrypt_if_needed(value)
        else:
            self._hmac_key_b64 = None

    @property
    def is_usable(self):
        if self.status != 'active':
            return False
        if self.expires_at and self.expires_at < utc_now():
            return False
        return True

    def to_dict(self, *, include_secret=False):
        data = {
            'id': self.id,
            'kid': self.kid,
            'label': self.label,
            'status': self.status,
            'notes': self.notes,
            'created_at': utc_isoformat(self.created_at),
            'expires_at': utc_isoformat(self.expires_at) if self.expires_at else None,
            'used_at': utc_isoformat(self.used_at) if self.used_at else None,
            'used_by_account_id': self.used_by_account_id,
            'revoked_at': utc_isoformat(self.revoked_at) if self.revoked_at else None,
            'allowed_domains': self.allowed_domains,
            'allowed_validation_types': self.allowed_validation_types,
            'allowed_profiles': self.allowed_profiles,
            'quotas': self.quotas,
        }
        if include_secret:
            data['hmac_key'] = self.hmac_key_b64
        return data

    def __repr__(self):
        return f'<AcmeEabCredential kid={self.kid} status={self.status}>'

    # --- Domain restrictions ---

    MAX_ALLOWED_DOMAINS = 100

    @property
    def allowed_domains(self):
        """Stored patterns, normalized; None when unrestricted (NULL).

        Unparsable or non-list content reads as [] so it blocks everything.
        """
        raw = self._allowed_domains
        if raw is None:
            return None
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return []
        if not isinstance(parsed, list):
            return []
        patterns = []
        for entry in parsed:
            if not isinstance(entry, str):
                continue
            norm = _normalize_domain(entry)
            # A stored '*.' never widens into '*'.
            if norm == '*' and entry.strip() != '*':
                continue
            if norm and norm not in patterns:
                patterns.append(norm)
        return patterns

    @allowed_domains.setter
    def allowed_domains(self, value):
        if value is None:
            self._allowed_domains = None
        elif isinstance(value, (list, tuple)):
            self._allowed_domains = json.dumps(list(value))
        else:
            raise TypeError('allowed_domains must be a list or None')

    @classmethod
    def clean_allowed_domains(cls, raw):
        """Validate and normalize admin input; raises ValueError with a message."""
        if not isinstance(raw, list):
            raise ValueError('allowed_domains must be an array of strings')
        if len(raw) > cls.MAX_ALLOWED_DOMAINS:
            raise ValueError(
                f'allowed_domains accepts at most {cls.MAX_ALLOWED_DOMAINS} patterns')
        patterns = []
        for entry in raw:
            if not isinstance(entry, str):
                raise ValueError('allowed_domains entries must be strings')
            stripped = entry.strip().lower()
            pattern = _normalize_domain(entry)
            if not pattern:
                continue
            # '*.' must not collapse into '*', nor 'x..' into 'x.'.
            if pattern.endswith('.') or (pattern == '*' and stripped != '*'):
                raise ValueError(f'Invalid domain pattern: {entry.strip()}')
            if pattern != '*':
                _check_domain_pattern(pattern, entry.strip())
            if pattern not in patterns:
                patterns.append(pattern)
        return patterns

    # --- Validation type, profile and quota restrictions (#491) ---

    @staticmethod
    def _json_list(raw):
        """The stored list; None for NULL; [] when unreadable, so it blocks everything."""
        if raw is None:
            return None
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return []
        return parsed if isinstance(parsed, list) else []

    @staticmethod
    def _dump_list(value, field):
        if value is None:
            return None
        if isinstance(value, (list, tuple)):
            return json.dumps(list(value))
        raise TypeError(f'{field} must be a list or None')

    @property
    def allowed_validation_types(self):
        kinds = self._json_list(self._allowed_validation_types)
        if kinds is None:
            return None
        return [k for k in dict.fromkeys(str(k).lower() for k in kinds if isinstance(k, str))
                if k in EAB_VALIDATION_TYPES]

    @allowed_validation_types.setter
    def allowed_validation_types(self, value):
        self._allowed_validation_types = self._dump_list(value, 'allowed_validation_types')

    @property
    def allowed_profiles(self):
        names = self._json_list(self._allowed_profiles)
        if names is None:
            return None
        return list(dict.fromkeys(n for n in names if isinstance(n, str) and n))

    @allowed_profiles.setter
    def allowed_profiles(self, value):
        self._allowed_profiles = self._dump_list(value, 'allowed_profiles')

    @property
    def quotas(self):
        """The quota rules; None when unlimited. An unreadable rule reads as a limit of zero."""
        rules = self._json_list(self._quotas)
        if rules is None:
            return None
        if not rules and self._quotas.strip() != '[]':
            return [_NOTHING_ALLOWED]
        out = []
        for rule in rules:
            try:
                out.extend(clean_eab_quotas([rule]))
            except ValueError:
                out.append(_NOTHING_ALLOWED)
        return out

    @quotas.setter
    def quotas(self, value):
        self._quotas = self._dump_list(value, 'quotas')

    def allows_identifier(self, identifier: dict) -> bool:
        """Whether this credential may request ``identifier`` ({type, value})."""
        patterns = self.allowed_domains
        if patterns is None:
            return True
        if '*' in patterns:
            return True
        if not isinstance(identifier, dict) or not isinstance(identifier.get('value'), str):
            return False
        value = _normalize_domain(identifier['value'])
        if not value:
            return False
        if identifier.get('type') == 'ip':
            return any(p == value for p in patterns if not p.startswith('*.'))
        for pattern in patterns:
            if pattern.startswith('*.'):
                if _wildcard_covers(pattern[2:], value):
                    return True
            elif pattern == value:
                return True
        return False


# The validation types an EAB may restrict: those of certificates.validation_type, and 'none'
# for a certificate without a CA/Browser Forum reserved policy
EAB_VALIDATION_TYPES = ('dv', 'ov', 'iv', 'ev', 'none')
EAB_QUOTA_MAX_RULES = 20
EAB_QUOTA_MAX_COUNT = 1_000_000
EAB_QUOTA_MIN_WINDOW = 1
EAB_QUOTA_MAX_WINDOW = 3650 * 86400  # ten years: the quota window's own bound, not a certificate validity
_NOTHING_ALLOWED = {'count': 0, 'window_seconds': EAB_QUOTA_MAX_WINDOW, 'validation_type': None}


def _whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def clean_eab_validation_types(raw):
    """None, or the validated lower-case list; ValueError with a message."""
    if raw is None:
        return None
    if not isinstance(raw, list) or not all(isinstance(k, str) for k in raw):
        raise ValueError('allowed_validation_types must be null or an array of strings')
    kinds = list(dict.fromkeys(k.strip().lower() for k in raw))
    unknown = [k for k in kinds if k not in EAB_VALIDATION_TYPES]
    if unknown:
        raise ValueError(f"Unknown validation type: {', '.join(unknown)} "
                         f"(expected {', '.join(EAB_VALIDATION_TYPES)})")
    return kinds


def clean_eab_profiles(raw):
    """None, or the list of profile names, de-duplicated; ValueError with a message."""
    if raw is None:
        return None
    if not isinstance(raw, list) or not all(isinstance(n, str) for n in raw):
        raise ValueError('allowed_profiles must be null or an array of strings')
    names = list(dict.fromkeys(n.strip() for n in raw if n.strip()))
    if len(names) > 100 or any(len(n) > 255 for n in names):
        raise ValueError('allowed_profiles accepts at most 100 names of 255 characters')
    return names


def clean_eab_quotas(raw):
    """None, or the list of rules {count, window_seconds, validation_type}; ValueError."""
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ValueError('quotas must be null or an array of rules')
    if len(raw) > EAB_QUOTA_MAX_RULES:
        raise ValueError(f'quotas accepts at most {EAB_QUOTA_MAX_RULES} rules')
    rules = []
    for rule in raw:
        if not isinstance(rule, dict):
            raise ValueError('Each quota rule must be an object {count, window_seconds, validation_type}')
        count, window, kind = rule.get('count'), rule.get('window_seconds'), rule.get('validation_type')
        if not _whole(count) or not 1 <= count <= EAB_QUOTA_MAX_COUNT:
            raise ValueError(f'Quota count must be a whole number from 1 to {EAB_QUOTA_MAX_COUNT}')
        if not _whole(window) or not EAB_QUOTA_MIN_WINDOW <= window <= EAB_QUOTA_MAX_WINDOW:
            raise ValueError(f'Quota window_seconds must be a whole number from {EAB_QUOTA_MIN_WINDOW} '
                             f'to {EAB_QUOTA_MAX_WINDOW} (ten years)')
        if kind is not None:
            if not isinstance(kind, str) or kind.strip().lower() not in EAB_VALIDATION_TYPES:
                raise ValueError(f"Unknown quota validation type: {kind} "
                                 f"(expected null or one of {', '.join(EAB_VALIDATION_TYPES)})")
            kind = kind.strip().lower()
        rules.append({'count': count, 'window_seconds': window, 'validation_type': kind})
    return rules


class AcmeEabIssuance(db.Model):
    """One certificate issued, or being issued, under an EAB credential: what its quotas count (#491).

    Keyed on the credential's kid, which a restore keeps and no other credential reuses; a row is
    written under the credential's row lock before signing and removed when the signing fails.
    """
    __tablename__ = 'acme_eab_issuances'
    __table_args__ = (db.Index('ix_acme_eab_issuances_kid_issued_at', 'eab_kid', 'issued_at'),)

    id = db.Column(db.Integer, primary_key=True)
    eab_kid = db.Column(db.String(255), nullable=False)
    order_id = db.Column(db.String(64))
    validation_type = db.Column(db.String(4), nullable=False)
    issued_at = db.Column(db.DateTime, nullable=False)


_LABEL_RE = re.compile(r'^(?!-)[a-z0-9_-]{1,63}(?<!-)$')
_LAST_LABEL_RE = re.compile(r'^(?!-)[a-z0-9-]{1,63}(?<!-)$')


def _normalize_domain(value: str) -> str:
    """Strip, lowercase and drop a single trailing dot (no IDN decoding)."""
    value = value.strip().lower()
    return value[:-1] if value.endswith('.') else value


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def _check_domain_pattern(pattern: str, shown: str) -> None:
    """Raise ValueError unless ``pattern`` is an IP, a hostname or ``*.hostname``."""
    wildcard = pattern.startswith('*.')
    host = pattern[2:] if wildcard else pattern
    if _is_ip(host):
        if wildcard:
            raise ValueError(f'Wildcard patterns cannot apply to IP addresses: {shown}')
        return
    labels = host.split('.')
    valid = (
        len(pattern) <= 255 and len(host) <= 253
        and all(_LABEL_RE.match(label) for label in labels[:-1])
        and _LAST_LABEL_RE.match(labels[-1]) is not None
    )
    if not valid:
        raise ValueError(f'Invalid domain pattern: {shown}')


def _wildcard_covers(suffix: str, value: str) -> bool:
    """``*.suffix`` covers names below suffix but not the apex; a requested
    ``*.base`` is covered when base is suffix or lies below it."""
    if not suffix:
        return False
    return value.endswith('.' + suffix)
