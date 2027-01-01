"""
SCEP Message Parser - PKCS#7 message parsing, envelope decryption,
and CMS signature verification (RFC 8894 §3.2.1, §5.4 of RFC 5652).
"""
import logging
from collections import namedtuple
from typing import Dict, Any, Optional

import asn1crypto.cms
import asn1crypto.core
import asn1crypto.x509
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.decrepit.ciphers.algorithms import TripleDES
from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import dsa, ec, ed448, ed25519, rsa
from cryptography.hazmat.primitives.asymmetric import padding

import fips_mode
from fips_mode import FipsRestricted
from services.scep.crypto_helpers import oaep_padding
from utils import key_algorithms
from utils.signature_check import refuse_large_exponent

logger = logging.getLogger(__name__)


class UnsupportedScepAlgorithm(ValueError):
    """An envelope algorithm UCM does not take: answered with badAlg (RFC 8894 §3.2.1.4)."""


# Mapping for SignerInfo.digest_algorithm (cms native names) → cryptography hash
_DIGEST_MAP = {
    "sha1": hashes.SHA1,
    "sha224": hashes.SHA224,
    "sha256": hashes.SHA256,
    "sha384": hashes.SHA384,
    "sha512": hashes.SHA512,
}

# Hash algorithms accepted on incoming CMS signatures: SHA-1 for legacy clients
# (RFC 8894 §2.9 MAY), never advertised nor used outbound; MD5 is refused (MUST NOT).
_INBOUND_DIGEST_ALLOWED = {"sha1", "sha224", "sha256", "sha384", "sha512"}
_TDES_CBC = "1.2.840.113549.3.7"


def _coerce_message_type(raw) -> Optional[int]:
    """Normalize a SCEP messageType attribute value to int.

    RFC 8894 §3.2.1.2 says messageType is a PrintableString containing the
    decimal representation of the message type. Some old clients still send
    raw INTEGER, so we accept both.
    """
    if raw is None:
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, bytes):
        try:
            return int(raw.decode("ascii"))
        except (UnicodeDecodeError, ValueError):
            try:
                return int.from_bytes(raw, "big")
            except Exception:
                return None
    if isinstance(raw, str):
        try:
            return int(raw)
        except ValueError:
            return None
    return None


def extract_scep_attributes(signed_data) -> Dict[str, Any]:
    """Extract SCEP attributes from the SignerInfo signed attributes.

    Returns a dict with normalized values:
        transactionID    → str
        messageType      → int (always)
        senderNonce      → bytes
        challengePassword→ str
    """
    attrs: Dict[str, Any] = {}
    try:
        signer_infos = signed_data["signer_infos"]
        if len(signer_infos) == 0:
            return attrs
        signer_info = signer_infos[0]
        signed_attrs = signer_info["signed_attrs"]
        for attr in signed_attrs:
            attr_type = attr["type"].native
            attr_values = attr["values"]
            if len(attr_values) == 0:
                continue
            value = attr_values[0]
            native = value.native
            if attr_type == "2.16.840.1.113733.1.9.7":  # transactionID
                attrs["transactionID"] = (
                    native.decode("utf-8") if isinstance(native, bytes) else native
                )
            elif attr_type == "2.16.840.1.113733.1.9.2":  # messageType
                attrs["messageType"] = _coerce_message_type(native)
            elif attr_type == "2.16.840.1.113733.1.9.5":  # senderNonce
                attrs["senderNonce"] = native
            elif attr_type == "signing_time":
                attrs["signingTime"] = native
            elif attr_type == "1.2.840.113549.1.9.7":  # challengePassword
                attrs["challengePassword"] = native
    except Exception as e:
        logger.error(f"SCEP: Error extracting attributes: {e}")
    return attrs


def extract_signer_certificate(signed_data) -> Optional[x509.Certificate]:
    """Resolve the certificate identified by the first SignerInfo.sid."""
    try:
        signer_infos = signed_data["signer_infos"]
        certs = signed_data["certificates"]
    except (KeyError, ValueError):
        return None
    if not signer_infos or not certs:
        return None

    try:
        sid = signer_infos[0]["sid"]
    except (KeyError, ValueError, IndexError):
        return None

    for choice in certs:
        if getattr(choice, "name", None) != "certificate":
            continue
        try:
            candidate = choice.chosen
            if sid.name == "issuer_and_serial_number":
                identifier = sid.chosen
                matches = (
                    candidate.issuer.dump() == identifier["issuer"].dump()
                    and candidate.serial_number
                    == identifier["serial_number"].native
                )
            elif sid.name == "subject_key_identifier":
                matches = (
                    candidate.key_identifier is not None
                    and candidate.key_identifier == sid.chosen.native
                )
            else:
                matches = False
            if matches:
                return x509.load_der_x509_certificate(
                    candidate.dump(), default_backend()
                )
        except Exception:
            continue
    return None


def _pss_padding(params, digest_name: str) -> padding.PSS:
    """PSS padding from RSASSA-PSS-params (RFC 4055), whose hashes must be
    the SignerInfo digest (RFC 4056 §3)."""
    if params is None or params.native is None:
        raise ValueError("RSASSA-PSS signature without parameters")
    hash_name = params["hash_algorithm"]["algorithm"].native
    mgf = params["mask_gen_algorithm"]
    if mgf["algorithm"].native != "mgf1":
        raise ValueError("Unsupported RSASSA-PSS mask generation function")
    mgf_hash = mgf["parameters"]["algorithm"].native
    if hash_name != digest_name or mgf_hash != digest_name:
        raise ValueError("RSASSA-PSS hashes differ from the SignerInfo digest")
    if params["trailer_field"].native not in (None, "trailer_field_bc"):
        raise ValueError("Unsupported RSASSA-PSS trailer field")
    hash_cls = _DIGEST_MAP[digest_name]
    return padding.PSS(mgf=padding.MGF1(hash_cls()), salt_length=params["salt_length"].native)


def _check_mldsa_signer_info(signer_info, public_key, digest_name: str) -> None:
    """RFC 9882: SHA-512 digest, the key's own OID as signatureAlgorithm, no parameters."""
    label = key_algorithms.label_for_public_key(public_key)
    sig_alg = signer_info["signature_algorithm"]
    if digest_name != "sha512":
        raise ValueError(f"{label} CMS signatures take a SHA-512 digest, not {digest_name}")
    if sig_alg["algorithm"].dotted != key_algorithms.get(label).oid:
        raise ValueError(f"{label} CMS signature names another algorithm: {sig_alg['algorithm'].dotted}")
    # Absent, not NULL: a NULL read off the wire has empty contents too
    if not isinstance(sig_alg["parameters"], asn1crypto.core.Void):
        raise ValueError(f"{label} CMS signature algorithm carries parameters")


def request_digest_name(signed_data) -> Optional[str]:
    """Digest named by the first SignerInfo of a request, None when absent or unreadable."""
    try:
        return signed_data["signer_infos"][0]["digest_algorithm"]["algorithm"].native
    except (IndexError, KeyError, ValueError, TypeError):
        return None


def verify_cms_signature(signed_data, signer_cert, signer_info=None) -> None:
    """Verify the CMS SignerInfo signature against signer_cert's public key.

    This is the *outer* signature wrapping the SCEP envelope. RFC 8894 §3.1
    requires it to be validated before processing the payload — without this
    check, an attacker who can deliver bytes to /scep can submit any CSR for
    enrollment.

    ``signer_cert`` is normally an ``x509.Certificate`` (every SCEP caller).
    A raw ``cryptography`` public key object is also accepted directly, for
    WSTEP's self-signed "Full PKCS#7" envelopes (real Windows clients embed
    no certificate at all — the SignerInfo identifies itself purely via a
    subjectKeyIdentifier of the CSR's own key — see
    ``wstep_service._verify_pkcs7_pop``).

    Raises:
        ValueError: if the message is malformed or unsupported.
        InvalidSignature: if the signature does not verify.
    """
    signer_infos = signed_data["signer_infos"]
    if len(signer_infos) == 0:
        raise ValueError("SCEP CMS message has no SignerInfo")
    # The first SignerInfo unless the caller picked one (a WSTEP renewal carries two)
    if signer_info is None:
        signer_info = signer_infos[0]

    digest_name = signer_info["digest_algorithm"]["algorithm"].native
    sig_alg = signer_info["signature_algorithm"]["algorithm"].native
    # The module verifies SHA-1 signatures; FIPS mode refuses them all the same
    if fips_mode.enabled() and (digest_name == "sha1" or sig_alg == "sha1_rsa"):
        raise FipsRestricted("SHA-1 CMS signatures not available in FIPS mode")
    if digest_name not in _INBOUND_DIGEST_ALLOWED:
        raise ValueError(f"Unsupported digest algorithm in CMS signature: {digest_name}")
    hash_cls = _DIGEST_MAP.get(digest_name)
    if hash_cls is None:
        raise ValueError(f"Unknown digest algorithm: {digest_name}")

    signature = signer_info["signature"].native
    if not isinstance(signature, (bytes, bytearray)):
        raise ValueError("CMS SignerInfo.signature is not OCTET STRING")

    # The bytes covered by the signature are the DER encoding of signedAttrs
    # *re-tagged* from the IMPLICIT [0] of SignerInfo (0xA0) to the explicit
    # SET-OF tag (0x31), per RFC 5652 §5.4.
    signed_attrs = signer_info["signed_attrs"]
    raw = signed_attrs.dump()  # IMPLICIT [0], starts with 0xA0
    if not raw or raw[0] != 0xA0:
        # Some encoders may already produce SET; just verify as-is in that case.
        signed_bytes = raw
    else:
        signed_bytes = b"\x31" + raw[1:]

    try:
        public_key = (
            signer_cert.public_key()
            if isinstance(signer_cert, x509.Certificate)
            else signer_cert
        )
    except UnsupportedAlgorithm as exc:  # a key this provider cannot load, e.g. ML-DSA on a FIPS build
        raise ValueError(f"Unsupported CMS signer public key type: {exc}") from exc
    refuse_large_exponent(public_key)
    if isinstance(public_key, rsa.RSAPublicKey) and sig_alg == "rsassa_pss":
        public_key.verify(
            bytes(signature), signed_bytes,
            _pss_padding(signer_info["signature_algorithm"]["parameters"], digest_name),
            hash_cls(),
        )
    elif isinstance(public_key, rsa.RSAPublicKey):
        if sig_alg not in (
            "rsassa_pkcs1v15", "rsa", "sha1_rsa", "sha256_rsa",
            "sha384_rsa", "sha512_rsa",
        ):
            raise ValueError(f"Unsupported RSA CMS signature algorithm: {sig_alg}")
        public_key.verify(
            bytes(signature), signed_bytes, padding.PKCS1v15(), hash_cls()
        )
    elif isinstance(public_key, ec.EllipticCurvePublicKey):
        # Windows CertEnroll puts the key type (id-ecPublicKey) there instead of
        # RFC 5753's ecdsa-with-SHA*; the digest then comes from digestAlgorithm
        if sig_alg not in (f"{digest_name}_ecdsa", "1.2.840.10045.2.1"):
            raise ValueError(f"Unsupported ECDSA CMS signature algorithm: {sig_alg}")
        public_key.verify(bytes(signature), signed_bytes, ec.ECDSA(hash_cls()))
    elif isinstance(public_key, dsa.DSAPublicKey):
        if sig_alg != f"{digest_name}_dsa":
            raise ValueError(f"Unsupported DSA CMS signature algorithm: {sig_alg}")
        public_key.verify(bytes(signature), signed_bytes, hash_cls())
    elif isinstance(public_key, ed25519.Ed25519PublicKey):
        if sig_alg != "ed25519" or digest_name != "sha512":
            raise ValueError(f"Unsupported Ed25519 CMS algorithms: {sig_alg}")
        public_key.verify(bytes(signature), signed_bytes)
    elif isinstance(public_key, ed448.Ed448PublicKey):
        raise ValueError("Ed448 CMS signatures are not supported")
    elif key_algorithms.family_for_public_key(public_key) == "ML-DSA":
        # Refused whatever key the CSR carries unless the loaded module approves it
        label = key_algorithms.label_for_public_key(public_key)
        fips_mode.refuse_unless_approved(label, f"{label} CMS signatures")
        _check_mldsa_signer_info(signer_info, public_key, digest_name)
        public_key.verify(bytes(signature), signed_bytes)
    else:
        raise ValueError("Unsupported CMS signer public key type")

    # Additionally enforce that the messageDigest signed-attribute matches
    # the actual encapsulated content (RFC 5652 §11.2). Without this check,
    # an attacker could swap the EnvelopedData while keeping the outer
    # signature valid.
    try:
        encap = signed_data["encap_content_info"]
        content_field = encap["content"]
        if content_field is None or not content_field.contents:
            return  # detached / empty content — nothing to bind
        content_bytes = content_field.native
        if not isinstance(content_bytes, (bytes, bytearray)):
            return
    except Exception:
        return

    declared_digest = None
    for attr in signed_attrs:
        if attr["type"].native == "message_digest":
            vals = attr["values"]
            if len(vals) > 0:
                declared_digest = vals[0].native
                break
    if declared_digest is None:
        raise ValueError("CMS signedAttrs missing required messageDigest attribute")

    h = hashes.Hash(hash_cls())
    h.update(bytes(content_bytes))
    actual_digest = h.finalize()
    if not _consteq(declared_digest, actual_digest):
        raise InvalidSignature(
            "CMS messageDigest does not match encapsulated content"
        )


def _consteq(a: bytes, b: bytes) -> bool:
    if len(a) != len(b):
        return False
    r = 0
    for x, y in zip(a, b, strict=True):
        r |= x ^ y
    return r == 0


def _remove_pkcs7_padding(plaintext: bytes, block_size: int) -> bytes:
    if not plaintext:
        raise ValueError("Empty encrypted content in SCEP message")
    pad_len = plaintext[-1]
    if (
        pad_len < 1
        or pad_len > block_size
        or not all(byte == pad_len for byte in plaintext[-pad_len:])
    ):
        raise ValueError("Invalid PKCS#7 padding in SCEP message")
    return plaintext[:-pad_len]


# A key a request may be encrypted for; role names it for the caller ('ca' for the CA)
Recipient = namedtuple('Recipient', 'key certificate role')
# A client names the CA or its RA; each recipient is compared with every certificate of the endpoint
MAX_RECIPIENTS = 100


def _rid_names(rid, cert: x509.Certificate) -> bool:
    """Whether a KTRI recipient identifier names *cert* (RFC 5652 §6.2.1)."""
    if rid.name == "subject_key_identifier":
        try:
            ski = cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.digest
            return rid.chosen.native == ski
        except Exception:
            return False
    if rid.name != "issuer_and_serial_number":
        return False
    identifier = rid.chosen
    named = asn1crypto.x509.Certificate.load(cert.public_bytes(serialization.Encoding.DER))
    if identifier["serial_number"].native != named.serial_number:
        return False
    # Semantic comparison: embedded stacks re-encode the issuer with BER
    # or different string types — byte-exact DER comparison rejected them
    try:
        return (identifier["issuer"].dump() == named.issuer.dump()
                or identifier["issuer"].native == named.issuer.native)
    except Exception:
        return identifier["issuer"].dump() == named.issuer.dump()


def decrypt_scep_envelope(
    encrypted_bytes: bytes,
    ca_key,
    recipient_cert: x509.Certificate,
) -> bytes:
    """Decrypt and validate a SCEP CMS EnvelopedData value."""
    recipient = Recipient(ca_key, recipient_cert, 'ca')
    return decrypt_for_recipients(encrypted_bytes, [recipient], fallback=recipient)[0]


def decrypt_for_recipients(encrypted_bytes: bytes, candidates, *, fallback=None, refused=()):
    """(plaintext, the candidate it was encrypted for) of a SCEP EnvelopedData.

    The key is the first of *candidates* a KeyTransRecipientInfo names: one key is tried,
    never several in turn (a PKCS#1 v1.5 oracle). A single KTRI naming none of them is tried
    with *fallback* alone (legacy clients naming a stale CA certificate), unless it names one
    of the *refused* certificates.
    """
    envdata = asn1crypto.cms.ContentInfo.load(encrypted_bytes)
    if envdata["content_type"].native != "enveloped_data":
        raise ValueError("SCEP messageData must be CMS EnvelopedData")

    # asn1crypto handles both DER and BER, including indefinite-length BER.
    env = envdata["content"]
    if len(env["recipient_infos"]) > MAX_RECIPIENTS:
        raise ValueError("Too many recipients in the SCEP EnvelopedData")
    ktri_list = [info.chosen for info in env["recipient_infos"] if info.name == "ktri"]

    matching_ktri = recipient = None
    for candidate in candidates:
        matching_ktri = next((k for k in ktri_list if _rid_names(k["rid"], candidate.certificate)), None)
        if matching_ktri is not None:
            recipient = candidate
            break

    if (matching_ktri is None and len(ktri_list) == 1 and fallback is not None
            and not any(_rid_names(ktri_list[0]["rid"], cert) for cert in refused)):
        # Legacy clients point the rid at a stale CA cert (e.g. after a CA
        # renewal that kept the key). With a single recipient there is no
        # ambiguity — attempt it; decryption fails naturally on a key mismatch.
        logger.warning(
            "SCEP RecipientInfo does not identify the configured CA; "
            "attempting the single recipient present (legacy client)"
        )
        matching_ktri, recipient = ktri_list[0], fallback

    if matching_ktri is None and any(_rid_names(k["rid"], cert) for k in ktri_list for cert in refused):
        # An RA of the CA this endpoint does not serve: out of service, turned off, another profile's
        logger.warning("SCEP RecipientInfo names an RA certificate this endpoint does not serve; "
                       "the client must fetch GetCACert from this endpoint again")
        raise ValueError("SCEP RecipientInfo names an RA certificate this endpoint does not serve")
    if matching_ktri is None:
        raise ValueError("SCEP RecipientInfo does not identify configured CA")
    return _open_envelope(env, matching_ktri, recipient.key), recipient


def _open_envelope(env, matching_ktri, key) -> bytes:
    """The content of *env*, its key unwrapped from *matching_ktri* with *key*."""
    key_algorithm = matching_ktri["key_encryption_algorithm"]
    key_algorithm_name = key_algorithm["algorithm"].native
    if key_algorithm_name == "rsaes_pkcs1v15":
        key_padding = padding.PKCS1v15()
    elif key_algorithm_name == "rsaes_oaep":
        # Windows (Intune's SCEP client) wraps the content key with OAEP
        key_padding = oaep_padding(key_algorithm["parameters"])
    else:
        raise UnsupportedScepAlgorithm("Unsupported SCEP key transport algorithm")
    if fips_mode.enabled():
        # Refused before the CA key is used: the module has no 3DES and lets v1.5 through
        if key_algorithm_name == "rsaes_pkcs1v15":
            fips_mode.refuse("RSA PKCS#1 v1.5 key transport")
        if env["encrypted_content_info"]["content_encryption_algorithm"]["algorithm"].dotted == _TDES_CBC:
            fips_mode.refuse("3DES content encryption")

    content_encryption_key = key.decrypt(
        matching_ktri["encrypted_key"].native,
        key_padding,
    )

    eci = env["encrypted_content_info"]
    if eci["content_type"].native != "data":
        raise ValueError("SCEP EnvelopedData content type must be data")
    encrypted_content_bytes = eci["encrypted_content"].native
    alg_id = eci["content_encryption_algorithm"]
    alg_oid = alg_id["algorithm"].dotted
    params = alg_id["parameters"]
    if params is None or not params.contents:
        raise ValueError("SCEP CBC encryption algorithm is missing an IV")
    iv = asn1crypto.core.OctetString.load(params.dump()).native

    if alg_oid == "1.3.14.3.2.7":
        logger.warning("SCEP client using DES encryption: rejected (insecure)")
        raise UnsupportedScepAlgorithm("DES encryption is not supported: use AES or 3DES")

    if alg_oid == _TDES_CBC:
        if len(iv) != 8:
            raise ValueError("Invalid 3DES-CBC IV length")
        logger.warning("SCEP client using 3DES encryption: deprecated, prefer AES")
        decryptor = Cipher(
            TripleDES(content_encryption_key), modes.CBC(iv)
        ).decryptor()
        plaintext = (
            decryptor.update(encrypted_content_bytes) + decryptor.finalize()
        )
        return _remove_pkcs7_padding(plaintext, 8)

    if alg_oid in {
        "2.16.840.1.101.3.4.1.2",   # AES-128-CBC
        "2.16.840.1.101.3.4.1.22",  # AES-192-CBC
        "2.16.840.1.101.3.4.1.42",  # AES-256-CBC
    }:
        if len(iv) != 16:
            raise ValueError("Invalid AES-CBC IV length")
        decryptor = Cipher(
            algorithms.AES(content_encryption_key), modes.CBC(iv)
        ).decryptor()
        plaintext = (
            decryptor.update(encrypted_content_bytes) + decryptor.finalize()
        )
        return _remove_pkcs7_padding(plaintext, 16)

    raise UnsupportedScepAlgorithm(f"Unsupported encryption algorithm: {alg_oid}")
