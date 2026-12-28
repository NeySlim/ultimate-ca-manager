"""
CA Model - Certificate Authority
"""
import contextvars
import functools
import json
import logging
from contextlib import contextmanager
from typing import Optional
from models import db
from utils.datetime_utils import utc_now, utc_isoformat
from utils.revocation_reasons import HOLD_REASONS
from utils.validity import is_no_expiry
# Imported for its filter: cryptography's per-load serial warning gives way to one line per CA
import utils.ca_serial  # noqa: F401

logger = logging.getLogger(__name__)


_CACHE_NAMES = ('_ucm_issuing_ca', '_ucm_persisted_revocation', '_ucm_is_root',
                '_ucm_chain_revocation_by_refid', '_ucm_external_hold')
# Caches of an entry point's computation outside a request: open only for its duration,
# so a long application context (scheduler) never reads walks of an earlier pass
_SCOPE = contextvars.ContextVar('ucm_chain_cache_scope', default=None)


@contextmanager
def cache_scope():
    """Cache the chain walks until the block ends, outside a request (where g already does);
    nested scopes share the outermost one."""
    try:
        from flask import has_request_context
        in_request = has_request_context()
    except Exception:
        in_request = False
    if in_request or _SCOPE.get() is not None:
        yield
        return
    token = _SCOPE.set({})
    try:
        yield
    finally:
        _SCOPE.reset(token)


def cached_scope(function):
    """Run *function* inside a cache_scope."""
    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        with cache_scope():
            return function(*args, **kwargs)
    return wrapper


def _request_cache(name):
    """A dict living for the current request, or for the open cache_scope outside one, else None:
    the chain walks (issuer by signature, parent's revocation record) are repeated for
    every CA of a list and for every level of every chain (review of #348)."""
    try:
        from flask import g, has_request_context
        if has_request_context():
            cache = getattr(g, name, None)
            if cache is None:
                cache = {}
                setattr(g, name, cache)
            return cache
    except Exception:
        pass
    scope = _SCOPE.get()
    return None if scope is None else scope.setdefault(name, {})


def forget_revocations():
    """Forget the cached revocations and holds, not the issuers: those hang on the certificates."""
    clear_request_caches([n for n in _CACHE_NAMES if n not in ('_ucm_issuing_ca', '_ucm_is_root')])


def clear_request_caches(names=_CACHE_NAMES):
    """Forget the cached chain walks (after a revocation in the same request or scope)."""
    scope = _SCOPE.get()
    if scope is not None:
        for name in names:
            scope.pop(name, None)
    try:
        from flask import g, has_request_context
        if has_request_context():
            for name in names:
                if hasattr(g, name):
                    delattr(g, name)
    except Exception:
        pass


class _DatabaseCALookup:
    """Where _issuing_ca_uncached finds its candidates: the database, one query per question."""

    def by_refid(self, refid):
        return CA.query.filter_by(refid=refid).first()

    def by_ski(self, ski):
        from utils.cert_issuer import cas_by_ski
        return cas_by_ski(ski)

    def by_subject(self, subject):
        from utils.cert_issuer import self_signed_first
        return self_signed_first(CA.query.filter(CA.subject == subject).order_by(CA.id).all())


def _revocation_by_query(caref, serial):
    from models.revoked_serial import RevokedSerial
    # A final revocation before a hold, then the smallest id, as list_prefetch.prime_chains keeps them
    return min(RevokedSerial.query.filter(RevokedSerial.caref == caref, RevokedSerial.serial_number == serial),
               key=record_precedence, default=None)


def record_precedence(record):
    return record.revoke_reason in HOLD_REASONS, record.id


def _any_hold_recorded() -> bool:
    """Whether some record is a hold, asked once per request: without one no register holds a CA."""
    from flask import has_app_context
    if not has_app_context():
        return False
    cache = _request_cache('_ucm_external_hold')
    if cache is not None and '_holds' in cache:
        return cache['_holds']
    from models.revoked_serial import RevokedSerial
    found = db.session.query(RevokedSerial.id).filter(
        RevokedSerial.revoke_reason.in_(HOLD_REASONS)).first() is not None
    if cache is not None:
        cache['_holds'] = found
    return found


class CA(db.Model):
    """Certificate Authority model"""
    __tablename__ = "certificate_authorities"
    # One HSM key backs one X.509 CA at most (upgrade step 163); NULLs stay distinct.
    # A deleted CA's id is never handed out again (migration 183 on upgrades)
    __table_args__ = (db.Index('uq_ca_hsm_key_id', 'hsm_key_id', unique=True), {'sqlite_autoincrement': True})
    
    id = db.Column(db.Integer, primary_key=True)
    refid = db.Column(db.String(36), unique=True, nullable=False, index=True)
    # Opt-in named protocol URLs (#207): immutable slug used instead of refid
    # in CDP/OCSP/AIA paths. NULL = refid-based URLs (default).
    url_slug = db.Column(db.String(64), unique=True)
    descr = db.Column(db.String(255), nullable=False)
    # Free text beside the display name (issue #459, upgrade step 177); NULL when there is none
    description = db.Column(db.Text, nullable=True)
    # Free tag that sorts CAs in lists, no right attached (issue #499, upgrade step 205); see services/ca/tags.py
    tag = db.Column(db.String(64), nullable=True)
    # Base64 encoded. '' (empty) = pending external-CSR CA awaiting its
    # certificate (#298) — sentinel keeps the NOT NULL constraint so SQLite
    # never needs a table rebuild.
    crt = db.Column(db.Text, nullable=False)
    prv = db.Column(db.Text)  # Base64 encoded private key
    # Base64 encoded PEM CSR (same encoding as Certificate.csr). Non-NULL =
    # a CSR is outstanding: awaiting first certificate (pending CA) or a
    # renewal via the external signer (#298).
    csr = db.Column(db.Text)
    serial = db.Column(db.Integer, default=0)
    caref = db.Column(db.String(36))  # Parent CA refid for intermediate
    # Set only when caref was confirmed by hand over a signature this build cannot check
    parent_confirmed_by = db.Column(db.String(80))
    parent_confirmed_at = db.Column(db.DateTime)
    
    # Certificate details (parsed from crt)
    subject = db.Column(db.Text)
    issuer = db.Column(db.Text)
    serial_number = db.Column(db.String(100))  # Certificate serial number for duplicate detection
    ski = db.Column(db.String(200))  # Subject Key Identifier (hex, colon-separated)
    valid_from = db.Column(db.DateTime)
    valid_to = db.Column(db.DateTime)
    
    # Metadata
    imported_from = db.Column(db.String(50))  # 'opnsense', 'manual', 'generated'
    created_at = db.Column(db.DateTime, default=utc_now)
    created_by = db.Column(db.String(80))
    
    # Ownership (Pro feature - group-based access control)
    # No access control reads it; kept for older databases and backups
    owner_group_id = db.Column(db.Integer, db.ForeignKey('groups.id'), nullable=True)
    owner_group = db.relationship('Group', backref='owned_cas')
    
    # CRL Distribution Points (CDP)
    cdp_enabled = db.Column(db.Boolean, default=False)
    cdp_url = db.Column(db.String(512))  # Ex: http://ucm.local:8443/cdp/{ca_refid}/crl.pem
    delta_crl_enabled = db.Column(db.Boolean, default=False)
    delta_crl_interval = db.Column(db.Integer, default=4)  # Hours between delta CRLs
    # Full CRL schedule (#207): nextUpdate window, publish cadence (NULL =
    # legacy regen-near-expiry behaviour), signature digest (NULL = sha256)
    crl_validity_days = db.Column(db.Integer)
    crl_publish_interval_hours = db.Column(db.Integer)
    crl_digest = db.Column(db.String(20))

    # RSA signature scheme for everything this CA's key signs: 'pkcs1v15' or 'pss'
    signature_scheme = db.Column(db.String(16), nullable=False, default='pkcs1v15',
                                 server_default='pkcs1v15')
    # Compliance profile binding what this CA issues (compliance_profiles.py); NULL = none
    compliance_profile = db.Column(db.String(16), nullable=True)

    # Kept out of the manual issuance pickers, offered on request only (#430)
    issuance_hidden = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    # RFC 5280 §4.1.2.6: no subject issued to two entities (services.cert.unique_subject)
    enforce_unique_subject = db.Column(db.Boolean, nullable=False, default=False,
                                       server_default=db.false())
    # Publish revocation for short-lived leaves too, without noRevAvail (#477, RFC 9608);
    # set on every CA that existed before 3.7 (migration 188), off for a new one
    short_lived_revocation = db.Column(db.Boolean, nullable=False, default=False,
                                       server_default=db.false())
    # CA/Browser Forum mode (#483, migration 191): its key checks what it signs against the TLS
    # Baseline Requirements (services.cabf); validation type dv, ov, iv or ev; when it was turned on
    cabf_mode = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    cabf_validation_type = db.Column(db.String(2), nullable=True)
    cabf_enabled_at = db.Column(db.DateTime, nullable=True)

    # Why the last CRL of this CA could not be signed (services/crl/failures.py, upgrade step 214);
    # NULL once one is signed. Shared by every node
    crl_failure = db.Column(db.String(32), nullable=True)
    crl_failed_at = db.Column(db.DateTime, nullable=True)
    
    # OCSP (Online Certificate Status Protocol)
    ocsp_enabled = db.Column(db.Boolean, default=False)
    ocsp_url = db.Column(db.String(512))  # Ex: http://ucm.local:8443/ocsp
    
    # AIA CA Issuers (RFC 5280 §4.2.2.1)
    aia_ca_issuers_enabled = db.Column(db.Boolean, default=False)
    aia_ca_issuers_url = db.Column(db.String(512))  # JSON array of URLs

    # Certificate Policies / CPS (RFC 5280 §4.2.1.4)
    cps_enabled = db.Column(db.Boolean, default=False)
    cps_uri = db.Column(db.Text)  # CPS URI (e.g., http://ca.example.com/cps.pdf)
    cps_oid = db.Column(db.Text, default='2.5.29.32.0')  # Policy OID (default: anyPolicy)
    
    # RFC 5280 §4.2.1.9 — BasicConstraints pathLenConstraint
    path_length = db.Column(db.Integer, nullable=True)  # None = unlimited
    
    # RFC 5280 §4.2.1.10 — NameConstraints (permitted/excluded subtrees)
    name_constraints_permitted = db.Column(db.Text)  # JSON: [{"type":"dns","value":".example.com"}]
    name_constraints_excluded = db.Column(db.Text)   # JSON: [{"type":"dns","value":".evil.com"}]
    
    # RFC 5280 §4.2.1.11 — PolicyConstraints
    policy_constraints_require = db.Column(db.Integer, nullable=True)  # requireExplicitPolicy skip certs
    policy_constraints_inhibit = db.Column(db.Integer, nullable=True)  # inhibitPolicyMapping skip certs
    
    # RFC 5280 §4.2.1.11 — InhibitAnyPolicy
    inhibit_any_policy = db.Column(db.Integer, nullable=True)  # skip certs
    
    # RFC 5280 §4.2.2.2 — Subject Information Access
    sia_enabled = db.Column(db.Boolean, default=False)
    sia_urls = db.Column(db.Text)  # JSON array of caRepository URLs
    
    # HSM Support - private key stored in Hardware Security Module
    hsm_key_id = db.Column(db.Integer, db.ForeignKey('hsm_keys.id'), nullable=True)
    hsm_key = db.relationship('HsmKey', backref='cas')
    
    # Offline mode — root CA can be taken offline
    offline = db.Column(db.Boolean, default=False)
    offline_reason = db.Column(db.String(1024), nullable=True)
    offline_mode = db.Column(db.String(32), nullable=True)

    # Revocation of an intermediate CA by its parent (#343): the parent's CRL
    # and OCSP carry the serial through revoked_serials; these columns hold
    # the state shown on the CA and the reason it was revoked for
    revoked = db.Column(db.Boolean, default=False)
    revoked_at = db.Column(db.DateTime, nullable=True)
    revoke_reason = db.Column(db.String(100), nullable=True)
    invalidity_at = db.Column(db.DateTime, nullable=True)
    
    # Relationships
    certificates = db.relationship("Certificate", back_populates="ca", lazy="dynamic")
    
    @property
    def has_private_key(self) -> bool:
        """Check if CA has a private key (local or HSM)"""
        return bool(self.prv and len(self.prv) > 0) or bool(self.hsm_key_id)
    
    @property
    def uses_hsm(self) -> bool:
        """Check if CA uses HSM for private key"""
        return bool(self.hsm_key_id)

    @property
    def is_pending(self) -> bool:
        """External-CSR CA still awaiting its signed certificate (#298)"""
        return not self.crt

    @property
    def url_ref(self) -> str:
        """Path segment for protocol URLs: opt-in slug, else refid (#207)"""
        return self.url_slug or self.refid or ''
    
    # Mapping of short DN field names to their OID long equivalents
    _DN_FIELD_ALIASES = {
        'CN': 'commonName',
        'O': 'organizationName',
        'OU': 'organizationalUnitName',
        'C': 'countryName',
        'ST': 'stateOrProvinceName',
        'L': 'localityName',
    }

    def _extract_dn_field(self, dn_string, field):
        """Extract a field from DN string, supporting both short (CN) and long (commonName) formats"""
        if not dn_string:
            return ""
        from utils.dn_parse import stored_dn_attribute
        names = [field]
        alias = self._DN_FIELD_ALIASES.get(field)
        if alias:
            names.append(alias)
        for short, long in self._DN_FIELD_ALIASES.items():
            if field == long:
                names.append(short)
                break
        # Escapes honoured; of several values, the first in the stored string
        return stored_dn_attribute(dn_string, names) or ""

    @property
    def common_name(self) -> str:
        """The first CN of the stored subject, escapes honoured."""
        from utils.dn_parse import stored_dn_common_name
        return stored_dn_common_name(self.subject) or ""
    
    @property
    def organization(self) -> str:
        """Extract Organization from subject"""
        return self._extract_dn_field(self.subject, 'O')
    
    @property
    def organizational_unit(self) -> str:
        """Extract Organizational Unit from subject"""
        return self._extract_dn_field(self.subject, 'OU')
    
    @property
    def country(self) -> str:
        """Extract Country from subject"""
        return self._extract_dn_field(self.subject, 'C')
    
    @property
    def state(self) -> str:
        """Extract State/Province from subject"""
        return self._extract_dn_field(self.subject, 'ST')
    
    @property
    def locality(self) -> str:
        """Extract Locality/City from subject"""
        return self._extract_dn_field(self.subject, 'L')
    
    @property
    def is_root(self) -> bool:
        """Whether its own key signed the certificate: a subordinate may carry its
        parent's DN (RFC 5280 self-issued), so equal names do not make a root (#475).
        When the module cannot check its signature, its key identifiers and recorded parent decide."""
        cache = _request_cache('_ucm_is_root')
        key = (self.id, hash(self.crt or ''), self.subject, self.issuer, self.caref)
        if cache is not None and key in cache:
            return cache[key]
        value = self._is_root_uncached()
        if cache is not None and self.id is not None:
            cache[key] = value
        return value

    def _is_root_uncached(self) -> bool:
        if self.crt:
            import base64
            from cryptography import x509
            from utils.cert_issuer import (
                _subject_key_identifier_hex, authority_key_identifier_hex, is_self_signed, signature_disproved)
            try:
                cert = x509.load_pem_x509_certificate(base64.b64decode(self.crt))
            except Exception:
                cert = None
            if cert is not None:
                if cert.subject != cert.issuer:
                    return False
                if is_self_signed(cert):
                    return True
                if signature_disproved(cert, cert):
                    return False
                # Own signature unverifiable here (FIPS module, provider): key identifiers and caref decide
                aki, ski = authority_key_identifier_hex(cert), _subject_key_identifier_hex(cert)
                return not self.caref and (aki is None or ski is None or aki == ski)
        # No readable certificate: the names, unless a parent is recorded
        return bool(self.subject and self.issuer and self.subject == self.issuer and not self.caref)

    def issuing_ca(self):
        cache = _request_cache('_ucm_issuing_ca')
        key = (self.id, hash(self.crt or ''))
        if cache is not None and key in cache:
            return cache[key]
        value = self._issuing_ca_uncached()
        if cache is not None and self.id is not None:
            cache[key] = value
        return value

    def _issuing_ca_uncached(self, lookup=None):
        """The CA held in UCM whose key signed this certificate, or None.

        Candidates come from caref, then from the AKI (a CA whose SKI
        matches), then from the issuer DN (an imported intermediate has no
        caref until chain repair); a candidate counts only if this
        certificate's signature verifies with its key. Two CAs can carry
        the same DN, and a decoy root imported under the parent's name must
        not stand in for it (#343 review). A certificate whose subject
        equals its issuer is a root only when its own key signed it: a
        self-issued cross-certificate still has an issuer above it."""
        if not self.crt:
            return None
        import base64
        from cryptography import x509
        from utils.cert_issuer import (
            UNVERIFIABLE, VERIFIED, authority_key_identifier_hex, is_self_signed, signature_verdict,
        )
        try:
            cert = x509.load_pem_x509_certificate(base64.b64decode(self.crt))
        except Exception:
            return None
        if is_self_signed(cert):
            return None

        lookup = lookup or _DatabaseCALookup()
        candidates, seen = [], set()

        def _add(rows):
            for row in rows:
                if row is not None and row.id != self.id and row.id not in seen and row.crt:
                    seen.add(row.id)
                    candidates.append(row)

        if self.caref:
            _add([lookup.by_refid(self.caref)])
        aki = authority_key_identifier_hex(cert)
        if aki:
            _add(lookup.by_ski(aki))
        if self.issuer:
            # The root before a cross or link certificate of its key, on any engine
            _add(lookup.by_subject(self.issuer))

        for candidate in candidates:
            try:
                issuer_cert = x509.load_pem_x509_certificate(base64.b64decode(candidate.crt))
            except Exception:
                continue
            try:
                verdict, _ = signature_verdict(cert, issuer_cert)
            except Exception:
                verdict = UNVERIFIABLE
            if verdict == UNVERIFIABLE:
                # Key type this cannot verify: keep the named issuer, or the parent confirmed
                # by hand, rather than dropping the CA out of its chain
                signed = candidate.subject == self.issuer or (
                    candidate.refid == self.caref and self.parent_confirmed_at is not None)
            else:
                signed = verdict == VERIFIED
            if signed:
                return candidate
        return None

    def _parent_candidate(self):
        if self.caref or not self.crt:
            return None
        from services.ca.parent_confirmation import proposal
        try:
            found = proposal(self)
        except Exception:
            logger.warning("Parent proposal of CA %s could not be computed", self.id, exc_info=True)
            return None
        return None if found is None else found.to_dict()

    def persisted_revocation(self):
        """The parent's record that revokes this CA for good, or None; a hold is ``persisted_hold``."""
        record = self._persisted_record()
        return None if record is None or record.revoke_reason in HOLD_REASONS else record

    def persisted_hold(self):
        """The parent's record that keeps this CA on hold (read from an uploaded CRL), or None."""
        if not _any_hold_recorded():
            return None
        record = self._persisted_record()
        return record if record is not None and record.revoke_reason in HOLD_REASONS else None

    def _persisted_record(self):
        cache = _request_cache('_ucm_persisted_revocation')
        key = (self.id, hash(self.crt or ''))
        if cache is not None and key in cache:
            return cache[key]
        value = self._persisted_revocation_uncached()
        if cache is not None and self.id is not None:
            cache[key] = value
        return value

    def _persisted_revocation_uncached(self):
        """The parent's revoked_serials row for this CA's certificate, or None.

        The record outlives the CA row (#343): a CA deleted after its
        revocation and imported again must not come back as good, so the
        record, not the row's flag, is what the signing guard and the OCSP
        responder trust."""
        if not self.crt:
            return None
        key = self.revocation_key(self.issuing_ca())
        return None if key is None else _revocation_by_query(*key)

    def revocation_key(self, parent):
        """``(parent refid, canonical serial)`` the parent's revocation record is filed under, or None."""
        if not self.crt or parent is None:
            return None
        from utils.serial_format import canonical_serial, serial_to_int
        # The certificate held now decides: the column can still name the one a renewal replaced
        serial = self.certificate_serial
        if serial is None:
            serial = serial_to_int(self.serial_number) if self.serial_number else None
        return None if serial is None else (parent.refid, canonical_serial(serial))

    @property
    def is_revoked(self) -> bool:
        """Revoked flag, or a revocation the parent still holds for this serial."""
        return bool(self.revoked) or self.persisted_revocation() is not None

    # A chain longer than this is either a loop or a hierarchy no relying
    # party would accept; walking it is refused rather than cut short.
    MAX_CHAIN_DEPTH = 64

    @property
    def revoked_in_chain(self) -> bool:
        """Whether this CA or one of its ancestors held in UCM is revoked, or on hold.

        A revoked ancestor breaks path validation for everything below it,
        so a CA under one must not issue either (#343). A chain that does
        not end within MAX_CHAIN_DEPTH is reported as revoked: stopping the
        walk and answering "not revoked" would let a loop, or a hierarchy
        deep enough to hide the revoked ancestor, sign again (#343 review)."""
        return self.chain_block() is not None

    def issuer_crl_listing(self):
        """``('hold' | 'revoked', facts)`` while the latest base CRL of the issuer, an uploaded one, lists
        this CA's current certificate (#494), or the issuer's register keeps it on hold; None otherwise."""
        cache = _request_cache('_ucm_external_hold')
        key = (self.id, hash(self.crt or ''))
        if cache is not None and key in cache:
            return cache[key]
        from services.crl.external import listing
        value = listing(self)
        if cache is not None and self.id is not None:
            cache[key] = value
        return value

    def external_hold(self):
        """``(held since, 'certificateHold')`` while the issuer's uploaded CRL lists this CA on hold."""
        found = self.issuer_crl_listing()
        return found[1] if found is not None and found[0] == 'hold' else None

    @property
    def on_hold(self) -> bool:
        return self.external_hold() is not None

    @property
    def listed_revoked(self) -> bool:
        """Revoked for good by the issuer's served CRL, even where no import step recorded it."""
        found = self.issuer_crl_listing()
        return found is not None and found[0] == 'revoked'

    def crl_listing_in_chain(self):
        """``(CA, 'hold' | 'revoked')``: the CA, this one included, that the uploaded CRL of its issuer
        lists, the nearest revoked one before any hold; None when none is listed."""
        from services.crl.external import _any_external_crl
        if not _any_external_crl() and not _any_hold_recorded():
            return None
        ca, seen, held = self, set(), None
        while ca is not None and len(seen) <= CA.MAX_CHAIN_DEPTH:
            found = ca.issuer_crl_listing()
            if found is not None:
                if found[0] == 'revoked':
                    return ca, 'revoked'
                held = held or (ca, 'hold')
            if ca.id is not None:
                if ca.id in seen:
                    break  # a loop: chain_revocation reports it as broken
                seen.add(ca.id)
            ca = ca.issuing_ca()
        return held

    def chain_block(self) -> Optional[str]:
        """'revoked' when this CA or one above is revoked (or the chain is broken), 'hold' when one
        is only on hold in its issuer's uploaded CRL, None when the chain can sign."""
        if self.chain_revocation is not None:
            return 'revoked'
        found = self.crl_listing_in_chain()
        return None if found is None else found[1]

    @property
    def chain_revocation(self) -> Optional[str]:
        """'revoked' when this CA or an ancestor is revoked, 'broken' when the
        chain loops or is too deep to walk, None otherwise."""
        return self.chain_revocation_cause()[0]

    def chain_revocation_cause(self):
        """``(chain_revocation, the revoked CA nearest to this one or None)``."""
        ca, depth, seen = self, 0, set()
        while ca is not None:
            if ca.is_revoked:
                return 'revoked', ca
            if ca.id is not None:
                if ca.id in seen:
                    logger.warning(
                        "CA chain of %s loops at CA %s; treating it as revoked",
                        self.descr, ca.descr,
                    )
                    return 'broken', None
                seen.add(ca.id)
            depth += 1
            if depth > CA.MAX_CHAIN_DEPTH:
                logger.warning(
                    "CA chain of %s exceeds %s levels; treating it as revoked",
                    self.descr, CA.MAX_CHAIN_DEPTH,
                )
                return 'broken', None
            ca = ca.issuing_ca()
        return None, None

    def revocation_facts(self):
        """``(revoked_at, revoke_reason)`` of the row, else of the parent's record, as to_dict shows them."""
        if self.revoked:
            return self.revoked_at, self.revoke_reason
        record = self.persisted_revocation() if self.crt else None
        return (record.revoked_at, record.revoke_reason) if record is not None else (None, None)

    def _crt_or_csr(self):
        """The certificate, else the CSR while pending, parsed; None with neither."""
        import base64
        from cryptography import x509
        if self.crt:
            return x509.load_pem_x509_certificate(base64.b64decode(self.crt))
        if self.csr:
            return x509.load_pem_x509_csr(base64.b64decode(self.csr))
        return None

    @property
    def certificate_serial(self) -> Optional[int]:
        """Serial read from the stored DER, without cryptography; None when pending or unreadable."""
        from utils.ca_serial import stored_serial
        return stored_serial(self.crt) if self.crt else None

    @property
    def serial_non_positive(self) -> bool:
        serial = self.certificate_serial
        return serial is not None and serial <= 0

    @property
    def certificate_readable(self) -> bool:
        """Whether cryptography loads the certificate; a refusal leaves the CA listed from its columns."""
        if not self.crt:
            return True
        import base64
        from cryptography import x509
        try:
            x509.load_pem_x509_certificate(base64.b64decode(self.crt))
        except Exception:
            return False
        return True

    def conformity_issues(self, readable: Optional[bool] = None) -> list:
        """What the certificate breaks, each with the action UCM offers (RFC 5280 §4.1.2.2)."""
        from utils.ca_serial import RFC_REFERENCE, note_ca
        issues = []
        readable = self.certificate_readable if readable is None else readable
        serial = self.certificate_serial
        if serial is not None and serial <= 0:
            # Journaled for a stored CA only: a file read for a form names no CA
            if self.id is not None:
                note_ca(self, serial)
            # Only a root signs its own replacement, and only from a certificate UCM can read
            action = 'reissue_by_parent' if not self.is_root else 'reissue_same_key' if readable else None
            issues.append({'code': 'serial_non_positive', 'reference': RFC_REFERENCE,
                           'serial': str(serial), 'action': action})
        if not readable:
            issues.append({'code': 'certificate_unreadable', 'reference': None, 'action': None})
        return issues

    @property
    def key_facts(self) -> dict:
        """key_type, key_algorithm, key_size, security_level, post_quantum, verifiable."""
        from utils.key_facts import UNREADABLE, key_facts
        try:
            obj = self._crt_or_csr()
            return key_facts(obj) if obj is not None else dict(UNREADABLE)
        except Exception:
            return dict(UNREADABLE)

    @property
    def key_type(self) -> str:
        """Key type of the certificate (or of the CSR while pending): 'RSA 2048', 'ML-DSA-65'."""
        return self.key_facts['key_type']

    @property
    def signature_algorithm(self) -> str:
        """Signature algorithm of the CA certificate, in the certificate list's spelling."""
        try:
            from utils.signature_label import signature_display_name
            obj = self._crt_or_csr()
            return signature_display_name(obj) if obj is not None else "N/A"
        except Exception:
            return "N/A"

    @property
    def hash_algorithm(self) -> str:
        """Parse hash algorithm from certificate"""
        if not self.crt:
            return "N/A"
        try:
            from cryptography import x509
            from cryptography.hazmat.backends import default_backend
            from cryptography.x509.oid import SignatureAlgorithmOID
            import base64
            
            cert_pem = base64.b64decode(self.crt).decode('utf-8')
            cert = x509.load_pem_x509_certificate(cert_pem.encode(), default_backend())
            if cert.signature_algorithm_oid == SignatureAlgorithmOID.RSASSA_PSS:
                from utils.signature_label import signature_algorithm_label
                return signature_algorithm_label(cert)
            from utils.foreign_algorithms import signature_name
            from utils.signature_label import EDDSA_SIGNATURE_NAMES
            dotted = cert.signature_algorithm_oid.dotted_string
            known = EDDSA_SIGNATURE_NAMES.get(dotted) or signature_name(dotted)
            if known:
                return known
            return cert.signature_algorithm_oid._name.upper().replace('SHA', 'SHA-')
        except Exception:
            return "N/A"

    # --- URL helpers (JSON array storage with backward compat) ---

    def _get_urls(self, column_value):
        """Parse URL column value: JSON array or plain string → list"""
        if not column_value:
            return []
        if isinstance(column_value, str) and column_value.startswith('['):
            try:
                urls = json.loads(column_value)
                if isinstance(urls, list):
                    return [u for u in urls if u]
            except (json.JSONDecodeError, TypeError):
                pass
        return [column_value]

    def _get_primary_url(self, column_value):
        """Get first URL from column value"""
        urls = self._get_urls(column_value)
        return urls[0] if urls else None

    @staticmethod
    def _encode_urls(urls):
        """Encode URL list as JSON array string"""
        if not urls:
            return None
        if isinstance(urls, str):
            return json.dumps([urls])
        return json.dumps([u for u in urls if u])

    def get_cdp_urls(self):
        return self._get_urls(self.cdp_url)

    def get_primary_cdp_url(self):
        return self._get_primary_url(self.cdp_url)

    def set_cdp_urls(self, urls):
        self.cdp_url = self._encode_urls(urls)

    def get_ocsp_urls(self):
        return self._get_urls(self.ocsp_url)

    def get_primary_ocsp_url(self):
        return self._get_primary_url(self.ocsp_url)

    def set_ocsp_urls(self, urls):
        self.ocsp_url = self._encode_urls(urls)

    def get_aia_urls(self):
        return self._get_urls(self.aia_ca_issuers_url)

    def get_primary_aia_url(self):
        return self._get_primary_url(self.aia_ca_issuers_url)

    def set_aia_urls(self, urls):
        self.aia_ca_issuers_url = self._encode_urls(urls)
    
    # SIA URL helpers (same pattern as CDP/OCSP/AIA)
    def get_sia_urls(self):
        return self._get_urls(self.sia_urls)
    
    def get_primary_sia_url(self):
        return self._get_primary_url(self.sia_urls)
    
    def set_sia_urls(self, urls):
        self.sia_urls = self._encode_urls(urls)
    
    # NameConstraints helpers
    def get_name_constraints_permitted(self):
        if not self.name_constraints_permitted:
            return []
        try:
            return json.loads(self.name_constraints_permitted)
        except (json.JSONDecodeError, TypeError):
            return []
    
    def get_name_constraints_excluded(self):
        if not self.name_constraints_excluded:
            return []
        try:
            return json.loads(self.name_constraints_excluded)
        except (json.JSONDecodeError, TypeError):
            return []
    
    def set_name_constraints_permitted(self, constraints):
        self.name_constraints_permitted = json.dumps(constraints) if constraints else None
    
    def set_name_constraints_excluded(self, constraints):
        self.name_constraints_excluded = json.dumps(constraints) if constraints else None
    
    def effective_crl_digest(self):
        """The CRL signature digest: the configured one, else the registry default of the CA key
        (read from the CSR while pending); None when that key signs without a separate digest."""
        try:
            from utils.key_algorithms import default_digest_for_key, needs_digest
            key = self._crt_or_csr().public_key()
        except Exception:
            return self.crl_digest or 'sha256'
        if not needs_digest(key):
            return None
        return self.crl_digest or default_digest_for_key(key) or 'sha256'

    def to_dict(self, include_private=False, prefetched=None, file_only=False):
        """Convert to dictionary.

        `prefetched` (services.ca.list_prefetch.build) supplies the parent id,
        certificate and cross-certificate counts of a whole listing at once.
        `file_only`: a row read from a file and never stored; nothing that
        describes a stored row (revocation records, chain walk) is computed.
        """
        # Determine CA type (lowercase for frontend)
        ca_type = "root" if self.is_root else "intermediate"
        key_facts = self.key_facts
        readable = self.certificate_readable
        
        # Determine status: pending (awaiting external certificate) wins,
        # otherwise derived from expiry
        # The parent's record is authoritative (#343): a row whose flag was
        # lost still reads as revoked, with the record's date and reason
        record = None if self.revoked or file_only else (self.persisted_revocation() if self.crt else None)
        revoked = bool(self.revoked) or record is not None
        revoked_at = self.revoked_at if self.revoked else (record.revoked_at if record else None)
        revoke_reason = self.revoke_reason if self.revoked else (record.revoke_reason if record else None)
        invalidity_at = self.invalidity_at if self.revoked else (record.invalidity_at if record else None)
        # Listed by the issuer's uploaded CRL (#494): on hold reads as revoked with certificateHold
        listed = None if revoked or file_only or self.is_pending else self.issuer_crl_listing()
        hold = listed[1] if listed is not None and listed[0] == 'hold' else None
        if hold is not None:
            revoked, (revoked_at, revoke_reason), invalidity_at = True, hold, None
        elif listed is not None:
            revoked, (revoked_at, revoke_reason, invalidity_at) = True, listed[1]
        chain_block = self.chain_block() if (not revoked) and self.crt and not file_only else None
        status = "Active"
        if self.is_pending:
            status = "Pending"
        elif revoked:
            status = "Revoked"
        elif self.valid_to:
            if self.valid_to < utc_now():
                status = "Expired"
        
        # Offline state (separate from expiry-based status)
        offline_label = "Offline" if self.offline else None
        
        # Format dates for frontend
        issued = self.valid_from.strftime("%Y-%m-%d") if self.valid_from else ""
        expires = self.valid_to.strftime("%Y-%m-%d") if self.valid_to else ""
        expiry = self.valid_to.strftime("%Y-%m-%d") if self.valid_to else ""
        
        # Get parent_id (numeric id) from caref (uuid)
        parent_id = None
        if self.caref and prefetched is not None:
            parent_id = prefetched['parent_ids'].get(self.caref)
        elif self.caref:
            parent_ca = CA.query.filter_by(refid=self.caref).first()
            parent_id = parent_ca.id if parent_ca else None
        
        # Aggregates, so the rows are not loaded into the session
        from models.ca_cross_certificate import CACrossCertificate as _Cross
        if prefetched is not None:
            cross_total = prefetched['cross_totals'].get(self.id, 0)
        else:
            cross_total = 0 if self.id is None else db.session.query(db.func.count(_Cross.id)).filter(
                _Cross.ca_id == self.id).scalar()
        if prefetched is not None:
            cross_served = self.id in prefetched['cross_served']
        elif cross_total:
            from services.ca import cross_certs
            cross_served = cross_certs.served_for(self) is not None
        else:
            cross_served = False

        # Its own tag, else its nearest tagged ancestor's, whose name is not told: it may be out of scope
        from services.ca import tags as ca_tags
        if prefetched is not None and 'tags' in prefetched:
            effective_tag, tag_inherited = prefetched['tags'].get(self.refid, (self.tag, False))
        elif file_only:
            effective_tag, tag_inherited = None, False
        else:
            effective_tag, tag_inherited = ca_tags.effective_of(self)

        data = {
            "id": self.id,
            "refid": self.refid,
            "url_slug": self.url_slug,
            "descr": self.descr,
            "name": self.descr,  # Alias for frontend
            "description": self.description or "",
            "tag": self.tag,
            "effective_tag": effective_tag,
            "tag_inherited": tag_inherited,
            "serial": self.serial,
            "caref": self.caref,
            "parent_id": parent_id,  # Numeric parent ID for frontend tree
            # Linked by hand over a signature this build cannot check: who, when
            "parent_confirmed_by": self.parent_confirmed_by,
            "parent_confirmed_at": utc_isoformat(self.parent_confirmed_at),
            # Parent proposed for that confirmation; the list leaves it to the detail
            "parent_candidate": None if prefetched is not None else self._parent_candidate(),
            "ski": self.ski,
            "subject": self.subject,
            "issuer": self.issuer,
            "valid_from": utc_isoformat(self.valid_from),
            "valid_to": utc_isoformat(self.valid_to),
            "no_expiry": is_no_expiry(self.valid_to),
            "issued": issued,  # Frontend-friendly date
            "expires": expires,  # Frontend-friendly date
            "expiry": expiry,  # Frontend-friendly date
            "imported_from": self.imported_from,
            "created_at": utc_isoformat(self.created_at),
            "created_by": self.created_by,
            "has_private_key": self.has_private_key,
            # Holds its certificate but no key (signed from an external request):
            # cannot sign, publish a CRL or go offline until a key is imported (#348)
            "certificate_only": bool(self.crt) and not self.has_private_key and not self.offline,
            # Computed properties for display
            "common_name": self.common_name,
            "organization": self.organization,
            "organizational_unit": self.organizational_unit,
            "country": self.country,
            "state": self.state,
            "locality": self.locality,
            "is_root": self.is_root,
            "type": ca_type,  # "Root CA" or "Intermediate"
            "status": status,  # "Pending", "Revoked", "Active" or "Expired"
            # Revocation by the parent CA (#343)
            "revoked": revoked,
            "revoked_at": utc_isoformat(revoked_at),
            "revoke_reason": revoke_reason,
            "invalidity_at": utc_isoformat(invalidity_at),
            "on_hold": hold is not None,
            # A CA above this one is revoked: this CA can no longer sign
            # either, whatever its own state says (#343)
            "revoked_in_chain": chain_block is not None,
            # What stops it above is only a hold in an issuer's uploaded CRL (#494)
            "on_hold_in_chain": chain_block == 'hold',
            # External-CSR lifecycle (#298)
            "pending": self.is_pending,
            "has_csr": bool(self.csr),
            "certs": (prefetched['cert_counts'].get(self.refid, 0) if prefetched is not None
                      else self.certificates.count() if self.certificates else 0),  # Count of issued certificates
            "cross_certificate_count": cross_total,
            "cross_certificate_served": bool(cross_served),
            "key_type": key_facts['key_type'],
            "key_algorithm": key_facts['key_algorithm'],
            "key_size": key_facts['key_size'],
            "security_level": key_facts['security_level'],
            "post_quantum": key_facts['post_quantum'],
            "verifiable": key_facts['verifiable'],
            "signature_algorithm": self.signature_algorithm,
            "hash_algorithm": self.hash_algorithm,
            # RFC 5280 §4.1.2.2 and a certificate cryptography refuses: shown, never a 500
            "serial_non_positive": self.serial_non_positive,
            "certificate_readable": readable,
            "conformity_issues": self.conformity_issues(readable),
            "signature_scheme": self.signature_scheme or 'pkcs1v15',
            "compliance_profile": self.compliance_profile,
            "issuance_hidden": bool(self.issuance_hidden),
            "enforce_unique_subject": bool(self.enforce_unique_subject),
            "short_lived_revocation": bool(self.short_lived_revocation),
            "cabf_mode": bool(self.cabf_mode),
            "cabf_validation_type": self.cabf_validation_type,
            "cabf_enabled_at": utc_isoformat(self.cabf_enabled_at),
            # CRL/CDP configuration
            "cdp_enabled": self.cdp_enabled,
            "cdp_url": self.get_primary_cdp_url(),
            "cdp_urls": self.get_cdp_urls(),
            "delta_crl_enabled": self.delta_crl_enabled,
            "delta_crl_interval": self.delta_crl_interval or 4,
            "crl_validity_days": self.crl_validity_days or 7,
            "crl_publish_interval_hours": self.crl_publish_interval_hours,
            "crl_digest": self.effective_crl_digest(),
            # Stored before the key was known to take none: ignored, shown so it can be cleared
            "crl_digest_ignored": self.crl_digest if self.effective_crl_digest() is None else None,
            # OCSP configuration
            "ocsp_enabled": self.ocsp_enabled,
            "ocsp_url": self.get_primary_ocsp_url(),
            "ocsp_urls": self.get_ocsp_urls(),
            # AIA CA Issuers
            "aia_ca_issuers_enabled": self.aia_ca_issuers_enabled,
            "aia_ca_issuers_url": self.get_primary_aia_url(),
            "aia_ca_issuers_urls": self.get_aia_urls(),
            # Certificate Policies / CPS (RFC 5280 §4.2.1.4)
            "cps_enabled": self.cps_enabled,
            "cps_uri": self.cps_uri,
            "cps_oid": self.cps_oid or '2.5.29.32.0',
            # RFC 5280 constraints
            "path_length": self.path_length,
            "name_constraints_permitted": self.get_name_constraints_permitted(),
            "name_constraints_excluded": self.get_name_constraints_excluded(),
            "policy_constraints_require": self.policy_constraints_require,
            "policy_constraints_inhibit": self.policy_constraints_inhibit,
            "inhibit_any_policy": self.inhibit_any_policy,
            "sia_enabled": self.sia_enabled,
            "sia_urls": self.get_sia_urls(),
            # Ownership (Pro feature)
            "owner_group_name": self.owner_group.name if self.owner_group else None,
            # HSM backing (Issue #77.3)
            "uses_hsm": self.uses_hsm,
            "hsm_key_id": self.hsm_key_id,
            "hsm_provider_id": self.hsm_key.provider_id if self.hsm_key else None,
            "hsm_provider_name": (self.hsm_key.provider.name if (self.hsm_key and self.hsm_key.provider) else None),
            "hsm_provider_type": (self.hsm_key.provider.type if (self.hsm_key and self.hsm_key.provider) else None),
            "hsm_key_label": self.hsm_key.label if self.hsm_key else None,
            # Offline state
            "offline": self.offline,
            "offline_reason": self.offline_reason,
            "offline_mode": self.offline_mode,
            "offline_label": offline_label,
            # PEM for display/copy
            "pem": self._decode_pem(self.crt),
            # Outstanding CSR (external-CSR mode, #298)
            "csr_pem": self._decode_pem(self.csr),
        }
        if include_private:
            data["crt"] = self.crt
            data["prv"] = self.prv
        return data
    
    def _decode_pem(self, encoded):
        """Decode base64 encoded PEM"""
        if not encoded:
            return None
        try:
            import base64
            return base64.b64decode(encoded).decode('utf-8')
        except Exception:
            return None


# A CA given a parent locks the parent's row until its commit (#490)
from models.ca_parent_lock import listen as _listen_parent_lock  # noqa: E402
_listen_parent_lock()
