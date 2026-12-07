"""What a CA in the CA/Browser Forum mode checks before its key signs (#483).

``inspect_signature`` receives the bytes the key is about to sign. A TBSCertificate is checked
natively for what a linter cannot see (the CA's key and digest, the issuer bytes, the AKI, the
date of issuance, the key UCM generated), then linted under a static signature; anything else
(CRL, OCSP response, CMS) is left to the caller.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Tuple

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, ExtensionOID

from . import context, lint, schedule, weak_keys
from .errors import Requirement
from .names import is_single_label

RSA_ENCRYPTION = '1.2.840.113549.1.1.1'
EC_PUBLIC_KEY = '1.2.840.10045.2.1'
# Named curve -> the only digest it signs with (BR 7.1.3.2.2)
CURVE_DIGESTS = {'secp256r1': 'sha256', 'secp384r1': 'sha384', 'secp521r1': 'sha512'}
CURVE_OIDS = {'1.2.840.10045.3.1.7': 'secp256r1', '1.3.132.0.34': 'secp384r1', '1.3.132.0.35': 'secp521r1'}
RSA_DIGESTS = ('sha256', 'sha384', 'sha512')
MIN_RSA_BITS = 2048
SERIAL_MIN_BITS = 64  # BR 7.1.2: 64 bits from a CSPRNG, so a serial below 2**63 was not drawn that way
SERIAL_LIMIT = 2 ** 159


@dataclass(frozen=True)
class IssuerFacts:
    """The issuing CA as the check needs it: its subject bytes and SKI (None: a root signing itself);
    *root*: the issuing CA is a root, whose key signs on an operator's command only (BR 4.3.1.1, 6.1.7)."""
    subject_der: Optional[bytes]
    ski: Optional[bytes]
    root: bool = False

    @classmethod
    def of_certificate(cls, certificate: x509.Certificate) -> 'IssuerFacts':
        from asn1crypto import x509 as asn1_x509
        from cryptography.hazmat.primitives import serialization
        raw = asn1_x509.Certificate.load(certificate.public_bytes(serialization.Encoding.DER))
        try:
            ski = certificate.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_KEY_IDENTIFIER).value.digest
        except x509.ExtensionNotFound:
            ski = None
        return cls(raw['tbs_certificate']['subject'].dump(), ski)


SELF_SIGNED = IssuerFacts(None, None)


def der_parser():
    """(pyasn1 DER decoder, rfc5280 module); CabfRefused when either is missing: a SEQUENCE that
    cannot be parsed may be a certificate or a CRL, and is never signed unchecked."""
    try:
        from pyasn1.codec.der import decoder
        from pyasn1_alt_modules import rfc5280
    except ImportError as exc:
        from .errors import CabfRefused
        raise CabfRefused([Requirement(lint.LINT_SECTION, 'cabf.lint_unavailable',
                                       f'the DER parser of the certificate linter is not installed ({exc}): '
                                       'nothing is signed unchecked')]) from exc
    return decoder, rfc5280


def _parse_tbs(data: bytes):
    """(pyasn1 TBSCertificate, asn1crypto TbsCertificate) when *data* is exactly one, else None."""
    if not data or data[0] != 0x30:
        return None
    decoder, rfc5280 = der_parser()
    try:
        decoded, rest = decoder.decode(data, asn1Spec=rfc5280.TBSCertificate())
    except Exception:  # noqa: BLE001 - not a TBSCertificate: a CRL, an OCSP response, CMS attributes
        return None
    if rest:
        return None
    from asn1crypto import x509 as asn1_x509
    return asn1_x509.TbsCertificate.load(data)


def is_tbs_certificate(data: bytes) -> bool:
    return _parse_tbs(data) is not None


# ---- the CA's own key and the signature it is asked for ---------------------------------------

def ca_key_violations(public_key) -> List[Requirement]:
    """The CA's key (BR 6.1.5, 6.1.6, 6.1.1.3): RSA of 2048 bits or more in whole bytes, or P-256,
    P-384, P-521, and no known weak key."""
    if isinstance(public_key, rsa.RSAPublicKey):
        bits = public_key.key_size
        if bits < MIN_RSA_BITS or bits % 8:
            return [Requirement('6.1.5', 'cabf.ca_key_rsa_size',
                                f'the CA key is RSA-{bits}: at least 2048 bits, a multiple of 8', {'bits': bits})]
        return weak_keys.public_key_violations(public_key, 'ca_key')
    if isinstance(public_key, ec.EllipticCurvePublicKey):
        if public_key.curve.name not in CURVE_DIGESTS:
            return [Requirement('6.1.5', 'cabf.ca_key_curve',
                                f'the CA key is on curve {public_key.curve.name}: P-256, P-384 or P-521 only',
                                {'curve': public_key.curve.name})]
        return weak_keys.public_key_violations(public_key, 'ca_key')
    return [Requirement('6.1.5', 'cabf.ca_key_algorithm',
                        f'the CA key is {type(public_key).__name__}: RSA or ECDSA (P-256, P-384, P-521) only',
                        {'algorithm': type(public_key).__name__})]


def signature_violations(public_key, padding_alg, algorithm) -> List[Requirement]:
    """The digest and padding the CA key is asked to sign with (BR 7.1.3.2)."""
    if isinstance(public_key, ec.EllipticCurvePublicKey):
        digest = getattr(getattr(algorithm, 'algorithm', None), 'name', None)
        wanted = CURVE_DIGESTS.get(public_key.curve.name)
        if wanted and digest != wanted:
            return [Requirement('7.1.3.2.2', 'cabf.ecdsa_digest',
                                f'a {public_key.curve.name} CA key signs with {wanted}, not {digest}',
                                {'curve': public_key.curve.name, 'wanted': str(wanted), 'digest': str(digest)})]
        return []
    if isinstance(public_key, rsa.RSAPublicKey):
        digest = getattr(algorithm, 'name', None)
        if digest not in RSA_DIGESTS:
            return [Requirement('7.1.3.2.1', 'cabf.rsa_digest',
                                f'an RSA CA key signs with SHA-256, SHA-384 or SHA-512, not {digest}',
                                {'digest': str(digest)})]
        if isinstance(padding_alg, padding.PSS):
            mgf = getattr(padding_alg, '_mgf', None)
            mgf_digest = getattr(getattr(mgf, '_algorithm', None), 'name', None)
            salt = getattr(padding_alg, '_salt_length', None)
            if mgf_digest != digest or salt != getattr(algorithm, 'digest_size', None):
                return [Requirement('7.1.3.2.1', 'cabf.rsa_pss_parameters',
                                    'RSASSA-PSS takes MGF1 over the same digest and a salt as long as it')]
        elif not isinstance(padding_alg, padding.PKCS1v15):
            return [Requirement('7.1.3.2.1', 'cabf.rsa_padding', 'RSA signs PKCS#1 v1.5 or RSASSA-PSS only')]
        return []
    return ca_key_violations(public_key)


# ---- the certificate ------------------------------------------------------------------------

def _ec_x(point: bytes) -> Optional[int]:
    """The x-coordinate of an encoded EC point (uncompressed or compressed), None if malformed."""
    if point[:1] == b'\x04' and len(point) % 2:
        return int.from_bytes(point[1:1 + len(point) // 2], 'big')
    if point[:1] in (b'\x02', b'\x03') and len(point) > 1:
        return int.from_bytes(point[1:], 'big')
    return None


def _subject_key_violations(spki_der: bytes, subscriber: bool = True) -> List[Requirement]:
    """The certified key (BR 6.1.5, 6.1.6, 7.1.3.1, 6.1.1.3), from its encoded SubjectPublicKeyInfo; the key is
    read from the bytes, since pyca refuses to load an RSA exponent BR 6.1.6 refuses."""
    from pyasn1.codec.der import decoder
    from pyasn1.type import univ
    from pyasn1_alt_modules import rfc3279, rfc5280
    spki, _ = decoder.decode(spki_der, asn1Spec=rfc5280.SubjectPublicKeyInfo())
    oid = str(spki['algorithm']['algorithm'])
    params = spki['algorithm']['parameters']
    params = bytes(params) if params.isValue else b''
    if oid == RSA_ENCRYPTION:
        if params != b'\x05\x00':
            return [Requirement('7.1.3.1.1', 'cabf.spki_rsa_encoding', 'rsaEncryption takes NULL parameters')]
        try:
            numbers, _ = decoder.decode(spki['subjectPublicKey'].asOctets(), asn1Spec=rfc3279.RSAPublicKey())
            n, e = int(numbers['modulus']), int(numbers['publicExponent'])
        except Exception:  # noqa: BLE001
            return [Requirement('7.1.3.1.1', 'cabf.spki_rsa_encoding', 'the RSA public key does not parse')]
        bits = n.bit_length()
        if bits < MIN_RSA_BITS or bits % 8:
            return [Requirement('6.1.5', 'cabf.key_rsa_size',
                                f'RSA-{bits} key: at least 2048 bits, a multiple of 8', {'bits': bits})]
        return weak_keys.rsa_violations(n, e, 'key', subscriber)
    if oid == EC_PUBLIC_KEY:
        try:
            curve = str(decoder.decode(params, asn1Spec=univ.ObjectIdentifier())[0])
        except Exception:  # noqa: BLE001 - explicit or implicit curve parameters
            curve = None
        if curve not in CURVE_OIDS:
            return [Requirement('7.1.3.1.2', 'cabf.key_curve',
                                'ECDSA keys are on P-256, P-384 or P-521, named by their OID')]
        x = _ec_x(spki['subjectPublicKey'].asOctets())
        return [] if x is None else weak_keys.ec_violations(x, CURVE_OIDS[curve])
    return [Requirement('6.1.5', 'cabf.key_algorithm',
                        f'key algorithm {oid}: RSA (rsaEncryption) or ECDSA (P-256, P-384, P-521) only',
                        {'oid': str(oid)})]


def _ekus(certificate: x509.Certificate):
    try:
        return set(certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value)
    except x509.ExtensionNotFound:
        return None


def _dns_names(certificate: x509.Certificate) -> List[str]:
    try:
        san = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return []
    return san.get_values_for_type(x509.DNSName)


def _is_ca(certificate: x509.Certificate) -> bool:
    try:
        return bool(certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
    except x509.ExtensionNotFound:
        return False


def _self_signed(tbs, signer_public_key) -> bool:
    """A root signing its own certificate: issuer and subject bytes equal, the signer's key certified."""
    return tbs['issuer'].dump() == tbs['subject'].dump() and \
        tbs['subject_public_key_info'].dump() == context.spki_der(signer_public_key)


def certificate_violations(certificate: x509.Certificate, tbs, issuer: IssuerFacts,
                           now: datetime, self_signed: bool = False) -> List[Requirement]:
    """What pkilint cannot see in a certificate: serial (BR 7.1), issuer bytes (BR 7.1.4.1), AKI
    (BR 7.1.2.11.1), validity by date of issuance (BR 6.3.2), a key UCM generated (BR 6.1.1.3), a
    certificate the BR have no profile for (BR 7.1.2)."""
    # The Debian lists bound the RSA sizes of a subscriber's key (BR 6.1.1.3), not a CA's
    out = _subject_key_violations(tbs['subject_public_key_info'].dump(), subscriber=not _is_ca(certificate))
    serial = certificate.serial_number
    if serial < 2 ** (SERIAL_MIN_BITS - 1) or serial >= SERIAL_LIMIT:
        out.append(Requirement('7.1.2.7', 'cabf.serial_number',
                               'the serial number is positive, below 2^159, with 64 bits from a CSPRNG'))
    issuer_der = issuer.subject_der if issuer.subject_der is not None else tbs['subject'].dump()
    if tbs['issuer'].dump() != issuer_der:
        out.append(Requirement('7.1.4.1', 'cabf.issuer_name_bytes',
                               'the issuer is byte for byte the subject of the issuing CA certificate'))
    if not self_signed:  # a root's AKI is optional (RFC 5280 4.2.1.1)
        try:
            aki = certificate.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier).value
        except x509.ExtensionNotFound:
            aki = None
        if aki is None or aki.key_identifier is None or aki.authority_cert_issuer is not None \
                or aki.authority_cert_serial_number is not None or issuer.ski is None \
                or aki.key_identifier != issuer.ski:
            out.append(Requirement('7.1.2.11.1', 'cabf.authority_key_identifier',
                                   'authorityKeyIdentifier holds keyIdentifier alone, the issuing CA\'s SKI'))
    if _is_ca(certificate):
        return out
    ekus = _ekus(certificate)
    if ekus == {ExtendedKeyUsageOID.OCSP_SIGNING}:
        return out  # a delegated OCSP responder (BR 7.1.2.8), linted on its own profile
    ekus = ekus or set()
    tls = ExtendedKeyUsageOID.SERVER_AUTH in ekus or ExtendedKeyUsageOID.ANY_EXTENDED_KEY_USAGE in ekus
    if ExtendedKeyUsageOID.SERVER_AUTH not in ekus:
        out.append(Requirement('7.1.2', 'cabf.not_tls_server_certificate',
                               'a CA in CA/Browser Forum mode issues TLS server certificates only (serverAuth); '
                               'other certificates belong under a non-TLS subordinate CA (BR 7.1.2.3)'))
    if tls and context.is_ucm_generated(tbs['subject_public_key_info'].dump()):
        out.append(Requirement('6.1.1.3', 'cabf.ca_generated_key',
                               'a TLS server certificate never certifies a key pair the CA generated: '
                               'the subscriber generates its key and sends a CSR'))
    # A one-label name ends with no registered TLD: an Internal Name the linter lets through
    for name in _dns_names(certificate):
        if is_single_label(name):
            out.append(Requirement('4.2.2', 'cabf.internal_domain_name',
                                   f'{name} is an Internal Name: it does not end with a registered TLD',
                                   {'name': name}))
    not_before = certificate.not_valid_before_utc.replace(tzinfo=None)
    not_after = certificate.not_valid_after_utc.replace(tzinfo=None)
    limit = schedule.validity_excess(not_before, not_after, now)
    if limit is not None:
        out.append(Requirement('6.3.2', 'cabf.validity_period',
                               f'a subscriber certificate issued on {now:%Y-%m-%d} lasts at most {limit} days, '
                               'notBefore and notAfter included', {'date': f'{now:%Y-%m-%d}', 'limit': limit}))
    return out


def _utc_now() -> datetime:
    from utils.datetime_utils import utc_now
    return utc_now()


def _inspect(tbs_der: bytes, tbs, issuer: IssuerFacts, signer_public_key, now):
    der = lint.certificate_with_static_signature(tbs_der, tbs['signature'].dump(), signer_public_key)
    self_signed = _self_signed(tbs, signer_public_key)
    try:
        certificate = x509.load_der_x509_certificate(der)
        now = now or _utc_now()
        violations = certificate_violations(certificate, tbs, issuer, now, self_signed)
        from . import issuance
        violations += issuance.violations(certificate, issuer, now, self_signed)
    except ValueError as exc:
        return [Requirement('7.1', 'cabf.unreadable_certificate', f'the certificate does not parse: {exc}',
                            {'detail': str(exc)})], []
    errors, notices = lint.lint(der)
    if self_signed:
        # The linter proves self-signature by verifying it, which a static signature cannot pass
        errors = [e for e in errors if e.code not in lint.SELF_SIGNATURE_FINDINGS]
    return violations + errors, notices


def inspect_certificate(tbs_der: bytes, issuer: IssuerFacts, signer_public_key,
                        now: Optional[datetime] = None) -> Tuple[List[Requirement], List[Requirement]]:
    """(violations, notices) of the TBSCertificate *tbs_der* signed by *signer_public_key*."""
    tbs = _parse_tbs(tbs_der)
    if tbs is None:
        return [Requirement('7.1', 'cabf.not_a_certificate', 'the bytes to sign are not a TBSCertificate')], []
    return _inspect(tbs_der, tbs, issuer, signer_public_key, now)


def inspect_signature(data: bytes, issuer: IssuerFacts, signer_public_key, padding_alg, algorithm,
                      now: Optional[datetime] = None):
    """(violations, notices) of a signature over *data*; (None, None) when *data* is no TBSCertificate."""
    tbs = _parse_tbs(data)
    if tbs is None:
        return None, None
    violations, notices = _inspect(data, tbs, issuer, signer_public_key, now)
    # The CA's own key, weak or not, is checked at each signature: a restore skips the activation
    return (signature_violations(signer_public_key, padding_alg, algorithm)
            + weak_keys.public_key_violations(signer_public_key) + violations), notices


def request_key_violations(csr: x509.CertificateSigningRequest) -> List[Requirement]:
    """The key of a CSR (BR 6.1.5, 6.1.6, 7.1.3.1, 6.1.1.3), as encoded there (an RSA-PSS key would be
    re-encoded otherwise)."""
    from asn1crypto import csr as asn1_csr
    from cryptography.hazmat.primitives import serialization
    request = asn1_csr.CertificationRequest.load(csr.public_bytes(serialization.Encoding.DER))
    return _subject_key_violations(request['certification_request_info']['subject_pk_info'].dump())
