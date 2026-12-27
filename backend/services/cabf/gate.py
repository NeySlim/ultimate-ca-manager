"""The key of a CA in CA/Browser Forum mode: every certificate and CRL it signs is checked first (#483).

``get_ca_signing_key`` hands out a gated key for such a CA, so every issuance path, present
or future, goes through the check without calling it: a refused certificate raises
``CabfRefused`` before the real key has signed anything.
"""
from __future__ import annotations

import base64
import logging

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from . import checks, context, crl_checks
from .errors import CabfRefused
from .mode import DEFAULT_VALIDATION_TYPE

logger = logging.getLogger(__name__)


class _GatedKey:
    cabf_gated = True
    # A CA that certifies CAs only signs ARLs (BR 4.9.7, 7.2: 12 months, cACompromise allowed)
    _cabf_authority_only = False

    def __init__(self, key, issuer: checks.IssuerFacts, label: str, validation_type=None):
        self._cabf_key = key
        self._cabf_issuer = issuer
        self._cabf_label = label
        # The reserved policy a certificate without template carries (BR 7.1.2.7.9)
        self.cabf_validation_type = validation_type or DEFAULT_VALIDATION_TYPE

    @property
    def cabf_wrapped_key(self):
        return self._cabf_key

    def _cabf_check(self, data, padding_alg, algorithm):
        violations, notices = checks.inspect_signature(
            data, self._cabf_issuer, self._cabf_key.public_key(), padding_alg, algorithm)
        if violations is None:
            violations, notices = crl_checks.inspect_signature(
                data, self._cabf_issuer, self._cabf_key.public_key(), padding_alg, algorithm,
                self._cabf_authority_only)
        if violations:
            logger.warning('CA/B Forum mode of CA %s refused to sign: %s', self._cabf_label,
                           ', '.join(v.code for v in violations))
            raise CabfRefused(violations)
        if notices:
            context.record_notices(notices)

    def cabf_check_request(self, csr: x509.CertificateSigningRequest) -> None:
        """Refuse a CSR whose key the mode refuses: size, encoding, exponent, known weak key (BR 6.1, 7.1.3.1)."""
        violations = checks.request_key_violations(csr)
        if violations:
            raise CabfRefused(violations)

    def public_key(self):
        return self._cabf_key.public_key()

    def __getattr__(self, name):
        # Everything else (curve, key_size, decrypt, signing_hash, signature_scheme...) is the key's
        if name.startswith('_cabf'):
            raise AttributeError(name)
        return getattr(self._cabf_key, name)

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self


class CabfGatedRSAKey(_GatedKey):
    def cabf_inspect(self, data, padding_alg, algorithm):
        self._cabf_check(data, padding_alg, algorithm)

    def sign(self, data, padding_alg, algorithm):
        self.cabf_inspect(data, padding_alg, algorithm)
        return self._cabf_key.sign(data, padding_alg, algorithm)


class CabfGatedECKey(_GatedKey):
    def cabf_inspect(self, data, signature_algorithm):
        self._cabf_check(data, None, signature_algorithm)

    def sign(self, data, signature_algorithm):
        self.cabf_inspect(data, signature_algorithm)
        return self._cabf_key.sign(data, signature_algorithm)


rsa.RSAPrivateKey.register(CabfGatedRSAKey)
ec.EllipticCurvePrivateKey.register(CabfGatedECKey)


def is_gated(key) -> bool:
    return getattr(key, 'cabf_gated', False) is True


def gate(key, issuer: checks.IssuerFacts, label: str, validation_type=None):
    """*key* behind the check; CabfRefused when its algorithm cannot be in the mode at all (BR 6.1.5)."""
    public_key = key.public_key()
    if isinstance(public_key, rsa.RSAPublicKey):
        cls = CabfGatedRSAKey
    elif isinstance(public_key, ec.EllipticCurvePublicKey):
        cls = CabfGatedECKey
    else:
        raise CabfRefused(checks.ca_key_violations(public_key))
    return cls(key, issuer, label, validation_type)


def issuer_facts(ca) -> checks.IssuerFacts:
    """The issuing facts of a CA row; a CA without a readable certificate matches no issuer."""
    try:
        certificate = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
    except Exception:  # noqa: BLE001
        return checks.IssuerFacts(b'', None)
    facts = checks.IssuerFacts.of_certificate(certificate)
    root = certificate.issuer.public_bytes() == certificate.subject.public_bytes()
    return checks.IssuerFacts(facts.subject_der, facts.ski, root=root)


def gate_ca_key(ca, key):
    """*key*, the signing key of *ca*, gated when the CA is in CA/Browser Forum mode (read on each load)."""
    if not getattr(ca, 'cabf_mode', False):
        return key
    label = getattr(ca, 'descr', None) or getattr(ca, 'refid', None) or str(getattr(ca, 'id', ''))
    gated = gate(key, issuer_facts(ca), label, getattr(ca, 'cabf_validation_type', None))
    from .revocation import authority_only
    gated._cabf_authority_only = authority_only(ca)
    return gated


def gate_root_key(key, label: str):
    """The new key of a root created in the mode: its self-signed certificate is checked too."""
    return gate(key, checks.SELF_SIGNED, label)
