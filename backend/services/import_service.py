"""
Certificate Import Service - Unified parsing for CA and Certificate imports
"""
from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
import re
import base64
from datetime import datetime, timezone
from utils.dn_parse import most_specific_common_name
from utils.cert_issuer import cas_by_ski, is_self_signed
from utils.foreign_algorithms import describe_public_key, spki_der
from fips_mode import FipsRestricted
from utils.algorithm_refusal import UnsupportedForKeyAlgorithm
from utils import key_algorithms
from utils.key_codec import MalformedKey, load_private_key_any, private_key_to_pem, refuse_eddsa_key
from utils.pkcs12_import import refuse_pkcs12_import
from utils.certificate_readability import (UnreadableCertificate, load_certificate, raise_if_not_der,  # noqa: F401  # re-exported for the routes
                                            require_readable_extensions)
from services import compromised_keys
from services.smart_import.parser import PasswordNotTried, inspected_key, open_pkcs12


class KeyPasswordError(ValueError):
    """The private key in the file is encrypted and the password given does not open it,
    or was not tried on it (a derivation too costly to run): the message says which."""


def load_import_private_key(key_pem, password=None):
    """Private key of an imported PEM block. An encrypted block the password does not
    open, or none was given for, raises KeyPasswordError saying which."""
    if isinstance(key_pem, str):
        key_pem = key_pem.encode('utf-8')
    if isinstance(password, str):
        password = password.encode('utf-8')
    try:
        return load_private_key_any(*inspected_key(key_pem, password))
    except PasswordNotTried as e:
        raise KeyPasswordError(str(e)) from e
    except (FipsRestricted, MalformedKey):
        raise
    except (TypeError, ValueError) as e:
        # A wrong password can also unpad by chance: a decoding failure on an encrypted key is the password's
        if b'ENCRYPTED' in key_pem:
            raise KeyPasswordError('Invalid password for the private key' if password
                                   else 'The private key is encrypted: give its password') from e
        raise


def parse_certificate_file(file_data, filename, password=None, import_key=True):
    """
    Parse certificate from various formats.
    Returns: (cert, private_key, format_detected)
    Raises: ValueError on parse error
    """
    # Before any parsing: the FIPS provider cannot load an EdDSA key, so the refusal must say so.
    refuse_eddsa_key(file_data, 'the imported file')
    cert = None
    private_key = None
    format_type = 'auto'
    
    # Auto-detect format
    if b'-----BEGIN' in file_data:
        format_type = 'pem'
    elif filename.endswith('.p12') or filename.endswith('.pfx'):
        format_type = 'pkcs12'
    elif filename.endswith('.p7b') or filename.endswith('.p7c'):
        format_type = 'pkcs7'
    else:
        format_type = 'der'
    
    if format_type == 'pem':
        # Extract just the PEM block if there's extra text
        pem_match = re.search(b'-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----', file_data, re.DOTALL)
        if pem_match:
            pem_data = pem_match.group(0)
        else:
            pem_data = file_data
        
        # Check if it's a PKCS7 PEM
        if b'-----BEGIN PKCS7-----' in file_data:
            try:
                from cryptography.hazmat.primitives.serialization import pkcs7
                certs = pkcs7.load_pem_pkcs7_certificates(file_data)
                if certs:
                    cert = certs[0]
            except Exception:
                pass
        
        if not cert:
            cert = load_certificate(pem_data)
        
        # Try to extract private key
        if import_key and b'PRIVATE KEY' in file_data:
            key_match = re.search(b'-----BEGIN.*?PRIVATE KEY-----.+?-----END.*?PRIVATE KEY-----', file_data, re.DOTALL)
            if key_match:
                try:
                    private_key = load_import_private_key(key_match.group(0), password)
                except (FipsRestricted, MalformedKey, KeyPasswordError):
                    raise
                except Exception as e:  # an unreadable key is said, never dropped
                    raise MalformedKey('The private key in the file could not be read') from e
                
    elif format_type == 'der':
        try:
            cert = x509.load_der_x509_certificate(file_data, default_backend())
        except Exception as der_err:
            # Maybe it's a PKCS7 DER
            try:
                from cryptography.hazmat.primitives.serialization import pkcs7
                certs = pkcs7.load_der_pkcs7_certificates(file_data)
                if certs:
                    cert = certs[0]
            except Exception:
                raise_if_not_der(der_err, labelled=False)
                raise der_err
        
    elif format_type == 'pkcs12':
        refuse_pkcs12_import()
        try:
            private_key, cert, chain = open_pkcs12(file_data, password.encode() if password else None)
        except PasswordNotTried as e:
            raise KeyPasswordError(str(e)) from e
        except UnsupportedForKeyAlgorithm:
            raise
        except Exception as e:
            if 'password' in str(e).lower() or 'mac' in str(e).lower():
                raise KeyPasswordError('Invalid password for PKCS12 file')
            raise
    
    elif format_type == 'pkcs7':
        from cryptography.hazmat.primitives.serialization import pkcs7
        try:
            certs = pkcs7.load_der_pkcs7_certificates(file_data)
        except Exception:
            certs = pkcs7.load_pem_pkcs7_certificates(file_data)
        if certs:
            cert = certs[0]
    
    if not cert:
        raise ValueError('Could not parse certificate. Supported formats: PEM, DER, PKCS12 (.p12, .pfx), PKCS7 (.p7b)')
    require_readable_extensions(cert)
    key_algorithms.refuse_unapproved_mldsa((cert, private_key), 'the imported file')
    
    return cert, private_key, format_type


def is_ca_certificate(cert):
    """Check if certificate has CA:TRUE basic constraint"""
    try:
        basic_constraints = cert.extensions.get_extension_for_oid(x509.oid.ExtensionOID.BASIC_CONSTRAINTS)
        return basic_constraints.value.ca
    except x509.extensions.ExtensionNotFound:
        return False


def extract_cert_info(cert):
    """Extract common certificate information"""
    from cryptography.x509.oid import NameOID
    from cryptography.x509.oid import ExtensionOID
    
    subject = cert.subject
    issuer = cert.issuer
    
    def get_name_attr(name_obj, oid):
        try:
            return name_obj.get_attributes_for_oid(oid)[0].value
        except Exception:
            return ''
    
    # Get serial number as hex string for comparison
    serial_hex = format(cert.serial_number, 'x').upper()
    
    # Extract SKI/AKI
    ski = None
    aki = None
    try:
        ext = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_KEY_IDENTIFIER)
        ski = ext.value.key_identifier.hex(':').upper()
    except Exception:
        pass
    try:
        ext = cert.extensions.get_extension_for_oid(ExtensionOID.AUTHORITY_KEY_IDENTIFIER)
        if ext.value.key_identifier:
            aki = ext.value.key_identifier.hex(':').upper()
    except Exception:
        pass
    
    # Extract SANs
    san_dns, san_ip, san_email, san_uri = [], [], [], []
    try:
        san_ext = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
        from cryptography.x509 import DNSName, IPAddress, RFC822Name, UniformResourceIdentifier
        for name_entry in san_ext.value:
            if isinstance(name_entry, DNSName):
                san_dns.append(name_entry.value)
            elif isinstance(name_entry, IPAddress):
                san_ip.append(str(name_entry.value))
            elif isinstance(name_entry, RFC822Name):
                san_email.append(name_entry.value)
            elif isinstance(name_entry, UniformResourceIdentifier):
                san_uri.append(name_entry.value)
    except Exception:
        pass
    
    return {
        'cn': most_specific_common_name(subject) or '',
        'org': get_name_attr(subject, NameOID.ORGANIZATION_NAME),
        'country': get_name_attr(subject, NameOID.COUNTRY_NAME),
        'subject': subject.rfc4514_string(),
        'issuer': issuer.rfc4514_string(),
        'valid_from': cert.not_valid_before_utc,
        'valid_to': cert.not_valid_after_utc,
        'serial_number': cert.serial_number,
        'serial_hex': serial_hex,
        'ski': ski,
        'aki': aki,
        'san_dns': san_dns,
        'san_ip': san_ip,
        'san_email': san_email,
        'san_uri': san_uri,
    }


class AmbiguousImportTarget(ValueError):
    """Several records share the certificate's names and none can be told
    to be the one it belongs to."""

    code = None

    @property
    def details(self):
        return {'code': self.code} if self.code else None


class CrossCertificateImport(AmbiguousImportTarget):
    """The certificate re-certifies a CA's key under another issuer: applying it
    would replace the stored certificate and parent the CA under that issuer."""

    code = 'cross_certificate_detected'

    def __init__(self, message, record=None):
        super().__init__(message)
        self.record = record

    @property
    def details(self):
        details = {'code': self.code}
        if self.record is not None:
            stored = _record_identity(self.record)[0]
            details['ca_id'] = self.record.id
            details['options'] = ['attach'] if stored is not None and is_self_signed(stored) else ['attach', 'replace']
        return details


class ImportConflict(ValueError):
    """The record cannot be updated from the imported certificate; nothing was changed."""
    code = None
    status = 409
    problem_type = None
    held = None  # the CA that has this very certificate already

    @property
    def details(self):
        return {'code': self.code} if self.code else None


class CADeletedDuringImport(ImportConflict):
    """The CA row vanished before its lock was taken: a 409 that names no key problem."""


class CAKeyChanged(ImportConflict):
    """The key the decision was made on is no longer the CA's under its lock (#504)."""
    code = 'ca_key_changed'

    def __init__(self, message='The key of this CA changed during the import; import the certificate again'):
        super().__init__(message)


class CAOffline(ImportConflict):
    """The CA is offline under its lock: no certificate or key is installed on it (#504)."""
    code = 'ca_offline'

    def __init__(self, message='CA is offline; restore it before installing a certificate'):
        super().__init__(message)


class CAChangedMeanwhile(ImportConflict):
    """The CA's key, certificate, pending state or renewal request changed between a decision and its lock (#504)."""
    code = 'ca_changed'


class CAKeyDiffers(ImportConflict):
    """The certificate has another key than the CA's: installed only when the caller asks to replace the key."""
    code = 'ca_key_differs'

    def __init__(self, ca):
        super().__init__(
            f'CA "{ca.descr}" (ID {ca.id}) has the subject of this certificate but another key; replacing it would '
            'leave what this CA signed without its key, so nothing was changed. Use Smart Import to add the '
            'certificate as a second CA, or send replace_key=true to replace its key')
        self._ca_id = ca.id

    @property
    def details(self):
        return {'code': self.code, 'ca_id': self._ca_id}


class KeyReplacementForbidden(ImportConflict):
    """The caller asked to replace the key of a CA that has one or issued, without the right to delete a CA."""
    status = 403


class CAKeyCompromised(ImportConflict):
    """The key of the certificate was revoked as compromised: no CA takes another certificate of it."""
    code = 'ca_key_compromised'
    problem_type = compromised_keys.PROBLEM_TYPE

    def __init__(self, refusal):
        super().__init__(compromised_keys.told(refusal))
        self._named = compromised_keys.named(refusal) or {}

    @property
    def details(self):
        return {**self._named, 'code': self.code}


def refuse_compromised_ca_key(cert):
    """CAKeyCompromised when *cert*, not itself revoked, is a new certificate of a compromised key."""
    try:
        compromised_keys.refuse_compromised_certificate(cert, compromised_keys.COMPROMISED_CA)
    except compromised_keys.CompromisedKey as e:
        raise CAKeyCompromised(e) from e


def new_ca_refusal(ca):
    """For a bulk import: marks the new record *ca* revoked when its issuer revoked its certificate (#343);
    otherwise why it is not created, its key being compromised, '' when it can be."""
    from services.ca_service import CAService
    if CAService.apply_persisted_revocation(ca):
        return ''
    try:
        refuse_compromised_ca_key(x509.load_pem_x509_certificate(base64.b64decode(ca.crt)))
    except CAKeyCompromised as e:
        return str(e)
    return ''


def leave_former_revocation(ca, cert, former):
    """*ca* takes *cert* in place of *former* (its certificate, None when it held none that reads): revocation
    is per certificate (RFC 5280 §3.3), named by its issuer and number (§4.1.2.2), so another one is not
    revoked; the old one stays on its issuer's CRL. ``apply_persisted_revocation`` then says whether the
    issuer revoked the new one. No commit."""
    if former is not None and (former.issuer, former.serial_number) != (cert.issuer, cert.serial_number):
        ca.revoked = False
        ca.revoked_at = ca.revoke_reason = ca.invalidity_at = None


class CertificateAlreadyHeld(Exception):
    """Under its lock, the CA already holds this very certificate: nothing was written (#504)."""


class LaterCertificateHeld(ValueError):
    """The CA holds a certificate of this key issued after the uploaded one (#504)."""


def _spki(public_key):
    return public_key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _spki_of(cert_or_csr):
    """SubjectPublicKeyInfo of a certificate or CSR, also when pyca cannot load its key."""
    if describe_public_key(cert_or_csr):
        return spki_der(cert_or_csr)
    return _spki(cert_or_csr.public_key())


def _record_identity(record):
    """The record's current certificate and public key: (x509 or None, SPKI or None).

    The key comes from the certificate when the record holds one; a record
    still waiting for its certificate is known by its stored private key,
    its signing request, or the cached public key of its HSM key (read as
    stored: nothing here may reach the HSM or commit).
    """
    stored_cert = None
    if record.crt:
        try:
            stored_cert = x509.load_pem_x509_certificate(base64.b64decode(record.crt), default_backend())
            return stored_cert, _spki_of(stored_cert)
        except Exception:
            stored_cert = None
    if record.prv:
        try:
            from utils.key_codec import load_pem_bytes
            key = serialization.load_pem_private_key(
                load_pem_bytes(record.prv, context=f"{type(record).__name__} {record.id}"), password=None)
            return stored_cert, _spki(key.public_key())
        except Exception:
            pass
    csr_stored = getattr(record, 'csr', None)
    if csr_stored:
        try:
            csr_pem = csr_stored.encode('utf-8') if csr_stored.startswith('-----BEGIN') else base64.b64decode(csr_stored)
            csr = x509.load_pem_x509_csr(csr_pem, default_backend())
            return stored_cert, _spki_of(csr)
        except Exception:
            pass
    hsm_key = getattr(record, 'hsm_key', None)
    cached = getattr(hsm_key, 'public_key_pem', None) if hsm_key is not None else None
    if cached:
        try:
            public_key = serialization.load_pem_public_key(
                cached.encode() if isinstance(cached, str) else cached)
            return stored_cert, _spki(public_key)
        except Exception:
            pass
    if getattr(record, 'hsm_key_id', None):
        # Last resort, the HSM itself: the lookup caches the public key and
        # commits, which is why every caller runs before touching any record
        try:
            from services.hsm import HsmService
            pem = HsmService.get_public_key(record.hsm_key_id)
            if pem:
                public_key = serialization.load_pem_public_key(pem.encode() if isinstance(pem, str) else pem)
                return stored_cert, _spki(public_key)
        except Exception:
            pass
    return stored_cert, None


def stored_certificate(record):
    """The certificate a record holds, None when it holds none that reads."""
    if not record.crt:
        return None
    try:
        return x509.load_pem_x509_certificate(base64.b64decode(record.crt), default_backend())
    except Exception:
        return None


def stored_certificate_serial(record):
    """The serial number of the certificate a record holds, or None."""
    held = stored_certificate(record)
    return None if held is None else held.serial_number


def path_length_of(cert):
    """The pathLenConstraint of a CA certificate, or None."""
    try:
        return cert.extensions.get_extension_for_class(x509.BasicConstraints).value.path_length
    except x509.ExtensionNotFound:
        return None


def relink_parent_caref(cert, current_caref, exclude_ca_id=None):
    """The caref a CA record should hold once *cert* is its certificate.

    None for a self-signed certificate; the CA whose subject is the issuer
    name (RFC 5280 6.1.3(a)(4)) and whose key verifies the signature, found
    by AKI then by issuer name, the self-signed record before a cross or link
    certificate of the same key; else *current_caref* while it still names and
    verifies the certificate; else None (an external root imported later
    relinks it).
    """
    from models import CA
    from utils.cert_issuer import VERIFIED, authority_key_identifier_hex, is_self_signed, self_signed_first, \
        signature_verdict
    from utils.dn_match import same_name
    if is_self_signed(cert):
        return None

    def issued_by(parent_cert):
        # A key shared by two names does not make both the issuer: the name chains too
        return same_name(parent_cert.subject, cert.issuer) and signature_verdict(cert, parent_cert)[0] == VERIFIED
    aki = authority_key_identifier_hex(cert)
    by_key = cas_by_ski(aki) if aki else []
    by_name = CA.query.filter(CA.subject == cert.issuer.rfc4514_string()).order_by(CA.id).all()
    # The AKI only orders the search: a record of the issuer name stored under another SKI still counts
    for parent in by_key + [ca for ca in self_signed_first(by_name) if ca not in by_key]:
        if exclude_ca_id is not None and parent.id == exclude_ca_id or not parent.crt:
            continue
        try:
            parent_cert = x509.load_pem_x509_certificate(base64.b64decode(parent.crt), default_backend())
            # Unverifiable here: never linked without a confirmation (services/ca/parent_confirmation)
            if issued_by(parent_cert):
                from models.ca_parent_lock import note_parent_read
                note_parent_read(parent.refid)
                return parent.refid
        except Exception:
            continue
    current = CA.query.filter_by(refid=current_caref).first() if current_caref else None
    try:
        if current is not None and current.id != exclude_ca_id and current.crt and issued_by(
                x509.load_pem_x509_certificate(base64.b64decode(current.crt))):
            from models.ca_parent_lock import note_parent_read
            note_parent_read(current_caref)
            return current_caref
    except Exception:
        pass
    return None


def lock_ca_row(ca_id):
    """The CA row read afresh, locked until the commit: FOR UPDATE on PostgreSQL, the database
    write lock (no-op UPDATE) on SQLite, which has no row lock."""
    from sqlalchemy import update
    from models import CA, db
    if db.session.get_bind().dialect.name == 'sqlite':
        table = CA.__table__
        db.session.execute(update(table).where(table.c.id == ca_id).values(id=table.c.id))
    return CA.query.filter_by(id=ca_id).with_for_update().populate_existing().one_or_none()


def _certifies_another_key(ca, cert):
    """Whether *ca* holds a certificate of another key than *cert*'s."""
    stored = stored_certificate(ca)
    return stored is not None and _spki_of(stored) != _spki_of(cert)


def wants_another_key(ca, cert):
    """Whether *cert* has neither the key of the certificate *ca* holds nor that of its outstanding request."""
    return _certifies_another_key(ca, cert) and _awaited_spki(ca) != _spki_of(cert)


def _refuse_key_replacement(ca, cert, replace_key, may_delete):
    """Whether *cert* gives *ca* another key. CAKeyDiffers unless *replace_key*; KeyReplacementForbidden
    without *may_delete* (delete:cas) when the CA has its key here or issued something."""
    from models import CA, Certificate
    if not _certifies_another_key(ca, cert):
        return False
    if not replace_key:
        raise CAKeyDiffers(ca)
    if not may_delete and (ca.has_private_key
                           or Certificate.query.filter_by(caref=ca.refid).first() is not None
                           or CA.query.filter(CA.caref == ca.refid, CA.id != ca.id).first() is not None):
        raise KeyReplacementForbidden('delete:cas permission required to replace the key of a CA that has '
                                      'its private key here or issued certificates')
    return True


def import_audit_prefix(ca):
    """The audit text of an update by import, with what update_ca_from_import did to the key of the CA."""
    said = ca.__dict__.pop('_key_change', None)
    return f'Updated CA via import: {ca.descr}' + (f'; {said}' if said else '')


def update_ca_from_import(existing_ca, cert, cert_pem, cert_info, *, key_pem=None, encrypted_prv=None, name=None,
                          replace_cross=False, refuse_offline=True, username='system',
                          replace_key=False, may_delete=False):
    """Apply an imported CA certificate to its existing record; returns whether the stored key was unbound.

    The stored key is checked before anything is changed, then the CA row is locked until the
    caller's commit. Raises ImportConflict when the key cannot be checked (HSM unreachable, key
    unreadable), when it changed meanwhile, when it was revoked as compromised, or when the CA was deleted; CAOffline when the locked row
    is offline and refuse_offline is true; CAChangedMeanwhile when its pending state or renewal request
    changed since the call; LaterCertificateHeld when the locked row holds a
    certificate of the key issued no earlier; CertificateAlreadyHeld when it holds this very one;
    CAKeyDiffers when the CA has another key and *replace_key* is false, KeyReplacementForbidden when it
    is true without the right it needs (_refuse_key_replacement). The caller commits.
    """
    from services.ca_service import CAService
    from utils.cert_issuer import stored_private_key_matches, hsm_key_binding_matches
    # Before the HSM lookup below, which may commit; decided again under the lock
    _refuse_key_replacement(existing_ca, cert, replace_key, may_delete)
    # The key state the decision below is made on, compared again under the CA row lock
    decided_on = (existing_ca.prv, existing_ca.hsm_key_id)
    # What chose this update over install_on_pending_ca: a request stored since must not be left outstanding
    chosen_path = (existing_ca.is_pending, existing_ca.csr)
    # An HSM lookup flushes its public key cache, so the key is decided before the record is touched
    key_dropped = False
    if key_pem:
        # The new certificate's key arrived with it: it replaces whatever the record held
        pass
    elif existing_ca.hsm_key_id:
        # Unreachable HSM key: left untouched rather than kept or dropped on a guess
        bound = hsm_key_binding_matches(existing_ca.hsm_key_id, cert)
        if bound is None:
            raise ImportConflict('Cannot verify the HSM key bound to this CA against the new '
                                 'certificate; the HSM key is unreachable')
        key_dropped = bound is False
    elif existing_ca.prv:
        # A re-keyed certificate imported without its key would leave a pair that signs nothing verifiable
        matches = stored_private_key_matches(existing_ca.prv, cert, context=f"CA {existing_ca.id}")
        if matches is None:
            raise ImportConflict('Cannot verify the stored private key against the new '
                                 'certificate; the stored key could not be read')
        key_dropped = matches is False

    # The key state is read again under the CA row lock: an HSM key attached since the decision is seen
    if lock_ca_row(existing_ca.id) is None:
        raise CADeletedDuringImport('CA was deleted during the operation')
    # Installed meanwhile by another request: the sequential "already installed" answer, nothing written;
    # held before offline, the order of the routes
    if holds_certificate(existing_ca, cert) and (existing_ca.has_private_key or not key_pem):
        raise CertificateAlreadyHeld()
    # An offline CA takes neither a certificate nor a key through an import; restore-primary's
    # same-key swap passes refuse_offline=False and leaves the key state as it is
    if existing_ca.offline and refuse_offline:
        raise CAOffline()
    if (existing_ca.is_pending, existing_ca.csr) != chosen_path:
        raise CAChangedMeanwhile('This CA changed meanwhile; import the certificate again')
    if not key_pem and (existing_ca.prv, existing_ca.hsm_key_id) != decided_on:
        raise CAKeyChanged()
    other_key = _refuse_key_replacement(existing_ca, cert, replace_key, may_delete)
    had_key = existing_ca.has_private_key
    # A later certificate installed since the caller's check wins: the date rule is decided on the locked row
    if holds_later_certificate(existing_ca, cert, replace_cross=replace_cross):
        raise LaterCertificateHeld(later_certificate_held_message(existing_ca))
    if not holds_certificate(existing_ca, cert):
        refuse_compromised_ca_key(cert)

    former = stored_certificate(existing_ca)
    # A name given since the first import is the operator's: only one given now replaces it
    existing_ca.descr = name or existing_ca.descr or cert_info['cn']
    from services.ca import previous_certs
    previous_certs.keep(existing_ca, cert, previous_certs.IMPORTED, username)
    existing_ca.crt = base64.b64encode(cert_pem).decode('utf-8')
    if key_pem:
        existing_ca.prv = encrypted_prv
        existing_ca.hsm_key_id = None
    elif key_dropped:
        existing_ca.prv = None
        existing_ca.hsm_key_id = None
    existing_ca._key_change = None if not other_key else (
        'its private key was replaced' if had_key and key_pem else
        'its private key was removed' if key_dropped else 'it now certifies another key')
    existing_ca.issuer = cert_info['issuer']
    existing_ca.valid_from = cert_info['valid_from']
    existing_ca.valid_to = cert_info['valid_to']
    existing_ca.ski = cert_info.get('ski')
    leave_former_revocation(existing_ca, cert, former)
    existing_ca.serial_number = str(cert.serial_number)
    from services.ca import parent_confirmation
    parent_confirmation.settle_parent(existing_ca, cert)
    existing_ca.path_length = path_length_of(cert)
    # Deleted after its revocation and imported again, or renewed into a serial its parent revoked (#343)
    CAService.apply_persisted_revocation(existing_ca)
    from services.cabf import activation as cabf_activation
    cabf_activation.key_arrived(existing_ca, had_key=any(decided_on))
    return key_dropped


def _issuer_identity(cert, parents_by_name):
    """What identifies the authority that signed *cert* beyond its name, or None.

    ('key', SPKI) of the CA known to UCM whose key verifies the signature;
    else ('aki', key identifier) when the certificate names its issuer's key.
    Two parents may share a name and differ by key (#347 review).
    """
    from utils.cert_issuer import certificate_signed_by
    name = cert.issuer.rfc4514_string()
    if name not in parents_by_name:
        from models import CA
        parents = []
        for parent in CA.query.filter_by(subject=name).all():
            if not parent.crt:
                continue
            try:
                parents.append(x509.load_pem_x509_certificate(base64.b64decode(parent.crt), default_backend()))
            except Exception:
                continue
        parents_by_name[name] = parents
    for parent_cert in parents_by_name[name]:
        try:
            if certificate_signed_by(cert, parent_cert):
                return ('key', _spki_of(parent_cert))
        except Exception:
            continue
    try:
        aki = cert.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier).value.key_identifier
    except x509.ExtensionNotFound:
        aki = None
    return ('aki', aki) if aki else None


def _same_issuer(stored_cert, cert, parents_by_name):
    """Whether *stored_cert* and *cert* were issued by the same authority.

    Same name first. Then, when either certificate verifies against a parent
    known to UCM, the other must verify against that same parent: every
    known parent was tried on both, so a certificate that verifies against
    none, whether it carries an authority key identifier or not, was signed
    by a different key. When neither verifies against a known parent, two
    authority key identifiers are compared; when one or both certificates
    carry none, the name is all there is: same issuer.
    """
    if stored_cert.issuer != cert.issuer:
        return False
    stored_id = _issuer_identity(stored_cert, parents_by_name)
    new_id = _issuer_identity(cert, parents_by_name)
    if (stored_id is not None and stored_id[0] == 'key') or (new_id is not None and new_id[0] == 'key'):
        return stored_id == new_id
    if stored_id is None or new_id is None:
        return True
    return stored_id[1] == new_id[1]


def _signed_by_held_ca(cert):
    """None when UCM holds no CA named as *cert*'s issuer, else whether one of them signed it."""
    from models import CA
    from utils.cert_issuer import certificate_signed_by
    held = [ca for ca in CA.query.filter(CA.subject == cert.issuer.rfc4514_string()).all() if ca.crt]
    if not held:
        return None
    for ca in held:
        try:
            if certificate_signed_by(cert, x509.load_pem_x509_certificate(base64.b64decode(ca.crt))):
                return True
        except Exception:
            continue
    return False


def _would_replace_valid_certificate(stored, new, any_validity=False):
    """Of one key (the caller checked): a self-signed certificate replaced by another is a
    cross-certificate, and so is any other with *any_validity* (explicit attach or refuse).
    Otherwise two unexpired certificates are one when their issuers' names differ, or when a
    held CA of that name exists and none of them signed the new one (another hierarchy's
    homonym); the same name with an unknown or held new key is a root rollover."""
    if is_self_signed(new):
        return False
    if is_self_signed(stored) or any_validity:
        return True
    now = datetime.now(timezone.utc)
    if stored.not_valid_after_utc <= now or new.not_valid_after_utc <= now:
        return False
    return stored.issuer != new.issuer or _signed_by_held_ca(new) is False


def refused_as_cross_certificate(record, stored, new, replace_cross=False, any_validity=False):
    """Whether installing *new* over *record*'s *stored* certificate is refused as a
    cross-certificate. ``replace_cross`` lets an intermediate be overwritten, a revoked
    ancestor (not a looping chain) makes the old certificate not worth keeping."""
    if not _would_replace_valid_certificate(stored, new, any_validity):
        return False
    if is_self_signed(stored):
        return True
    if replace_cross:
        return False
    return any_validity or getattr(record, 'chain_revocation', None) != 'revoked'


def _select_existing(candidates, cert, kind, replace_cross=False, any_validity=False):
    """Among *candidates*, the records sharing the certificate's names, the
    one the certificate belongs to; None when there is none (#347 review).

    The record holding the certificate's key wins: the very same certificate
    first, then the one whose certificate has the same issuer, name and key
    of the issuer (a cross-signed CA holds the same key under several
    issuers, and two issuers may share a name), then the single record
    holding the key. A renewed certificate thus lands on its own record, not
    on a homonym that happened to come first. Without a key link a single
    candidate is the record being re-keyed; several cannot be told apart,
    and the import is refused rather than applied to whichever the database
    returned.
    """
    if not candidates:
        return None
    try:
        wanted = _spki_of(cert)
    except Exception:
        raise ValueError('Unsupported public key algorithm in the certificate')
    parents_by_name = {}
    same_key, same_issuer, exact, full = [], [], [], []
    for record in candidates:
        stored_cert, spki = _record_identity(record)
        if stored_cert is not None:
            full.append(record)
        if spki != wanted:
            continue
        same_key.append(record)
        if stored_cert is None or not _same_issuer(stored_cert, cert, parents_by_name):
            continue
        same_issuer.append(record)
        if stored_cert.serial_number == cert.serial_number:
            exact.append(record)
    if exact:
        # A CA waiting for this certificate wins over a keyless copy of it (#504)
        if kind == 'CA' and not any(r.has_private_key for r in exact):
            waiting = [r for r in same_key if r not in exact and r.has_private_key and ca_awaits_certificate(r, cert)]
            if len(waiting) == 1:
                return waiting[0]
        return exact[0]
    if len(same_issuer) == 1:
        return same_issuer[0]
    if same_issuer:
        raise AmbiguousImportTarget(
            f"{len(same_issuer)} existing {kind}s share this subject, hold this "
            f"certificate's key and were issued under the same issuer name, which "
            f"does not tell them apart; the record to update cannot be determined")
    if len(same_key) == 1:
        stored_cert, _ = _record_identity(same_key[0])
        if kind == 'CA' and stored_cert is not None and refused_as_cross_certificate(
                same_key[0], stored_cert, cert, replace_cross, any_validity):
            raise CrossCertificateImport(
                f"This certificate re-certifies the key of the {kind} "
                f"'{getattr(same_key[0], 'descr', '')}' under another issuer "
                f"(a cross-certificate); importing it would replace the certificate that record "
                f"holds, so it is refused", record=same_key[0])
        return same_key[0]
    if same_key:
        raise AmbiguousImportTarget(
            f"{len(same_key)} existing {kind}s share this subject and hold this "
            f"certificate's key, none under this certificate's issuer; the record "
            f"to update cannot be determined")
    # No record holds this key. A single record holding a certificate is the
    # one being re-keyed; a record still waiting for its certificate is known
    # by its key alone and cannot be re-keyed, so the certificate is a new one
    if not full:
        return None
    if len(full) == 1:
        return full[0]
    raise AmbiguousImportTarget(
        f"{len(full)} existing {kind}s share this subject and none holds this "
        f"certificate's key; the record to update cannot be determined")


def install_on_pending_ca(ca, cert_pem, username, *, encrypted_prv=None, name=None, description=None, tag=None,
                          replace_cross=False, deferred=None, refuse_earlier=False):
    """Install *cert_pem* on a CA waiting for its certificate, or holding an
    outstanding renewal request, through the same path as the dedicated
    upload (key match, validity, chain to the issuer, activation, the
    request fulfilled), and emit the lifecycle event.

    A key that arrived with the certificate (already checked to be its own)
    becomes the record's when it holds none, as after a restore without
    keys. Returns (ca_dict, warnings, superseded); raises ValueError with a
    user-safe message when the certificate is refused (#347 review).
    With *deferred* the caller owns the transaction, as complete_external_ca has it.
    The key and the labels are written under the CA row lock only; CertificateAlreadyHeld when the
    locked row already holds this certificate, nothing written.
    """
    from services.ca_service import CAService
    from services.webhook_service import emit_ca_updated
    from services.audit_service import AuditService
    from services.ca import labels as ca_labels
    had_key = ca.has_private_key
    arriving = encrypted_prv if encrypted_prv and not ca.prv and not ca.hsm_key_id else None
    changed = []

    def apply_labels(locked):
        # Written under the lock, after every refusal: nothing to undo in a caller's shared transaction
        old_labels = (locked.descr, locked.description, locked.tag)
        locked.descr = name or locked.descr
        locked.description = description or locked.description
        locked.tag = tag or locked.tag
        changed.extend(ca_labels.changes(*old_labels, locked))
    ca, warnings, superseded = CAService.complete_external_ca(
        ca, cert_pem, username=username, replace_cross=replace_cross, had_key=had_key, deferred=deferred,
        refuse_earlier=refuse_earlier, arriving_prv=arriving, before_install=apply_labels)
    if deferred is not None:
        if changed:
            deferred.note_audit('ca_updated', 'ca', ca.id, ca.descr,
                           ca_labels.audit_details(f'CA {ca.descr} labelled at import', changed))
        deferred.after_commit(lambda: emit_ca_updated(ca.to_dict(), actor=username,
                                                      changes={'certificate': 'installed'}))
        return ca.to_dict(), warnings, superseded
    if changed:
        AuditService.log_action(action='ca_updated', resource_type='ca', resource_id=ca.id,
                                resource_name=ca.descr, success=True,
                                details=ca_labels.audit_details(f'CA {ca.descr} labelled at import', changed))
    # Snapshot before emit: subscribers may commit and expire the instance
    ca_dict = ca.to_dict()
    emit_ca_updated(ca_dict, actor=username, changes={'certificate': 'installed'})
    return ca_dict, warnings, superseded


def _awaited_spki(record):
    """The public key a CA waits for a certificate of: its outstanding request's, else its
    stored key's, else the cached public key of its HSM key. Never asks the HSM."""
    stored = record.csr
    if stored:
        try:
            pem = stored.encode('utf-8') if stored.startswith('-----BEGIN') else base64.b64decode(stored)
            return _spki_of(x509.load_pem_x509_csr(pem, default_backend()))
        except Exception:
            pass
    if record.prv:
        try:
            from utils.key_codec import load_pem_bytes
            key = serialization.load_pem_private_key(
                load_pem_bytes(record.prv, context=f"CA {record.id}"), password=None)
            return _spki(key.public_key())
        except Exception:
            pass
    cached = getattr(getattr(record, 'hsm_key', None), 'public_key_pem', None)
    if cached:
        try:
            return _spki(serialization.load_pem_public_key(cached.encode() if isinstance(cached, str) else cached))
        except Exception:
            pass
    return None


def find_pending_ca_for_certificate(cert, scope=None):
    """The CA waiting for *cert* (ca_awaits_certificate: pending, or holding a renewal request and
    a certificate whose notBefore is earlier than *cert*'s) whose request key is the
    certificate's, or None (#504).

    Found by the key alone, as find_pending_csr_for_certificate: the signer
    may change the subject. A CA outside *scope* (a scope_of answer, every CA
    when None) is neither returned nor counted. AmbiguousImportTarget when
    several CAs wait for this key.
    """
    from sqlalchemy import and_, or_
    from models import CA
    from auth.ca_scope import ALL, covers
    scope = ALL if scope is None else scope
    waiting = CA.query.filter(or_(CA.crt.is_(None), CA.crt == '',
                                  and_(CA.csr.isnot(None), CA.csr != ''))).order_by(CA.id).all()
    found = [record for record in waiting if covers(scope, record.id) and ca_awaits_certificate(record, cert)]
    if len(found) > 1:
        raise AmbiguousImportTarget(
            f"{len(found)} CAs waiting for a certificate hold this certificate's key; "
            f"the one to complete cannot be determined")
    return found[0] if found else None


KEYLESS_DUPLICATE = 'keyless_duplicate_ca'


def keyless_duplicate_warnings(ca, scope=None):
    """``(texts, details)`` naming each other CA that holds *ca*'s certificate without a
    key: a copy an earlier import made beside the CA waiting for it (#504), left for the
    operator to delete. Only CAs of *scope* (read:cas, every CA when None) are named."""
    from models import CA
    from auth.ca_scope import ALL, covers
    scope = ALL if scope is None else scope
    stored = _record_identity(ca)[0] if ca.crt else None
    if stored is None:
        return [], []
    der = stored.public_bytes(serialization.Encoding.DER)
    texts, details = [], []
    for row in CA.query.filter(CA.id != ca.id, CA.serial_number == str(stored.serial_number)).order_by(CA.id):
        if row.has_private_key or not covers(scope, row.id):
            continue
        held = _record_identity(row)[0] if row.crt else None
        if held is None or held.public_bytes(serialization.Encoding.DER) != der:
            continue
        text = (f'CA "{row.descr}" (ID {row.id}) holds the same certificate without its key: '
                f'it is a duplicate left by an earlier import and can be deleted')
        texts.append(text)
        details.append({'code': KEYLESS_DUPLICATE, 'ca_id': ca.id, 'duplicate_id': row.id,
                        'duplicate_name': row.descr, 'message': text})
    return texts, details


def find_existing_ca(cert_info, cert, replace_cross=False, any_validity=False):
    """
    The existing CA record *cert* belongs to, by subject, or None.
    Raises AmbiguousImportTarget when several CAs share the subject and
    the certificate's key does not single one out; CrossCertificateImport
    when it would overwrite a certificate that is valid (``replace_cross``
    allows that for an intermediate, never for a self-signed root).
    """
    from models import CA
    candidates = CA.query.filter_by(subject=cert_info['subject']).order_by(CA.id).all()
    return _select_existing(candidates, cert, 'CA', replace_cross=replace_cross, any_validity=any_validity)


CROSS_MODES = ('auto', 'attach', 'replace', 'refuse')


def cross_mode_from(value):
    """The requested cross_mode, 'auto' when absent, None when unknown."""
    mode = (value or 'auto').strip().lower() if isinstance(value, str) or value is None else None
    return mode if mode in CROSS_MODES else None


def find_existing_ca_for_import(cert_info, cert, cross_mode='auto', username='system'):
    """``(existing, attached)``: find_existing_ca, with a cross-certificate handled by *cross_mode*.

    ``auto`` attaches it to a self-signed root and refuses on an intermediate; ``attach``
    attaches on either; ``replace`` lets an intermediate be overwritten; ``refuse`` never
    touches the record. *attached* is ``(row, warnings)`` once the certificate was stored
    as a cross-certificate of *existing*; the caller commits."""
    try:
        return find_existing_ca(cert_info, cert, replace_cross=cross_mode == 'replace',
                                any_validity=cross_mode in ('refuse', 'attach')), None
    except CrossCertificateImport as e:
        record = e.record
        if cross_mode in ('refuse', 'replace') or record is None:
            raise
        stored = _record_identity(record)[0]
        if cross_mode == 'auto' and not (stored is not None and is_self_signed(stored)):
            raise
        from services.ca import cross_certs
        try:
            return record, cross_certs.attach_certificate(record, cert, username, commit=False)
        except cross_certs.CrossCertKeyCompromised as err:
            raise CAKeyCompromised(err.refusal) from err
        except cross_certs.CrossCertError as err:
            raise ImportConflict(err.message) from err


def ca_awaits_certificate(ca, cert):
    """The one rule for "this CA waits for *cert*" (#504): pending, or holding a certificate and a
    request; the awaited key is *cert*'s; a held certificate is older (notBefore strictly earlier)."""
    if ca.crt and not ca.csr:
        return False
    if _awaited_spki(ca) != _spki_of(cert):
        return False
    stored = _record_identity(ca)[0] if ca.crt else None
    return stored is None or cert.not_valid_before_utc > stored.not_valid_before_utc


def holds_certificate(ca, cert):
    """Whether *ca* holds this very certificate (same DER)."""
    stored = _record_identity(ca)[0] if ca.crt else None
    return stored is not None and stored.public_bytes(serialization.Encoding.DER) == \
        cert.public_bytes(serialization.Encoding.DER)


def keep_held_certificate(ca, *, name=None, description=None, tag=None, scope=None, username='system'):
    """The very certificate *ca* holds, imported again: key, request and chain stay as they are, only
    the labels given apply (audited and announced as ca.updated when they change), none on an offline
    CA, which an import does not change. Returns (data, error response or None)."""
    from services.audit_service import AuditService
    from services.ca import labels as ca_labels
    import logging
    from utils.db_transaction import safe_commit
    old_name, old_description, old_tag = ca.descr, ca.description, ca.tag
    if not ca.offline:
        ca.descr = name or ca.descr
        ca.description = description or ca.description
        ca.tag = tag or ca.tag
    changed = ca_labels.changes(old_name, old_description, old_tag, ca)
    if changed:
        ok, err = safe_commit(logging.getLogger(__name__), "Failed to update CA")
        if not ok:
            return None, err
        AuditService.log_action(action='ca_updated', resource_type='ca', resource_id=ca.id,
                                resource_name=ca.descr, success=True,
                                details=ca_labels.audit_details(f'CA {ca.descr} labelled at import', changed))
        # Subscribers learn of a relabelling as they learn of a PATCH; an unchanged CA announces nothing
        from services.webhook_service import emit_ca_updated
        labels = {'name': (old_name, ca.descr), 'description': (old_description, ca.description),
                  'tag': (old_tag, ca.tag)}
        emit_ca_updated(ca.to_dict(), actor=username,
                        changes={k: new for k, (old, new) in labels.items() if (old or '') != (new or '')})
    duplicates, duplicate_details = keyless_duplicate_warnings(ca, scope)
    return {**ca.to_dict(), 'warnings': duplicates, 'warning_details': duplicate_details}, None


def holds_later_certificate(ca, cert, *, replace_cross=False):
    """Whether *ca* holds another certificate of *cert*'s key issued no earlier (#504): the one
    rule of ca_awaits_certificate, a held certificate is replaced only by a strictly later notBefore.
    *replace_cross* (an explicit cross_mode=replace) lets a certificate of another issuer through."""
    stored = _record_identity(ca)[0] if ca.crt else None
    if stored is None or _spki_of(stored) != _spki_of(cert):
        return False
    if replace_cross and not _same_issuer(stored, cert, {}):
        return False
    if stored.not_valid_before_utc != cert.not_valid_before_utc:
        return stored.not_valid_before_utc > cert.not_valid_before_utc
    return stored.serial_number != cert.serial_number


def later_certificate_held_message(ca):
    return (f'CA "{ca.descr}" (ID {ca.id}) already holds a certificate of this key '
            'issued no earlier than this one')


def attach_to_revoke(cert, username='system'):
    """``(ca, (row, warnings))`` once *cert*, another certificate of the compromised key of a CA held here, is
    attached to that CA, where it can be revoked; None when the usual rules decide. The caller commits."""
    from models import CA
    from services.ca import cross_certs
    from utils.cert_issuer import self_signed_first
    try:
        compromised_keys.refuse_compromised_certificate(cert)
        return None
    except compromised_keys.CompromisedKey:
        pass
    if is_self_signed(cert):
        return None
    try:
        wanted = _spki_of(cert)
    except Exception:  # noqa: BLE001 - an unsupported key: the usual rules name it
        return None
    held = [ca for ca in CA.query.filter_by(subject=cert.subject.rfc4514_string()).order_by(CA.id)
            if ca.crt and _record_identity(ca)[1] == wanted]
    if not held or any(holds_certificate(ca, cert) for ca in held):
        return None
    ca = self_signed_first(held)[0]
    if not cross_certs.left_to_revoke(ca, cert):
        return None
    try:
        return ca, cross_certs.attach_certificate(ca, cert, username, commit=False)
    except cross_certs.CrossCertError as err:
        conflict = ImportConflict(err.message)
        conflict.held = err.holder
        raise conflict from err


def resolve_ca_import_target(cert_info, cert, cross_mode='auto', username='system'):
    """find_existing_ca_for_import, where the CA waiting for this certificate's key wins over a
    subject match: the signer may move the subject onto a keyless copy or a homonym (#504)."""
    left = attach_to_revoke(cert, username) if cross_mode != 'refuse' else None
    if left:
        return left
    try:
        existing, attached = find_existing_ca_for_import(cert_info, cert, cross_mode, username)
    except AmbiguousImportTarget:
        waiting = find_pending_ca_for_certificate(cert)
        if waiting is None:
            raise
        return waiting, None
    if attached:
        return existing, attached
    if existing is not None and ca_awaits_certificate(existing, cert):
        return existing, None
    return find_pending_ca_for_certificate(cert) or existing, None


def find_existing_certificate(cert_info, cert):
    """
    The existing certificate record *cert* belongs to, by subject + issuer,
    or None. Raises AmbiguousImportTarget when several records share them
    and the certificate's key does not single one out.
    """
    from models import Certificate
    candidates = Certificate.query.filter_by(
        subject=cert_info['subject'],
        issuer=cert_info['issuer']
    ).order_by(Certificate.id).all()
    from services.cert.versions import certificate_digest
    digest = cert.fingerprint(hashes.SHA256()).hex()
    # An earlier version is only that very certificate: anything else belongs to its record
    held = next((c for c in candidates if c.version_of_id and certificate_digest(c.crt) == digest), None)
    return held or _select_existing([c for c in candidates if not c.version_of_id], cert, 'certificate')


def pending_csrs_by_key() -> dict:
    """The pending CSR records of the instance by public key (SPKI), the newest first; a request nobody
    can read is left out."""
    from models import Certificate
    from auth.ca_scope import ALL
    from utils.cert_status import pending_requests
    found = {}
    for record in pending_requests(scope=ALL).order_by(Certificate.id.desc()).all():
        try:
            stored = record.csr
            csr_pem = stored.encode('utf-8') if stored.startswith('-----BEGIN') else base64.b64decode(stored)
            spki = _spki_of(x509.load_pem_x509_csr(csr_pem, default_backend()))
        except Exception:
            continue
        found.setdefault(spki, []).append(record)
    return found


def find_pending_csr_for_certificate(cert, pending=None):
    """
    The pending CSR record (request stored, no certificate yet) whose public
    key is this certificate's, or None (#341).

    A certificate issued by an external CA for a CSR generated here has an
    issuer the CSR record never had, so subject/issuer matching cannot find
    it; the key pair is the one thing the two share. *pending*: ``pending_csrs_by_key``
    already read, for a caller asking for many certificates.
    """
    wanted = _spki_of(cert)
    found = (pending_csrs_by_key() if pending is None else pending).get(wanted, ())
    return next((record for record in found if not _issued_for_request(record.csr, cert)), None)


def _issued_for_request(stored_csr, cert):
    """Whether a row already holds this very certificate for the same request:
    a request put back to be signed again (#389) shares that certificate's key,
    and importing the certificate again must not complete it."""
    from models import Certificate
    from auth.ca_scope import ALL
    from utils.cert_status import signed_requests
    der = cert.public_bytes(serialization.Encoding.DER)
    for row in signed_requests(scope=ALL).filter(Certificate.csr == stored_csr).all():
        try:
            pem = row.crt.encode('utf-8') if row.crt.startswith('-----BEGIN') else base64.b64decode(row.crt)
            issued = x509.load_pem_x509_certificate(pem, default_backend())
        except Exception:
            continue
        if issued.public_bytes(serialization.Encoding.DER) == der:
            return True
    return False


def serialize_cert_to_pem(cert):
    """Serialize certificate to PEM format"""
    return cert.public_bytes(serialization.Encoding.PEM)


def serialize_key_to_pem(private_key):
    """Serialize private key to PEM format (unencrypted)"""
    if not private_key:
        return None
    return private_key_to_pem(private_key)


def finish_cross_attach(ca, attached, username):
    """Commit a cross-certificate attached by an import and announce it; returns the response data."""
    from models import db
    from services.ca import cross_certs
    row, warnings = attached
    db.session.commit()
    cross_certs.announce(ca, 'attached', row, username)
    return {**ca.to_dict(), 'cross_certificate': row.to_dict(), 'warnings': warnings}
