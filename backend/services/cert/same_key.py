"""The certificates still valid on the key of one just revoked for keyCompromise: each must be revoked too
(CA/Browser Forum BR 4.9.1.1), and a renewal on schedule keeps the key."""
import base64
import hashlib
import logging

from asn1crypto import core, x509 as asn1_x509
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding
from sqlalchemy import or_

from models import Certificate, db
from utils.datetime_utils import utc_now
from utils.revocation_reasons import HOLD_REASONS, normalize_revocation_reason
from utils.spki_digest import certificate_key_sha256

logger = logging.getLogger(__name__)
_AT_ONCE = 200


def _key_identifiers(cert) -> set:
    """The SKIs a CA may give the key of *cert*, as ``Certificate.ski`` writes them (RFC 5280 §4.2.1.2, RFC 7093 §2)."""
    tbs = asn1_x509.Certificate.load(x509.load_pem_x509_certificate(base64.b64decode(cert.crt)).public_bytes(Encoding.DER))
    info = tbs['tbs_certificate']['subject_public_key_info']
    spki = info.dump()
    bits = bytes(core.Sequence.load(spki)[1].contents[1:])  # by position: asn1crypto does not know every algorithm
    sha1 = hashlib.sha1(bits, usedforsecurity=False).digest()
    named = {sha1, bytes([0x40 | sha1[-8] & 0x0f]) + sha1[-7:], hashlib.sha1(spki, usedforsecurity=False).digest()}
    for name in ('sha256', 'sha384', 'sha512'):
        for digest in (hashlib.new(name, bits).digest(), hashlib.new(name, spki).digest()):
            named |= {digest, digest[:20]}
    return {value.hex(':').upper() for value in named} | ({cert.ski} if cert.ski else set())


def _sharing(certs) -> list:
    """The rows still valid whose key is one of *certs*': by the SKIs it may have, then by the key itself."""
    keys = {cert: certificate_key_sha256(cert.crt) for cert in certs}
    certs, digests = [cert for cert in certs if keys[cert]], set(keys.values()) - {None}  # one may not read
    if not digests:
        return []
    records = {cert.version_of_id or cert.id for cert in certs}
    rows = db.session.query(Certificate.id, Certificate.crt).filter(
        Certificate.crt.isnot(None), Certificate.id.notin_([cert.id for cert in certs]),
        or_(Certificate.valid_to.is_(None), Certificate.valid_to > utc_now()),
        or_(Certificate.revoked.isnot(True), Certificate.revoke_reason.in_(HOLD_REASONS)),
        or_(Certificate.ski.in_(set().union(*map(_key_identifiers, certs))),
            Certificate.id.in_(records), Certificate.version_of_id.in_(records),
            Certificate.ski.is_(None) & (Certificate.key_algo.is_(None)
                                         | Certificate.key_algo.in_({cert.key_algo for cert in certs}))))
    return [row.id for row in rows if certificate_key_sha256(row.crt) in digests]


def holders(cert):
    """``(rows, cas)``: every certificate or pending request, and every CA, holding the key of *cert*, itself
    included, valid or not."""
    from models import CA
    from utils.kept_keys import key_digest
    digest = key_digest(cert)
    if digest is None:
        return [cert], []
    rows = Certificate.query.filter(or_(
        Certificate.ski.in_(_key_identifiers(cert)),
        Certificate.ski.is_(None) & (Certificate.crt.is_(None) | Certificate.key_algo.is_(None)
                                     | (Certificate.key_algo == cert.key_algo))))
    found = {cert.id: cert, **{row.id: row for row in rows if key_digest(row) == digest}}
    return list(found.values()), [ca for ca in CA.query if key_digest(ca) == digest]


def _compromised(cert) -> bool:
    return bool(cert.revoked) and normalize_revocation_reason(cert.revoke_reason) == 'keyCompromise'


def still_valid(cert_ids) -> dict:
    """``{'certificates': [...], 'others': bool}``: those the caller may read, and whether there are some it
    may not, for the certificates *cert_ids* that are revoked for keyCompromise, and the related member of
    each revoked so too; {} when none is left."""
    from auth.ca_scope import covers_certificate
    from services.cert.related_pair import revocation_partner
    found, cert_ids = set(), list(cert_ids)
    try:
        for start in range(0, len(cert_ids), _AT_ONCE):
            revoked = {cert for cert in Certificate.query.filter(Certificate.id.in_(cert_ids[start:start + _AT_ONCE]))
                       if _compromised(cert)}
            revoked |= {partner for partner in map(revocation_partner, revoked) if partner and _compromised(partner)}
            found.update(_sharing(revoked) if revoked else ())
    except Exception as e:  # noqa: BLE001 - the revocation stands: it is not answered as failed
        logger.error("Certificates of a compromised key not looked up: %s", e, exc_info=True)
        return {}
    if not found:
        return {}
    readable = [row for row in (db.session.get(Certificate, cert_id) for cert_id in sorted(found))
                if row is not None and covers_certificate(row, 'read:certificates')]
    return {'certificates': [{'id': row.id, 'name': row.subject_cn or row.descr or row.refid,
                              'serial_number': row.serial_number} for row in readable],
            'others': len(readable) < len(found)}


def sentence(left) -> str:
    """``still_valid`` in words, to follow the message of the revocation; '' when nothing is left."""
    if not left:
        return ''
    names = ', '.join(f'"{row["name"]}" (#{row["id"]})' for row in left['certificates'])
    if not names:
        return '. Other certificates of this key are still valid: ask who manages them to revoke them'
    return (f'. Still valid with the same key: {names}{", and others you may not read" if left["others"] else ""}'
            '. Revoke them too')
