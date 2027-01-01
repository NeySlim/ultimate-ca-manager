"""The certificate that signs code: read from the database and checked again at every signature."""
import base64
import logging
from typing import NamedTuple

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID

import fips_mode
from models import CA, Certificate
from services.code_signing.errors import CertificateRefused
from services.tsa_service import certificate_validity_problem
from utils import key_algorithms
from utils.ca_chain import issuer_chain
from utils.key_codec import load_pem_bytes
from utils.signing_ca import chain_refusal

logger = logging.getLogger(__name__)

RSA_ENCRYPTION_OID = '1.2.840.113549.1.1.1'
RSA_BITS = range(2048, 4096 + 1)
CURVES = (ec.SECP256R1, ec.SECP384R1, ec.SECP521R1)


class Signer(NamedTuple):
    certificate: x509.Certificate
    key: object
    chain: list  # issuers, nearest first, without the root


def _check_usage(cert):
    try:
        extensions = cert.extensions
    except Exception as exc:
        raise CertificateRefused('unreadable', 'The extensions of the certificate cannot be read') from exc
    try:
        purposes = extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound:
        purposes = ()
    if ExtendedKeyUsageOID.CODE_SIGNING not in purposes:
        raise CertificateRefused('usage', 'The certificate does not have the codeSigning extended key usage')
    try:
        signs = extensions.get_extension_for_class(x509.KeyUsage).value.digital_signature
    except x509.ExtensionNotFound:
        signs = False
    if not signs:
        raise CertificateRefused('usage', 'The certificate does not have the digitalSignature key usage')


def _check_key_algorithm(cert):
    """RSA 2048 to 4096 or a NIST curve, and in FIPS mode what the TSA also accepts."""
    oid = cert.public_key_algorithm_oid
    post_quantum = key_algorithms.post_quantum_info(oid)
    if post_quantum is not None:
        raise CertificateRefused('key_algorithm', 'Authenticode signatures take an RSA or ECDSA key: '
                                                  'a post-quantum key (ML-DSA, SLH-DSA) cannot sign code')
    try:
        key = cert.public_key()
    except Exception as exc:
        raise CertificateRefused('key_algorithm', 'The key algorithm of the certificate is not supported') from exc
    label = key_algorithms.label_for_public_key(key) or type(key).__name__
    accepted = (isinstance(key, rsa.RSAPublicKey) and oid.dotted_string == RSA_ENCRYPTION_OID
                and key.key_size in RSA_BITS) or (
                    isinstance(key, ec.EllipticCurvePublicKey) and isinstance(key.curve, CURVES))
    if not accepted:
        raise CertificateRefused(
            'key_algorithm', f'Code is signed with RSA 2048 to 4096, P-256, P-384 or P-521, not {label}')
    if fips_mode.enabled() and not key_algorithms.fips_approved_for_key(key):
        raise CertificateRefused('fips', f'{label} keys are not approved to sign code in FIPS mode')
    return key


def _load_key(record, public_key):
    try:
        key = serialization.load_pem_private_key(
            load_pem_bytes(record.prv, context=f'certificate {record.id}'), password=None)
    except Exception as exc:
        logger.error('Code signing key of certificate %s cannot be loaded: %s', record.id, type(exc).__name__)
        raise CertificateRefused('key', 'The private key of the certificate cannot be read') from None
    if key.public_key() != public_key:
        raise CertificateRefused('key', 'The private key stored is not the one of the certificate')
    return key


def _issuers(record):
    issuer = CA.query.filter_by(refid=record.caref).first() if record.caref else None
    if issuer is None:
        raise CertificateRefused('issuer', 'The CA that issued the certificate is not in UCM')
    refusal = chain_refusal(issuer, 'The CA that issued the certificate, or a CA above it, is revoked',
                            'The CA that issued the certificate, or a CA above it, is on hold')
    if refusal:
        raise CertificateRefused('issuer_revoked', refusal)
    try:
        return [x509.load_pem_x509_certificate(link.pem) for link in issuer_chain(issuer, include_root=False)]
    except Exception as exc:
        raise CertificateRefused('issuer', 'The chain of the certificate cannot be read') from exc


def load_signer(refid: str) -> Signer:
    """The signer *refid* names, or CertificateRefused with the reason it cannot sign now."""
    record = Certificate.query.filter_by(refid=refid).first() if refid else None
    if record is None:
        raise CertificateRefused('not_found', 'The code signing certificate does not exist')
    if record.revoked:
        raise CertificateRefused('revoked', 'The code signing certificate is revoked or on hold')
    if not record.crt:
        raise CertificateRefused('unreadable', 'The certificate has not been issued yet')
    if not record.prv:
        raise CertificateRefused('key', 'UCM does not hold the private key of the certificate')
    try:
        cert = x509.load_pem_x509_certificate(base64.b64decode(record.crt))
    except Exception as exc:
        raise CertificateRefused('unreadable', 'The certificate cannot be read') from exc
    validity = certificate_validity_problem(cert)
    if validity:
        raise CertificateRefused('validity', f'The code signing certificate {validity}')
    _check_usage(cert)
    public_key = _check_key_algorithm(cert)
    chain = _issuers(record)
    return Signer(cert, _load_key(record, public_key), chain)
