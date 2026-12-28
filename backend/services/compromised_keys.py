"""Keys revoked as compromised: nothing UCM signs or requests certifies one again.

RFC 5280 §5.3.1 (keyCompromise, and cACompromise of a CA's certificate), CA/Browser Forum BR 4.9.12 and 6.1.1.3. The register is
``compromised_keys``; ``guard`` puts the check in front of every signature of a CA key.
"""
import logging
from typing import NamedTuple, Optional

from asn1crypto import core, x509 as asn1_x509
from flask import g, has_app_context, has_request_context

from fips_mode import FipsRestricted
from models import CA, Certificate, RevokedSerial, db
from models.compromised_key import CompromisedKeyRecord, exposed
from utils.datetime_utils import utc_isoformat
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
LEFT_TO_REVOKE = ('The key of this certificate was revoked as compromised: it is never served, and clients accept it '
                  'until it is revoked. Revoke it for Key compromise')


class CompromisedKey(RequestRejected, FipsRestricted):
    """A key revoked as compromised was about to be certified again. Its text names no certificate:
    ``told`` does, to a caller who may read it."""

    def __init__(self, message=COMPROMISED_KEY, digest=None):
        super().__init__(message)
        self.digest = digest


class _Compromise(NamedTuple):
    revoked_at: object = None
    refid: Optional[str] = None
    subject: Optional[str] = None
    certificate_id: Optional[int] = None


def _compromise(digest) -> Optional[_Compromise]:
    """What is recorded of a compromised key: the register, then the revocation records."""
    if not has_app_context():  # no database: no CA of this installation signs either
        return None
    with db.session.no_autoflush:
        kept = CompromisedKeyRecord.query.filter_by(public_key_sha256=digest).first()
        if kept is not None:
            return _Compromise(kept.revoked_at, kept.cert_refid, kept.subject)
        for record in RevokedSerial.query.filter_by(public_key_sha256=digest):
            if exposed(record):
                return _Compromise(record.revoked_at, certificate_id=record.certificate_id)
    return None


def compromised_among(digests) -> set:
    """Those of *digests* (None left out) whose key was revoked as compromised, read in two queries."""
    wanted = {digest for digest in digests if digest}
    if not wanted:
        return set()
    with db.session.no_autoflush:
        found = {digest for (digest,) in db.session.query(CompromisedKeyRecord.public_key_sha256).filter(
            CompromisedKeyRecord.public_key_sha256.in_(wanted))}
        return found | {record.public_key_sha256 for record in RevokedSerial.query.filter(
            RevokedSerial.public_key_sha256.in_(wanted - found)) if exposed(record)}


def revoked_as_compromised(row) -> bool:
    return bool(row.revoked and exposed(row))


def key_revoked_as_compromised(public_key) -> bool:
    """Whether a certificate of this key was revoked as compromised, the certificate deleted since or not."""
    return _compromise(public_key_sha256(public_key)) is not None


def refuse_compromised_key(public_key, message=COMPROMISED_KEY) -> None:
    """CompromisedKey when *public_key* was revoked as compromised."""
    digest = public_key_sha256(public_key)
    if _compromise(digest) is not None:
        raise CompromisedKey(message, digest)


def refuse_compromised_certificate(cert, message=COMPROMISED_KEY) -> None:
    """CompromisedKey when the key *cert* certifies was revoked as compromised, whatever its algorithm."""
    digest = spki_sha256(asn1_x509.TbsCertificate.load(cert.tbs_certificate_bytes)['subject_public_key_info'].dump())
    if _compromise(digest) is not None:
        raise CompromisedKey(message, digest)


def refuse_compromised_csr(csr) -> None:
    """CompromisedKey when the key of ``csr`` was revoked as compromised."""
    refuse_compromised_key(csr.public_key(), COMPROMISED_CSR)


def refuse_compromised_renewal(certificate) -> None:
    """CompromisedKey when a renewal, even with a new key, would leave *certificate* valid on a compromised key."""
    if certificate.revoked and certificate.revoke_reason not in HOLD_REASONS:
        return
    digest = certificate_key_sha256(certificate.crt)
    if digest is not None and _compromise(digest) is not None:
        raise CompromisedKey(COMPROMISED_RENEWAL, digest)


def refuse_compromised_ssh_key(public_key) -> None:
    """The same for the key of an SSH certificate; a security key has no digest to compare."""
    try:
        digest = public_key_sha256(public_key)
    except Exception:  # noqa: BLE001 - no SubjectPublicKeyInfo: never recorded either
        return
    if _compromise(digest) is not None:
        raise CompromisedKey(COMPROMISED_KEY, digest)


def _certified_key(data) -> Optional[str]:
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
    """*key*, a CA's signing key, refusing to certify a compromised key; what it is and does otherwise
    is unchanged."""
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

    def cabf_inspect(self, data, *args, **kwargs):
        """What signing *data* would refuse, read by an approver (utils/signature_watch.py)."""
        inspect = getattr(self._guarded_key, 'cabf_inspect', None)
        if inspect is not None:
            inspect(data, *args, **kwargs)
        self._refuse(data)

    def sign(self, data, *args, **kwargs):
        try:
            self._refuse(data)
        except CompromisedKey:
            self.cabf_inspect(data, *args, **kwargs)  # the CA/Browser Forum mode names its requirements first
            raise
        return self._guarded_key.sign(data, *args, **kwargs)

    @staticmethod
    def _refuse(data):
        digest = _certified_key(data)
        if digest is not None and _compromise(digest) is not None:
            logger.warning('Certificate not signed: its key %s was revoked as compromised', digest)
            raise CompromisedKey(COMPROMISED_KEY, digest)

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self


def _named(found: _Compromise) -> Optional[dict]:
    """The revoked certificate or CA, for a caller who may read it; None otherwise."""
    from auth.ca_scope import ALL, covers, read_scope_of
    scope = read_scope_of('read:certificates')
    row = None
    if found.refid:
        row = Certificate.query.filter_by(refid=found.refid).first()
    elif found.certificate_id:
        row = db.session.get(Certificate, found.certificate_id)
    if row is not None:
        ca = CA.query.filter_by(refid=row.caref).first() if row.caref else None
        if not covers(scope, ca.id if ca is not None else None):
            return None
        return {'certificate_id': row.id, 'name': row.subject_cn or row.descr or row.refid}
    ca = CA.query.filter_by(refid=found.refid).first() if found.refid else None
    if ca is not None:
        return {'ca_id': ca.id, 'name': ca.descr} if covers(read_scope_of('read:cas'), ca.id) else None
    # Deleted since: only who reads every certificate is told whose it was
    return {'name': found.subject} if scope is ALL and found.subject else None


def named(refusal) -> Optional[dict]:
    """The revoked certificate behind *refusal*, with its revocation date, for the signed-in caller
    who may read it; None for anyone else (a protocol client among them)."""
    digest = getattr(refusal, 'digest', None)
    if not digest or not has_request_context() or getattr(g, 'current_user', None) is None:
        return None
    found = _compromise(digest)
    said = _named(found) if found is not None else None
    if said is not None:
        said['revoked_at'] = utc_isoformat(found.revoked_at)
    return said


def told(refusal) -> str:
    """The text of *refusal*, followed by the revoked certificate for a caller who may read it."""
    revoked = named(refusal) if isinstance(refusal, CompromisedKey) else None
    if revoked is None:
        return str(refusal)
    number = f" (#{revoked['certificate_id']})" if 'certificate_id' in revoked else ''
    kind = 'CA' if 'ca_id' in revoked else 'certificate'
    when = f" on {revoked['revoked_at'][:10]}" if revoked['revoked_at'] else ''
    return f"{refusal}. It was revoked with {kind} \"{revoked['name']}\"{number}{when}"
