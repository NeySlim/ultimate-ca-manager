"""Lint of a certificate before it is signed (BR 4.3.1.2): the TBSCertificate under a static signature."""
from __future__ import annotations

import logging

from .errors import Requirement

logger = logging.getLogger(__name__)

LINT_SECTION = '4.3.1.2'
# Findings pkilint raises when it cannot verify a self-signature: a static one never verifies
SELF_SIGNATURE_FINDINGS = frozenset({'pkix.authority_key_identifier_extension_absent'})

# pkilint code fragment -> BR section, first match wins
_SECTIONS = (
    ('root_validity', '7.1.2.1.1'), ('validity_period', '6.3.2'),
    ('internal_domain_name', '4.2.2'), ('internal_ip_address', '4.2.2'), ('ip_reverse_zone', '4.2.2'),
    ('dnsname', '7.1.2.7.12'), ('plabel', '7.1.2.7.12'), ('tor_', '7.1.2.7.12'), ('san', '7.1.2.7.12'),
    ('generalname', '7.1.2.7.12'),
    ('revocation_information', '7.1.2.11.2'), ('crldp', '7.1.2.11.2'),
    ('aia', '7.1.2.7.7'), ('authority_information_access', '7.1.2.7.7'),
    ('polic', '7.1.2.7.9'), ('cps_uri', '7.1.2.7.9'),
    ('eku', '7.1.2.7.10'), ('extended_key_usage', '7.1.2.7.10'),
    ('_ku_', '7.1.2.7.11'), ('key_usage', '7.1.2.7.11'), ('digitalsignature', '7.1.2.7.11'),
    ('subject_key_identifier', '7.1.2.11.4'), ('authority_key_identifier', '7.1.2.11.1'),
    ('name_constraints', '7.1.2.7.6'), ('basic_constraints', '7.1.2.7.8'),
    ('common_name', '7.1.4.3'), ('rdn', '7.1.4.1'), ('attribute', '7.1.4.2'), ('country', '7.1.4.2'),
    ('stateprovince', '7.1.4.2'), ('organization', '7.1.4.2'),
    ('signature_algorithm', '7.1.3.2'), ('rsa_', '6.1.6'), ('ecdsa', '6.1.6'),
    ('public_key_algorithm', '7.1.3.1'), ('spki', '7.1.3.1'),
    ('extension', '7.1.2.11.5'),
)


def section_for(code: str) -> str:
    low = code.lower()
    return next((section for fragment, section in _SECTIONS if fragment in low), '7.1.2')


def _der_length(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    raw = n.to_bytes((n.bit_length() + 7) // 8, 'big')
    return bytes([0x80 | len(raw)]) + raw


def _tlv(tag: int, content: bytes) -> bytes:
    return bytes([tag]) + _der_length(len(content)) + content


def static_signature(signer_public_key) -> bytes:
    """A placeholder signatureValue of the shape the real one will have (method 2 of BR 4.3.1.2)."""
    from cryptography.hazmat.primitives.asymmetric import ec, rsa
    if isinstance(signer_public_key, rsa.RSAPublicKey):
        return b'\x01' * ((signer_public_key.key_size + 7) // 8)
    if isinstance(signer_public_key, ec.EllipticCurvePublicKey):
        one = _tlv(0x02, b'\x01')
        return _tlv(0x30, one + one)
    return b'\x01' * 64


def certificate_with_static_signature(tbs: bytes, signature_algorithm_der: bytes, signer_public_key) -> bytes:
    """The DER Certificate around *tbs*, byte for byte, with a static signature value."""
    value = static_signature(signer_public_key)
    return _tlv(0x30, tbs + signature_algorithm_der + _tlv(0x03, b'\x00' + value))


def lint(certificate_der: bytes):
    """(errors, notices) of pkilint's serverauth profile, as Requirement lists; the profile is the
    type pkilint detects. A linter that is missing or fails is an error: nothing unlinted is signed."""
    try:
        from pkilint import finding_filter, loader
        from pkilint.cabf import serverauth
        from pkilint.pkix import certificate
    except Exception as exc:  # noqa: BLE001
        logger.error('CA/B Forum mode: pkilint unavailable: %s', exc)
        return [Requirement(LINT_SECTION, 'cabf.lint_unavailable',
                            'the certificate linter (pkilint) is not installed: nothing is signed unlinted')], []
    try:
        doc = loader.load_der_certificate(certificate_der, 'certificate')
        cert_type = serverauth.determine_certificate_type(doc)
        validator = certificate.create_pkix_certificate_validator_container(
            serverauth.create_decoding_validators(), serverauth.create_validators(cert_type))
        results, _ = finding_filter.filter_results(
            serverauth.create_serverauth_finding_filters(cert_type), validator.validate(doc.root))
    except Exception as exc:  # noqa: BLE001
        logger.warning('CA/B Forum mode: lint failed: %s', exc)
        return [Requirement(LINT_SECTION, 'cabf.lint_failed', f'the certificate could not be linted: {exc}',
                            {'detail': str(exc)})], []
    errors, notices = [], []
    for result in results:
        for fd in result.finding_descriptions:
            severity = fd.finding.severity.name.upper()
            code = fd.finding.code
            text = code + (f': {fd.message}' if fd.message else '')
            if severity in ('FATAL', 'ERROR'):
                errors.append(Requirement(section_for(code), code, text))
            elif severity == 'WARNING':
                notices.append(Requirement(section_for(code), code, text))
    return errors, notices


def _crl_section(code: str) -> str:
    return '7.2.2' if 'reason' in code or 'extension' in code else '7.2'


def lint_crl(crl_der: bytes, authority_only: bool = False, ca_compromise: bool = False):
    """(errors, notices) of pkilint's ``lint_crl --profile BR`` on *crl_der*: an ARL when the CA
    certifies CAs only (12 months, cACompromise allowed), else a CRL. *ca_compromise*: a root's CRL
    of 10 days, whose CA certificate entries may still say cACompromise (BR 7.2.2). Fails closed."""
    try:
        from pkilint import loader, pkix
        from pkilint.cabf import cabf_crl
        from pkilint.pkix import crl, extension, name
    except Exception as exc:  # noqa: BLE001
        logger.error('CA/B Forum mode: pkilint unavailable: %s', exc)
        return [Requirement(LINT_SECTION, 'cabf.lint_unavailable',
                            'the CRL linter (pkilint) is not installed: nothing is signed unlinted')], []
    try:
        crl_type = crl.CertificateRevocationListType.ARL if authority_only \
            else crl.CertificateRevocationListType.CRL
        validator = crl.create_pkix_crl_validator_container(
            [pkix.create_attribute_decoder(name.ATTRIBUTE_TYPE_MAPPINGS),
             pkix.create_extension_decoder(extension.EXTENSION_MAPPINGS)],
            [crl.create_issuer_validator_container([]),
             crl.create_validity_validator_container([cabf_crl.create_validity_period_validator(crl_type)]),
             crl.create_extensions_validator_container([]),
             cabf_crl.CabfCrlReasonCodeAllowlistValidator(
                 crl.CertificateRevocationListType.ARL if ca_compromise else crl_type)])
        doc = loader.RFC5280CertificateListDocumentLoader().load_der_document(crl_der, 'crl')
        results = validator.validate(doc.root)
    except Exception as exc:  # noqa: BLE001
        logger.warning('CA/B Forum mode: CRL lint failed: %s', exc)
        return [Requirement(LINT_SECTION, 'cabf.lint_failed', f'the CRL could not be linted: {exc}',
                            {'detail': str(exc)})], []
    errors, notices = [], []
    for result in results:
        for fd in result.finding_descriptions:
            severity = fd.finding.severity.name.upper()
            code = fd.finding.code
            text = code + (f': {fd.message}' if fd.message else '')
            if severity in ('FATAL', 'ERROR'):
                errors.append(Requirement(_crl_section(code), code, text))
            elif severity == 'WARNING':
                notices.append(Requirement(_crl_section(code), code, text))
    return errors, notices
