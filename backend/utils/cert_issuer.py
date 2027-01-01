"""Cryptographic issuer check for X.509 certificates.

A certificate names its issuer by DN, and two CAs can carry the same DN (a
decoy root imported under a parent's name, a re-keyed root), so anything
that resolves "the CA that issued this certificate" must check the
signature with the candidate's key, not the name (#343 review).
"""
import base64
import logging

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import dsa, ec, ed448, ed25519, padding, rsa

from utils import key_algorithms
from utils.signature_check import key_refusal


logger = logging.getLogger(__name__)


class UnsupportedIssuerKey(Exception):
    """The candidate issuer's key type cannot be verified here."""


def verify_certificate_signature(cert: x509.Certificate, public_key) -> None:
    """Verify *cert*'s signature with *public_key*, RSA-PSS included.

    Raises InvalidSignature on a bad signature and UnsupportedIssuerKey when
    the key type is not one this can check."""
    try:
        cert.signature_hash_algorithm
    except UnsupportedAlgorithm as e:
        raise UnsupportedIssuerKey(f"signature algorithm cannot be checked: {e}") from e
    refusal = key_refusal(public_key)
    if refusal:
        raise UnsupportedIssuerKey(refusal)  # not checked, so not disproved: a stored chain keeps its CA
    if isinstance(public_key, rsa.RSAPublicKey):
        params = getattr(cert, 'signature_algorithm_parameters', None)
        public_key.verify(
            cert.signature, cert.tbs_certificate_bytes,
            params if isinstance(params, padding.PSS) else padding.PKCS1v15(),
            cert.signature_hash_algorithm,
        )
    elif isinstance(public_key, ec.EllipticCurvePublicKey):
        public_key.verify(
            cert.signature, cert.tbs_certificate_bytes,
            ec.ECDSA(cert.signature_hash_algorithm),
        )
    elif isinstance(public_key, dsa.DSAPublicKey):
        public_key.verify(
            cert.signature, cert.tbs_certificate_bytes,
            cert.signature_hash_algorithm,
        )
    elif isinstance(public_key, (ed25519.Ed25519PublicKey, ed448.Ed448PublicKey)):
        public_key.verify(cert.signature, cert.tbs_certificate_bytes)
    elif key_algorithms.family_for_public_key(public_key) == 'ML-DSA':
        # RFC 9881: pure ML-DSA over the TBS, under the OID of the key's own parameter set
        if key_algorithms.label_for_signature_oid(cert.signature_algorithm_oid) != \
                key_algorithms.label_for_public_key(public_key):
            raise InvalidSignature('signature algorithm does not match the ML-DSA key')
        public_key.verify(cert.signature, cert.tbs_certificate_bytes)
    else:
        raise UnsupportedIssuerKey(f"unsupported issuer key type {type(public_key).__name__}")


def certificate_signed_by(cert: x509.Certificate, issuer: x509.Certificate) -> bool:
    """Whether *cert*'s signature verifies with *issuer*'s public key.

    Raises UnsupportedIssuerKey when the key type is not one this can check,
    so a caller never reads "unverifiable" as "not the issuer" (an unknown key
    type would otherwise drop the CA out of its chain and its revocation,
    #343 review)."""
    try:
        try:
            issuer_key = issuer.public_key()
        except UnsupportedAlgorithm as e:
            raise UnsupportedIssuerKey(f"issuer key cannot be loaded: {e}") from e
        verify_certificate_signature(cert, issuer_key)
    except UnsupportedIssuerKey:
        raise
    except Exception:
        return False
    return True


VERIFIED, INVALID, UNVERIFIABLE = 'verified', 'invalid', 'unverifiable'


def signature_verdict(cert: x509.Certificate, issuer: x509.Certificate):
    """``(VERIFIED | INVALID | UNVERIFIABLE, algorithm)``: whether *issuer*'s key signed *cert*.

    Only UNVERIFIABLE (a key or signature type this cannot check) names the algorithm;
    it never stands for INVALID, which no confirmation can override."""
    try:
        return (VERIFIED if certificate_signed_by(cert, issuer) else INVALID), None
    except UnsupportedIssuerKey:
        return UNVERIFIABLE, _unverifiable_algorithm(cert, issuer)


def signature_disproved(cert: x509.Certificate, issuer: x509.Certificate) -> bool:
    """Whether *issuer*'s key provably did not sign *cert*: only an InvalidSignature from a
    provider that approves the key. A provider error proves nothing, nor does a FIPS module
    refusing the key (its type, curve or size, known before the call): it rejects any signature."""
    try:
        key = issuer.public_key()
        signing_family, key_family = _signature_family(cert), _key_family(key)
        if signing_family and key_family and signing_family != key_family:
            # RFC 5280 4.1.1.2: the signature algorithm is the issuer key's; the types alone disprove it
            return True
        if _fips_module_refuses(key):
            return False
        verify_certificate_signature(cert, key)
    except InvalidSignature:
        return True
    except Exception:
        return False
    return False


def issued_by(cert: x509.Certificate, issuer: x509.Certificate) -> bool:
    """Whether *issuer*'s key signed *cert*; where the signature cannot be checked here, the names decide."""
    try:
        if certificate_signed_by(cert, issuer):
            return True
    except UnsupportedIssuerKey:
        pass
    return cert.issuer == issuer.subject and not signature_disproved(cert, issuer)


def _signature_family(cert):
    """Key family that makes *cert*'s signature algorithm, None when it is not one of those below."""
    from cryptography.x509.oid import SignatureAlgorithmOID as S
    oid = cert.signature_algorithm_oid
    for family, oids in (
            ('RSA', (S.RSA_WITH_MD5, S.RSA_WITH_SHA1, S.RSA_WITH_SHA224, S.RSA_WITH_SHA256, S.RSA_WITH_SHA384,
                     S.RSA_WITH_SHA512, S.RSA_WITH_SHA3_224, S.RSA_WITH_SHA3_256, S.RSA_WITH_SHA3_384,
                     S.RSA_WITH_SHA3_512, S.RSASSA_PSS)),
            ('EC', (S.ECDSA_WITH_SHA1, S.ECDSA_WITH_SHA224, S.ECDSA_WITH_SHA256, S.ECDSA_WITH_SHA384,
                    S.ECDSA_WITH_SHA512, S.ECDSA_WITH_SHA3_224, S.ECDSA_WITH_SHA3_256, S.ECDSA_WITH_SHA3_384,
                    S.ECDSA_WITH_SHA3_512)),
            ('DSA', (S.DSA_WITH_SHA1, S.DSA_WITH_SHA224, S.DSA_WITH_SHA256, S.DSA_WITH_SHA384, S.DSA_WITH_SHA512)),
            ('ED25519', (S.ED25519,)), ('ED448', (S.ED448,)), ('ML-DSA', (S.ML_DSA_44, S.ML_DSA_65, S.ML_DSA_87))):
        if oid in oids:
            return family
    return None


def _key_family(public_key):
    for cls, family in ((rsa.RSAPublicKey, 'RSA'), (ec.EllipticCurvePublicKey, 'EC'), (dsa.DSAPublicKey, 'DSA'),
                        (ed25519.Ed25519PublicKey, 'ED25519'), (ed448.Ed448PublicKey, 'ED448')):
        if isinstance(public_key, cls):
            return family
    return 'ML-DSA' if key_algorithms.family_for_public_key(public_key) == 'ML-DSA' else None


def _fips_module_refuses(public_key) -> bool:
    import fips_mode
    return fips_mode.enabled() and not key_algorithms.fips_approved_for_key(public_key)


def _unverifiable_algorithm(cert, issuer):
    from utils.foreign_algorithms import describe_public_key
    from utils.signature_label import signature_algorithm_label
    foreign = describe_public_key(issuer)
    if foreign is not None:
        return foreign['label']
    key = issuer.public_key()
    if isinstance(key, (rsa.RSAPublicKey, ec.EllipticCurvePublicKey, dsa.DSAPublicKey,
                        ed25519.Ed25519PublicKey, ed448.Ed448PublicKey)) \
            or key_algorithms.family_for_public_key(key) == 'ML-DSA':
        # A key this checks: the signature algorithm is what cannot be
        try:
            return signature_algorithm_label(cert)
        except Exception:
            return cert.signature_algorithm_oid.dotted_string
    return key_algorithms.label_for_public_key(key) or type(key).__name__.removesuffix('PublicKey')


def is_self_signed(cert: x509.Certificate) -> bool:
    """Whether the certificate is signed by its own key.

    A subordinate CA can carry the same DN as its issuer (a self-issued
    cross-certificate), so comparing subject and issuer is not enough to
    call it a root and stop walking the chain there (#343 review)."""
    if cert.subject != cert.issuer:
        return False
    try:
        return certificate_signed_by(cert, cert)
    except UnsupportedIssuerKey:
        # Unverifiable key (SLH-DSA, GOST): the DN match stands unless the key
        # identifiers say another key signed it
        aki, ski = authority_key_identifier_hex(cert), _subject_key_identifier_hex(cert)
        return aki is None or ski is None or aki == ski


def _subject_key_identifier_hex(cert: x509.Certificate):
    try:
        ski = cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value
    except Exception:  # absent, or unreadable extensions (RFC 5280 4.2: one instance each)
        return None
    return ski.key_identifier.hex(':').upper()


def authority_key_identifier_hex(cert: x509.Certificate):
    """The AKI keyIdentifier as stored in CA.ski ("AA:BB:..."), or None."""
    try:
        aki = cert.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier).value
    except Exception:  # absent, or unreadable extensions (RFC 5280 4.2: one instance each)
        return None
    if not aki.key_identifier:
        return None
    return aki.key_identifier.hex(':').upper()


def private_key_matches(private_key, cert: x509.Certificate) -> bool:
    """Whether *private_key* is the key of *cert*: same SubjectPublicKeyInfo.

    A key stored next to a certificate it does not belong to signs answers
    nobody can verify; the pair is checked wherever one arrives (#347 review).
    """
    from cryptography.hazmat.primitives import serialization
    try:
        spki = lambda pub: pub.public_bytes(  # noqa: E731
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        return spki(private_key.public_key()) == spki(cert.public_key())
    except Exception:
        return False


def stored_private_key_matches(prv_column, cert: x509.Certificate, *, context: str = 'record'):
    """Whether the key stored in *prv_column* is *cert*'s key.

    True or False when the stored key can be read and compared. None when
    there is nothing to compare: the column holds no key, or the key cannot
    be read (corrupt, or encrypted with a key this instance no longer has).
    An unreadable key has not been shown to be another certificate's, so
    the caller refuses to decide rather than drop it (#347 review).
    """
    if not prv_column:
        return None
    try:
        from utils.key_codec import load_pem_bytes, load_private_key_any
        from utils.key_cost import READ, KeyBudget
        key = load_private_key_any(load_pem_bytes(prv_column, context=context), budget=KeyBudget(READ))
    except Exception:
        logger.warning(f"Stored private key of {context} could not be read; "
                       "it cannot be compared with the certificate")
        return None
    return private_key_matches(key, cert)


def hsm_key_binding_matches(hsm_key_id, cert: x509.Certificate):
    """Whether the HSM key bound to a record is *cert*'s key.

    True or False from the HSM key's public key; None when that public key
    cannot be obtained, in which case nothing can be asserted and the
    caller must not keep or drop the binding on a guess (#347 review).
    """
    if not hsm_key_id:
        return None
    try:
        from services.hsm import HsmService
        from cryptography.hazmat.primitives import serialization
        pem = HsmService.get_public_key(hsm_key_id)
        if not pem:
            return None
        public_key = serialization.load_pem_public_key(pem.encode() if isinstance(pem, str) else pem)
        spki = lambda pub: pub.public_bytes(  # noqa: E731
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        return spki(public_key) == spki(cert.public_key())
    except Exception:
        return None


def cas_by_ski(ski, exclude_id=None):
    """Stored CAs with this SKI, the self-signed record first: a cross or self-issued
    link certificate shares its root's SKI, and subject == issuer does not tell them apart."""
    from models import CA
    query = CA.query.filter(CA.ski == ski)
    if exclude_id is not None:
        query = query.filter(CA.id != exclude_id)
    return self_signed_first(query.order_by(CA.id).all())


def find_ca_by_ski(ski, exclude_id=None):
    """The stored CA with this SKI; at equal SKI the self-signed record, not a cross or link certificate."""
    found = cas_by_ski(ski, exclude_id)
    return found[0] if found else None


def ca_signature_verdict(ca, cert: x509.Certificate):
    """True when the stored CA record's key verifies *cert*'s signature, False
    when it does not, None when that cannot be checked (no CA certificate, an
    unreadable one, or a key type this cannot verify)."""
    if ca is None or not ca.crt:
        return None
    try:
        ca_cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
    except Exception:
        return None
    try:
        verdict, _ = signature_verdict(cert, ca_cert)
    except Exception:
        return False
    return None if verdict == UNVERIFIABLE else verdict == VERIFIED


def ca_signed(ca, cert: x509.Certificate) -> bool:
    """Whether the stored CA record's key verifies *cert*'s signature.

    An unreadable record or a key type this cannot check is never a yes."""
    return ca_signature_verdict(ca, cert) is True


def stored_ca_signed(ca, cert: x509.Certificate) -> bool:
    """``ca_signed`` for a certificate UCM holds under *ca*: a stored CA whose key verifies nothing new
    (``key_refusal``) is checked all the same, or what it replaced or revoked would pass as unknown."""
    verdict = ca_signature_verdict(ca, cert)
    if verdict is not None:
        return verdict
    try:
        cert.verify_directly_issued_by(x509.load_pem_x509_certificate(base64.b64decode(ca.crt)))
        return True
    except Exception:
        return False


def signing_ca_candidates(aki, issuer: str) -> list:
    """The stored CAs that may have signed a certificate of this AKI and issuer DN: the AKI's
    first, then those bearing the DN."""
    from models import CA
    candidates = cas_by_ski(aki) if aki else []
    named = CA.query.filter(CA.subject == issuer).order_by(CA.id).all()
    return candidates + [ca for ca in self_signed_first(named) if ca not in candidates]


def signing_ca_for(cert: x509.Certificate, candidates=signing_ca_candidates):
    """The stored CA whose key signed *cert*; None when no stored CA verifies it. *candidates*:
    ``signing_ca_candidates``, or what remembers its answers for a caller asking for many certificates."""
    found = candidates(authority_key_identifier_hex(cert), cert.issuer.rfc4514_string())
    return next((ca for ca in found if ca_signed(ca, cert)), None)


def _is_self_signed_record(ca):
    if ca.subject != ca.issuer:
        return False
    try:
        return is_self_signed(x509.load_pem_x509_certificate(base64.b64decode(ca.crt)))
    except Exception:
        return True


def self_signed_first(cas):
    """*cas* reordered so a record holding a self-signed certificate precedes a
    cross-certificate (self-issued ones included) of the same key."""
    return sorted(cas, key=lambda ca: 0 if _is_self_signed_record(ca) else 1)


def _spki_der(crt):
    return x509.load_pem_x509_certificate(base64.b64decode(crt)).public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def same_key_refids(ca, records=None):
    """Refids of every stored CA record with *ca*'s subject and public key, *ca* included.

    A root and its cross-certificate stored as two records share them; what was
    linked to one is the same issuer's for status purposes. *records*, when given,
    is every CA record already read: they are searched instead of the database."""
    from models import CA
    refids = [ca.refid]
    try:
        wanted = _spki_der(ca.crt)
    except Exception:
        return refids
    if records is None:
        others = CA.query.filter(CA.subject == ca.subject, CA.id != ca.id, CA.crt.isnot(None)).all()
    else:
        others = [o for o in records if o.subject == ca.subject and o.id != ca.id and o.crt is not None]
    for other in others:
        try:
            spki = _spki_der(other.crt)
        except Exception:
            continue
        if spki == wanted:
            refids.append(other.refid)
    return refids
