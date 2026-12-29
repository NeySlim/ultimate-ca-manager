"""Keys revoked as compromised: nothing UCM signs or requests certifies one again.

RFC 5280 §5.3.1 (keyCompromise). The register is ``compromised_keys``; ``guard`` puts the check in
front of every signature of a CA key.
"""
import logging

from asn1crypto import core, csr as asn1_csr, x509 as asn1_x509
from cryptography import x509
from flask import has_app_context

from fips_mode import FipsRestricted
from models import RevokedSerial, db
from models.compromised_key import CompromisedKeyRecord, exposed
from utils.request_names import RequestRejected
from utils.revocation_reasons import HOLD_REASONS
from utils.spki_digest import certificate_key_sha256, public_key_sha256, spki_sha256

logger = logging.getLogger(__name__)

PROBLEM_TYPE = 'urn:ucm:problem:compromised-key'
COMPROMISED_CSR = 'The key of this CSR was revoked as compromised: submit a new CSR'
COMPROMISED_KEY = 'This key was revoked as compromised, it is never certified again: use a new key'
COMPROMISED_RENEWAL = ('The key of this certificate was revoked as compromised: issue a new certificate with a new key, '
                       'deploy it, then revoke this one for Key compromise')
COMPROMISED_CA = ('The key of this CA certificate was revoked as compromised, it is never certified again: '
                  'have the CA certified with a new key')


class CompromisedKey(RequestRejected, FipsRestricted):
    """A key revoked as compromised was about to be certified again; its text is safe to show."""


def _compromised(digest) -> bool:
    """Whether the register or a revocation record names the key: two indexed lookups, no certificate read."""
    if not digest or not has_app_context():  # no database: no CA of this installation signs either
        return False
    with db.session.no_autoflush:
        if db.session.query(CompromisedKeyRecord.id).filter_by(public_key_sha256=digest).first() is not None:
            return True
        return any(exposed(record) for record in RevokedSerial.query.filter_by(public_key_sha256=digest))


def revoked_as_compromised(row) -> bool:
    return bool(row.revoked and exposed(row))


def key_revoked_as_compromised(public_key) -> bool:
    """Whether a certificate of this key was revoked as compromised, the certificate deleted since or not."""
    return _compromised(public_key_sha256(public_key))


def refuse_compromised_key(public_key, message=COMPROMISED_KEY) -> None:
    """CompromisedKey when *public_key* was revoked as compromised."""
    if key_revoked_as_compromised(public_key):
        raise CompromisedKey(message)


def holds_compromised_key(holder) -> bool:
    """The same for the key of *holder*, a CSR or a certificate, whatever its algorithm: an unknown one is
    for the other checks to refuse."""
    if isinstance(holder, x509.Certificate):
        spki = asn1_x509.TbsCertificate.load(holder.tbs_certificate_bytes)['subject_public_key_info']
    else:
        spki = asn1_csr.CertificationRequestInfo.load(holder.tbs_certrequest_bytes)['subject_pk_info']
    return _compromised(spki_sha256(spki.dump()))


def refuse_compromised_certificate(certificate) -> None:
    """CompromisedKey when the key *certificate* certifies was revoked as compromised."""
    if holds_compromised_key(certificate):
        raise CompromisedKey(COMPROMISED_KEY)


def refuse_compromised_csr(csr) -> None:
    """CompromisedKey when the key of ``csr`` was revoked as compromised."""
    if holds_compromised_key(csr):
        raise CompromisedKey(COMPROMISED_CSR)


def refuse_compromised_renewal(certificate) -> None:
    """CompromisedKey when a renewal, even with a new key, would leave *certificate* valid on a compromised key."""
    if certificate.revoked and certificate.revoke_reason not in HOLD_REASONS:
        return
    if _compromised(certificate_key_sha256(certificate.crt)):
        raise CompromisedKey(COMPROMISED_RENEWAL)


def _certified_key(data):
    """Digest of the key in the TBSCertificate *data*; None when *data* is anything else."""
    data = bytes(data)
    if len(data) <= 64 or data[:1] != b'\x30':  # up to 64 bytes: a digest
        return None
    try:
        if core.Sequence.load(data).contents[:1] != b'\xa0':  # [0] version: a v3 TBSCertificate alone starts so
            return None
        spki = asn1_x509.TbsCertificate.load(data)['subject_public_key_info'].dump()
    except (ValueError, TypeError, KeyError):
        return None
    return spki_sha256(spki)


def guard(key):
    """*key*, a CA's signing key, refusing to certify a compromised key; a CRL, an OCSP response and
    what the key is otherwise are unchanged."""
    return _GuardedKey(key)


class _GuardedKey:
    def __init__(self, key):
        self._guarded_key = key

    @property
    def __class__(self):
        return self._guarded_key.__class__

    def __getattr__(self, name):
        if name == '_guarded_key':
            raise AttributeError(name)
        return getattr(self._guarded_key, name)

    def sign(self, data, *args, **kwargs):
        digest = _certified_key(data)
        if digest is not None and _compromised(digest):
            logger.warning('Certificate not signed: its key %s was revoked as compromised', digest)
            raise CompromisedKey(COMPROMISED_KEY)
        return self._guarded_key.sign(data, *args, **kwargs)

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self
