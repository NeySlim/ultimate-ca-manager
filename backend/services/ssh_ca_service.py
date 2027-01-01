"""
SSH Certificate Authority Service

Manages SSH CA key pairs, certificate signing, and serial tracking.
Uses the `cryptography` library's native SSH certificate support (v46+).
"""

import base64
import hashlib
import json
import logging
import secrets
import time
import uuid

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.serialization import (
    Encoding, NoEncryption, PrivateFormat, PublicFormat,
)
from cryptography.hazmat.primitives.serialization import ssh as ssh_serialization

import fips_mode
from models import db
from models.hsm import HsmKey
from models.ssh import SSHCertificateAuthority
from services.hsm import key_binding
from utils import key_algorithms
from utils.key_codec import refuse_eddsa_key
from utils.key_cost import KeyBudget, RequestTooCostly, check_rsa
from utils.signature_check import LargeExponent, refuse_large_exponent
from utils.datetime_utils import utc_now
from utils.duration import parse_duration_seconds

from security.encryption import decrypt_private_key, encrypt_private_key

logger = logging.getLogger(__name__)

# Mapping of key type names to generation parameters
KEY_TYPE_MAP = {
    'ed25519': ('ed25519', None),
    'rsa': ('rsa', 4096),
    'ecdsa-p256': ('ec', ec.SECP256R1()),
    'ecdsa-p384': ('ec', ec.SECP384R1()),
    'ecdsa-p521': ('ec', ec.SECP521R1()),
}
KEY_TYPE_ALIASES = {'ecdsa': 'ecdsa-p256'}


def default_key_type() -> str:
    """Ed25519, or ECDSA P-256 in FIPS mode when the loaded module does not approve Ed25519."""
    if fips_mode.enabled() and not fips_mode.module_approves('ED25519'):
        return 'ecdsa-p256'
    return 'ed25519'


def normalize_key_type(value) -> str:
    """Requested SSH key type, lower-cased, aliases resolved, default when empty."""
    key_type = str(value or '').strip().lower() or default_key_type()
    return KEY_TYPE_ALIASES.get(key_type, key_type)

# Default TTLs (seconds)
DEFAULT_USER_TTL = 86400       # 24 hours
DEFAULT_HOST_TTL = 31536000    # 365 days


def check_ttls(default_ttl, max_ttl):
    """ValueError for a default the CA could never sign with as saved: beyond its max_ttl
    (0: no maximum), or ending at 9999-12-31T23:59:59Z or later (#497)."""
    if default_ttl and max_ttl and default_ttl > max_ttl:
        raise ValueError(f"default_ttl ({default_ttl} seconds) exceeds max_ttl ({max_ttl} seconds)")
    if default_ttl and int(time.time()) + default_ttl >= 253402300799:
        raise ValueError('default_ttl must end before 9999-12-31T23:59:59Z')


def initial_ttls(ca_type, default_ttl, max_ttl):
    """(default_ttl, max_ttl) of a new CA in seconds: a default the caller gave is checked against
    max_ttl; one left out is the type's, brought within max_ttl rather than refused."""
    if max_ttl is not None:
        max_ttl = parse_duration_seconds(max_ttl, field='max_ttl')
    if default_ttl is None:
        default_ttl = DEFAULT_USER_TTL if ca_type == 'user' else DEFAULT_HOST_TTL
        return (min(default_ttl, max_ttl) if max_ttl else default_ttl), max_ttl
    default_ttl = parse_duration_seconds(default_ttl, field='default_ttl')
    check_ttls(default_ttl, max_ttl)
    return default_ttl, max_ttl


def _prove_hsm_ssh_signer(wrapper):
    """Prove possession using the digest the SSH encoder will actually name."""
    public = wrapper.public_key()
    digest = (hashes.SHA512() if isinstance(public, rsa.RSAPublicKey) else
              {256: hashes.SHA256, 384: hashes.SHA384, 521: hashes.SHA512}[public.curve.key_size]())
    if wrapper.signing_hash(digest).name != digest.name:
        raise ValueError(f'This HSM key cannot sign SSH certificates with the required {digest.name} digest')
    challenge = b'UCM SSH CA proof of possession\x00' + secrets.token_bytes(32)
    try:
        if isinstance(public, rsa.RSAPublicKey):
            signature = wrapper.sign(challenge, padding.PKCS1v15(), digest)
            public.verify(signature, challenge, padding.PKCS1v15(), digest)
        else:
            signature = wrapper.sign(challenge, ec.ECDSA(digest))
            public.verify(signature, challenge, ec.ECDSA(digest))
    except InvalidSignature:
        raise ValueError('HSM proof of possession failed: signature does not verify with the public key') from None


class SSHCAService:
    """Service for managing SSH Certificate Authorities"""

    @staticmethod
    def _generate_key(key_type):
        """Generate a private key of the given type.

        Returns:
            Private key object
        """
        if key_type not in KEY_TYPE_MAP:
            raise ValueError(f"Unsupported key type: {key_type}. "
                             f"Valid types: {', '.join(KEY_TYPE_MAP.keys())}")

        algo, param = KEY_TYPE_MAP[key_type]
        if algo == 'ed25519':
            return key_algorithms.generate('ED25519')
        elif algo == 'rsa':
            return key_algorithms.generate_rsa(param)
        elif algo == 'ec':
            return key_algorithms.generate_ec(param)

        raise ValueError(f"Unknown algorithm: {algo}")

    @staticmethod
    def _compute_fingerprint(public_key):
        """Compute SHA256 fingerprint of an SSH public key.

        Returns:
            String in format "SHA256:base64_encoded"
        """
        pub_bytes = ssh_serialization.serialize_ssh_public_key(public_key)
        # pub_bytes is "ssh-ed25519 AAAA..." — extract raw key data
        parts = pub_bytes.split(b' ')
        key_data = base64.b64decode(parts[1])
        digest = hashlib.sha256(key_data).digest()
        return "SHA256:" + base64.b64encode(digest).decode('utf-8').rstrip('=')

    @staticmethod
    def _serialize_private_key(private_key):
        """Serialize private key to OpenSSH PEM format, base64-encode,
        and optionally encrypt."""
        pem = private_key.private_bytes(
            Encoding.PEM, PrivateFormat.OpenSSH, NoEncryption()
        )
        encoded = base64.b64encode(pem).decode('utf-8')
        return encrypt_private_key(encoded)

    @staticmethod
    def _load_private_key(stored_key, context='SSH CA'):
        """Load a private key from stored (base64 + optionally encrypted) form."""
        decrypted = decrypt_private_key(stored_key)
        pem = base64.b64decode(decrypted)
        refuse_eddsa_key(pem, context)
        from cryptography.hazmat.primitives.serialization import load_ssh_private_key
        return load_ssh_private_key(pem, password=None)

    @staticmethod
    def _detect_key_type(private_key):
        """Detect the key type string from a private key object."""
        if isinstance(private_key, ed25519.Ed25519PrivateKey):
            return 'ed25519'
        elif isinstance(private_key, rsa.RSAPrivateKey):
            return 'rsa'
        elif isinstance(private_key, ec.EllipticCurvePrivateKey):
            curve = private_key.curve
            if isinstance(curve, ec.SECP256R1):
                return 'ecdsa-p256'
            elif isinstance(curve, ec.SECP384R1):
                return 'ecdsa-p384'
            elif isinstance(curve, ec.SECP521R1):
                return 'ecdsa-p521'
        return 'unknown'

    @staticmethod
    def create_ca(descr, ca_type, key_type=None, username=None,
                  default_ttl=None, max_ttl=0, default_extensions=None,
                  allowed_principals=None, comment=None, owner_group_id=None,
                  allow_any_principal=False, allow_custom_key_id=False):
        """Create a new SSH Certificate Authority.

        Args:
            descr: Human-readable description
            ca_type: 'user' or 'host'
            key_type: Key algorithm (ed25519, rsa, ecdsa-p256/p384/p521);
                default_key_type() when None
            username: Who created it
            default_ttl: Default certificate validity — seconds or a
                duration string ("24h", "7d", "365d")
            max_ttl: Maximum allowed TTL (0 = unlimited) — same formats
            default_extensions: List of default extensions for user certs
            allowed_principals: List of allowed principal patterns
            comment: Optional notes
            owner_group_id: Optional group ownership
            allow_any_principal: Sign for any principal when the list is empty
            allow_custom_key_id: Let requesters choose the certificate's key ID

        Returns:
            SSHCertificateAuthority instance
        """
        if ca_type not in SSHCertificateAuthority.VALID_CA_TYPES:
            raise ValueError(f"Invalid CA type: {ca_type}. Must be 'user' or 'host'.")

        key_type = normalize_key_type(key_type)
        if key_type not in KEY_TYPE_MAP:
            raise ValueError(f"Invalid key type: {key_type}. "
                             f"Valid: {', '.join(KEY_TYPE_MAP.keys())}")

        # Validate/normalize TTL before burning a keygen on an invalid request

        default_ttl, max_ttl = initial_ttls(ca_type, default_ttl, max_ttl)

        # Generate key pair
        private_key = SSHCAService._generate_key(key_type)
        public_key = private_key.public_key()
        from models.generated_key import remember_generated_key
        remember_generated_key(public_key)  # a key pair UCM generated (BR 6.1.1.3)

        # Serialize
        pub_openssh = ssh_serialization.serialize_ssh_public_key(public_key).decode('utf-8')
        prv_stored = SSHCAService._serialize_private_key(private_key)
        fingerprint = SSHCAService._compute_fingerprint(public_key)

        # Default extensions for user CAs
        if default_extensions is None and ca_type == 'user':
            default_extensions = list(SSHCertificateAuthority.STANDARD_EXTENSIONS)

        ca = SSHCertificateAuthority(
            refid=str(uuid.uuid4()),
            descr=descr,
            ca_type=ca_type,
            public_key=pub_openssh,
            private_key=prv_stored,
            key_type=key_type,
            fingerprint=fingerprint,
            serial_counter=0,
            default_ttl=default_ttl,
            max_ttl=max_ttl,
            comment=comment,
            created_by=username,
            owner_group_id=owner_group_id,
        )
        ca.set_default_extensions(default_extensions)
        ca.set_allowed_principals(allowed_principals)
        ca.allow_any_principal = bool(allow_any_principal)
        ca.allow_custom_key_id = bool(allow_custom_key_id)

        try:
            db.session.add(ca)
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to create SSH CA: {e}")
            raise

        logger.info(f"Created SSH CA '{descr}' ({ca_type}, {key_type}, {fingerprint})")
        return ca

    @staticmethod
    def import_ca(descr, ca_type, private_key_pem, username=None,
                  default_ttl=None, max_ttl=0, comment=None, owner_group_id=None,
                  allowed_principals=None, allow_any_principal=False,
                  allow_custom_key_id=False):
        """Import an existing SSH CA from a private key.

        Args:
            descr: Human-readable description
            ca_type: 'user' or 'host'
            private_key_pem: Private key in OpenSSH PEM format (bytes or str)
            username: Who imported it
            default_ttl: Default TTL — seconds or duration string ("24h", "7d")
            max_ttl: Max TTL (0 = unlimited) — same formats
            comment: Optional notes
            owner_group_id: Optional group ownership
            allowed_principals: List of allowed principal patterns
            allow_any_principal: Sign for any principal when the list is empty
            allow_custom_key_id: Let requesters choose the certificate's key ID

        Returns:
            SSHCertificateAuthority instance
        """
        if ca_type not in SSHCertificateAuthority.VALID_CA_TYPES:
            raise ValueError(f"Invalid CA type: {ca_type}")

        if isinstance(private_key_pem, str):
            private_key_pem = private_key_pem.encode('utf-8')

        # Load and validate the key
        from cryptography.hazmat.primitives.serialization import load_ssh_private_key
        refuse_eddsa_key(private_key_pem, f"imported SSH CA '{descr}'")
        try:
            private_key = load_ssh_private_key(private_key_pem, password=None, unsafe_skip_rsa_key_validation=True)
            refuse_large_exponent(private_key.public_key())
            check_rsa(private_key, KeyBudget())
        except (RequestTooCostly, LargeExponent) as e:
            raise ValueError(str(e)) from e
        except Exception as e:
            logger.warning(f"SSH private key load failed: {e}")
            raise ValueError("Invalid SSH private key format. Ensure it is in OpenSSH PEM format.")

        public_key = private_key.public_key()
        key_type = SSHCAService._detect_key_type(private_key)
        fingerprint = SSHCAService._compute_fingerprint(public_key)

        # Check for duplicate fingerprint
        existing = SSHCertificateAuthority.query.filter_by(fingerprint=fingerprint).first()
        if existing:
            raise ValueError(f"An SSH CA with this fingerprint already exists: {existing.descr}")

        pub_openssh = ssh_serialization.serialize_ssh_public_key(public_key).decode('utf-8')
        prv_stored = SSHCAService._serialize_private_key(private_key)

        default_ttl, max_ttl = initial_ttls(ca_type, default_ttl, max_ttl)

        default_extensions = list(SSHCertificateAuthority.STANDARD_EXTENSIONS) if ca_type == 'user' else None

        ca = SSHCertificateAuthority(
            refid=str(uuid.uuid4()),
            descr=descr,
            ca_type=ca_type,
            public_key=pub_openssh,
            private_key=prv_stored,
            key_type=key_type,
            fingerprint=fingerprint,
            serial_counter=0,
            default_ttl=default_ttl,
            max_ttl=max_ttl,
            comment=comment,
            created_by=username,
            owner_group_id=owner_group_id,
        )
        ca.set_default_extensions(default_extensions)
        ca.set_allowed_principals(allowed_principals)
        ca.allow_any_principal = bool(allow_any_principal)
        ca.allow_custom_key_id = bool(allow_custom_key_id)

        try:
            db.session.add(ca)
            db.session.flush()
            # An imported CA counts past any certificate this database already holds under its id
            SSHCAService.raise_serial_counter(ca.id)
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to import SSH CA: {e}")
            raise

        logger.info(f"Imported SSH CA '{descr}' ({ca_type}, {key_type}, {fingerprint})")
        return ca

    @staticmethod
    @key_binding.no_erasure()
    def import_hsm_ca(descr, ca_type, hsm_key_id, username=None,
                      default_ttl=None, max_ttl=0, default_extensions=None,
                      allowed_principals=None, comment=None, owner_group_id=None,
                      allow_any_principal=False, allow_custom_key_id=False):
        """Create an SSH CA whose private key stays on the HSM/PKCS#11 token.

        The CA record stores only the public half; signing is delegated to the
        token through the HSM wrappers (services/hsm/hsm_private_key.py).

        Args:
            hsm_key_id: the HsmKey row naming the token key — an existing synced
                or registered key, RSA or NIST-EC. HSM wrappers do not implement
                Ed25519; OpenSSH has no key type for Brainpool or ML-DSA.
            the other arguments: as in import_ca()

        Returns:
            SSHCertificateAuthority instance
        """
        if ca_type not in SSHCertificateAuthority.VALID_CA_TYPES:
            raise ValueError(f"Invalid CA type: {ca_type}. Must be 'user' or 'host'.")

        from services.hsm import HsmService
        from services.hsm.hsm_private_key import load_hsm_private_key

        # Binding checks come before the token; they run again under lock_key after the proof
        key_row = db.session.get(HsmKey, hsm_key_id)
        if not key_row:
            raise ValueError(f"HSM key {hsm_key_id} not found")
        key_binding.refuse_node_local_in_ha(key_row.provider)
        key_binding.refuse_bound_key(key_row)
        HsmService.refuse_signing_in_fips_mode(key_row)

        # Raises when the key is not a signing key or its type is unsupported.
        wrapper = load_hsm_private_key(hsm_key_id)
        public_key = wrapper.public_key()

        if isinstance(public_key, rsa.RSAPublicKey):
            key_type = 'rsa'
        elif isinstance(public_key, ec.EllipticCurvePublicKey):
            curve = public_key.curve
            if isinstance(curve, ec.SECP256R1):
                key_type = 'ecdsa-p256'
            elif isinstance(curve, ec.SECP384R1):
                key_type = 'ecdsa-p384'
            elif isinstance(curve, ec.SECP521R1):
                key_type = 'ecdsa-p521'
            else:
                raise ValueError(
                    f"OpenSSH certificates support only the NIST curves P-256/P-384/P-521, "
                    f"not {getattr(curve, 'name', curve)}")
        elif key_algorithms.family_for_public_key(public_key) == 'ML-DSA':
            # The loader wraps ML-DSA; the OpenSSH certificate format is what lacks it
            raise ValueError(
                f"OpenSSH certificates have no ML-DSA key type: "
                f"HSM key '{key_row.label}' cannot back an SSH CA")
        else:
            raise ValueError(
                f"HSM key '{key_row.label}' is neither RSA nor NIST-EC: "
                f"HSM SSH CA wrappers support only RSA and NIST-EC keys")

        fingerprint = SSHCAService._compute_fingerprint(public_key)

        def refuse_same_public_key():
            # Another key row naming the same token key is the same key (one CA per key, PROTOCOL.krl)
            existing = SSHCertificateAuthority.query.filter_by(fingerprint=fingerprint).first()
            if existing and existing.key_source == 'hsm':
                raise key_binding.HsmKeyBound(
                    f"HSM key '{key_row.label}' already backs the SSH {existing.ca_type} CA "
                    f"'{existing.descr}': an HSM key backs one authority only")
            if existing:
                raise key_binding.HsmKeyBound(
                    f"HSM key '{key_row.label}' holds the key of the software SSH {existing.ca_type} CA "
                    f"'{existing.descr}': a key backs one authority only")
        refuse_same_public_key()
        key_binding.refuse_same_token_key(key_row, public_key)

        default_ttl, max_ttl = initial_ttls(ca_type, default_ttl, max_ttl)

        # The public key the loader cached (or repaired) is committed first: nothing else is pending
        # here, and the token round trip then holds no lock; the binding is checked again after it
        db.session.commit()
        _prove_hsm_ssh_signer(wrapper)
        key_binding.lock_public_key(public_key)
        key_row = key_binding.lock_key(hsm_key_id)
        if not key_row:
            raise ValueError(f"HSM key {hsm_key_id} not found")
        key_binding.refuse_bound_key(key_row)
        refuse_same_public_key()
        key_binding.refuse_same_token_key(key_row, public_key)

        pub_openssh = ssh_serialization.serialize_ssh_public_key(public_key).decode('utf-8')

        if default_extensions is None and ca_type == 'user':
            default_extensions = list(SSHCertificateAuthority.STANDARD_EXTENSIONS)

        ca = SSHCertificateAuthority(
            refid=str(uuid.uuid4()),
            descr=descr,
            ca_type=ca_type,
            public_key=pub_openssh,
            private_key='',
            key_source='hsm',
            hsm_key_id=hsm_key_id,
            key_type=key_type,
            fingerprint=fingerprint,
            serial_counter=0,
            default_ttl=default_ttl,
            max_ttl=max_ttl,
            comment=comment,
            created_by=username,
            owner_group_id=owner_group_id,
        )
        ca.set_default_extensions(default_extensions)
        ca.set_allowed_principals(allowed_principals)
        ca.allow_any_principal = bool(allow_any_principal)
        ca.allow_custom_key_id = bool(allow_custom_key_id)

        try:
            db.session.add(ca)
            db.session.flush()
            # An imported CA counts past any certificate this database already holds under its id
            SSHCAService.raise_serial_counter(ca.id)
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to create HSM-backed SSH CA: {e}")
            raise

        logger.info(f"Created SSH CA '{descr}' ({ca_type}, {key_type}, hsm key {key_row.label}, {fingerprint})")
        return ca

    @staticmethod
    def update_ca(ca_id, **kwargs):
        """Update SSH CA metadata (description, TTL, extensions, etc.).

        Does NOT allow changing key material.
        """
        ca = db.session.get(SSHCertificateAuthority, ca_id)
        if not ca:
            raise ValueError(f"SSH CA not found: {ca_id}")

        allowed_fields = {'descr', 'default_ttl', 'max_ttl', 'comment',
                          'allow_any_principal', 'allow_custom_key_id'}
        for field, value in kwargs.items():
            if field in allowed_fields:
                # Normalize TTL fields (seconds or duration strings like
                # "7d") to int seconds to prevent str/int comparison errors
                if field in ('default_ttl', 'max_ttl') and value is not None:
                    value = parse_duration_seconds(value, field=field)
                setattr(ca, field, value)
        # Checked when saved; a CA saved before the rule still signs, its default brought down
        if 'default_ttl' in kwargs or 'max_ttl' in kwargs:
            try:
                check_ttls(ca.default_ttl, ca.max_ttl)
            except ValueError:
                db.session.rollback()
                raise

        if 'default_extensions' in kwargs:
            ca.set_default_extensions(kwargs['default_extensions'])
        if 'allowed_principals' in kwargs:
            ca.set_allowed_principals(kwargs['allowed_principals'])

        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to update SSH CA {ca_id}: {e}")
            raise

        return ca

    @staticmethod
    def delete_ca(ca_id):
        """Delete an SSH CA.

        Blocks if certificates exist (user must delete them first).
        """
        ca = db.session.get(SSHCertificateAuthority, ca_id)
        if not ca:
            raise ValueError(f"SSH CA not found: {ca_id}")

        cert_count = ca.certificates.count()
        if cert_count > 0:
            raise ValueError(
                f"Cannot delete SSH CA: {cert_count} certificate(s) were issued by it. "
                f"Delete them first."
            )

        ca_name = ca.descr
        try:
            # Without SQLite foreign keys nothing cascades: the hosts and tokens of the CA go with it
            from models.ssh import SSHHost, SSHHostEnrollmentToken, SSHRevocationTombstone
            SSHHost.query.filter_by(ssh_ca_id=ca_id).delete()
            SSHHostEnrollmentToken.query.filter_by(ssh_ca_id=ca_id).delete()
            SSHRevocationTombstone.query.filter_by(ssh_ca_id=ca_id).delete()
            db.session.delete(ca)
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to delete SSH CA {ca_id}: {e}")
            raise

        logger.info(f"Deleted SSH CA '{ca_name}'")
        return ca_name

    @staticmethod
    def raise_serial_counter(ca_id=None):
        """In the caller's transaction: the counter of *ca_id* (every CA when None) moves past
        the serials its certificates hold, never down."""
        from utils.ssh_serials import raise_counters, session_run
        raise_counters(session_run, ca_id)

    @staticmethod
    def lock_ca(ca_id):
        """The CA row, locked until the caller commits (PostgreSQL; SQLite serializes writers):
        revocations, issuances and imports under one CA take it first, then certificate rows."""
        db.session.query(SSHCertificateAuthority.id).filter(
            SSHCertificateAuthority.id == ca_id).with_for_update().first()

    @staticmethod
    def get_next_serial(ca_id):
        """Commit the next serial number of a CA and return it; a failed signature leaves a gap.

        An unknown CA raises ValueError with the caller's session as it was: nothing to undo."""
        from sqlalchemy import select, update
        table = SSHCertificateAuthority.__table__
        # One UPDATE adds one to the stored value under the row (PostgreSQL) or write (SQLite)
        # lock, never to a copy loaded earlier; the value returned is this call's, not a re-read
        bump = (update(table).where(table.c.id == ca_id)
                .values(serial_counter=table.c.serial_counter + 1))
        try:
            if db.session.get_bind().dialect.update_returning:
                serial = db.session.execute(
                    bump.returning(table.c.serial_counter)).scalar_one_or_none()
            elif db.session.execute(bump).rowcount:
                serial = db.session.execute(select(table.c.serial_counter)
                                            .where(table.c.id == ca_id)).scalar_one()
            else:
                serial = None
            if serial is not None:
                db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        if serial is None:
            raise ValueError(f"SSH CA not found: {ca_id}")
        return serial

    @staticmethod
    def get_public_key(ca_id):
        """Get the CA's public key in OpenSSH format.

        This is what goes in sshd_config TrustedUserCAKeys or
        /etc/ssh/ssh_known_hosts for host CAs.
        """
        ca = db.session.get(SSHCertificateAuthority, ca_id)
        if not ca:
            raise ValueError(f"SSH CA not found: {ca_id}")

        return ca.public_key

    @staticmethod
    def refuse_unusable_ca(ca):
        """FipsRestricted for a CA whose stored key type FIPS mode cannot load."""
        if ca.key_type == 'ed25519':
            fips_mode.refuse_unless_approved('ED25519', f"Ed25519 key of SSH CA '{ca.descr}'")

    @staticmethod
    def check_signing_public_key(ca, public_key):
        """The stored public key and fingerprint are the authority, never the token's slot."""
        published = ssh_serialization.load_ssh_public_key(ca.public_key.encode())
        if (ssh_serialization.serialize_ssh_public_key(public_key)
                != ssh_serialization.serialize_ssh_public_key(published)
                or SSHCAService._compute_fingerprint(public_key) != ca.fingerprint):
            raise ValueError('The signing token key no longer matches the SSH authority\'s published key')

    @staticmethod
    def get_private_key_object(ca_id):
        """Load and return the CA's private key object for signing.

        Internal use only — never expose the private key to API consumers.
        An HSM-backed CA yields a wrapper that delegates signing to the token:
        the private key never exists in UCM.
        """
        ca = db.session.get(SSHCertificateAuthority, ca_id)
        if not ca:
            raise ValueError(f"SSH CA not found: {ca_id}")

        if ca.key_source == 'hsm':
            from services.hsm.hsm_private_key import load_hsm_private_key
            if not ca.hsm_key_id:
                raise ValueError(f"SSH CA '{ca.descr}' is flagged HSM but names no HSM key")
            wrapper = load_hsm_private_key(ca.hsm_key_id)
            SSHCAService.check_signing_public_key(ca, wrapper.public_key())
            return wrapper

        SSHCAService.refuse_unusable_ca(ca)
        return SSHCAService._load_private_key(ca.private_key, f"SSH CA '{ca.descr}'")
