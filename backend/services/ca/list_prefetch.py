"""What a CA listing needs per row, fetched once for the whole page.

Each CA row's `to_dict` and certificate count used to run their own queries, so
the cost of GET /api/v2/cas grew with the number of CAs. These helpers answer
the same questions with a fixed number of grouped queries.
"""
import re
from collections import defaultdict
from typing import Dict, Iterable, Optional

from models import db, CA, Certificate
from models.ca_cross_certificate import CACrossCertificate
from services.compromised_keys import compromised_among
from utils.cert_status import current_condition
from utils.spki_digest import certificate_key_sha256


def build(cas: Iterable[CA]) -> Dict[str, dict]:
    """Parent ids, certificate counts and cross-certificate facts of *cas*."""
    cas = list(cas)
    ids = [c.id for c in cas if c.id is not None]
    refids = [c.refid for c in cas if c.refid]
    carefs = {c.caref for c in cas if c.caref}

    parent_ids: Dict[str, Optional[int]] = {}
    for refid, pid in _in_chunks(
            lambda part: db.session.query(CA.refid, CA.id).filter(CA.refid.in_(part)).all(), carefs):
        parent_ids.setdefault(refid, pid)

    cert_counts: Dict[str, int] = {}
    for caref, total in _in_chunks(
            lambda part: db.session.query(Certificate.caref, db.func.count(Certificate.id))
            .filter(Certificate.caref.in_(part), current_condition()).group_by(Certificate.caref).all(), refids):
        cert_counts[caref] = total

    cross_totals: Dict[int, int] = {}
    for ca_id, total in _in_chunks(
            lambda part: db.session.query(CACrossCertificate.ca_id, db.func.count(CACrossCertificate.id))
            .filter(CACrossCertificate.ca_id.in_(part)).group_by(CACrossCertificate.ca_id).all(), ids):
        cross_totals[ca_id] = total

    # served_for(): the first served row, by id, that is still servable
    cross_served = set()
    with_cross = [i for i, total in cross_totals.items() if total]
    served = {row: certificate_key_sha256(row.crt) for row in _in_chunks(
            lambda part: CACrossCertificate.query.filter(
                CACrossCertificate.ca_id.in_(part), CACrossCertificate.served.is_(True))
            .order_by(CACrossCertificate.id).all(), with_cross) if row.presentable}
    compromised = compromised_among(served.values())
    cross_served.update(row.ca_id for row, digest in served.items() if digest not in compromised)

    return {'parent_ids': parent_ids, 'cert_counts': cert_counts,
            'cross_totals': cross_totals, 'cross_served': cross_served}


class _ListedCALookup:
    """The issuer candidates of _issuing_ca_uncached read from every CA row already loaded,
    in the order its queries give them (by id, the self-signed record first)."""

    def __init__(self, cas):
        self._refid = {c.refid: c for c in cas if c.refid}
        self._ski, self._subject = defaultdict(list), defaultdict(list)
        for c in sorted(cas, key=lambda c: c.id):
            if c.ski is not None:
                self._ski[c.ski].append(c)
            if c.subject is not None:
                self._subject[c.subject].append(c)

    def by_refid(self, refid):
        return self._refid.get(refid)

    def by_ski(self, ski):
        from utils.cert_issuer import self_signed_first
        return self_signed_first(self._ski.get(ski, []))

    def by_subject(self, subject):
        from utils.cert_issuer import self_signed_first
        return self_signed_first(self._subject.get(subject, []))


def prime_chains(page: Iterable[CA], every_ca: Iterable[CA]) -> None:
    """Fill the request caches of CA.issuing_ca and CA.persisted_revocation for *page* and
    the ancestors of its rows, from *every_ca* (the whole table, loaded) and one query for
    the revocation records: the chain walks of to_dict then run no query of their own."""
    from models.ca import _request_cache, record_precedence
    from models.revoked_serial import RevokedSerial
    issuers, revocations = _request_cache('_ucm_issuing_ca'), _request_cache('_ucm_persisted_revocation')
    if issuers is None or revocations is None:
        return
    lookup = _ListedCALookup(list(every_ca))
    walked = {}
    for ca in page:
        node, depth = ca, 0
        # The walk stops where CA.chain_revocation does: a loop or a chain too deep
        while node is not None and node.id is not None and node.id not in walked and depth <= CA.MAX_CHAIN_DEPTH:
            depth += 1
            key = (node.id, hash(node.crt or ''))
            if key not in issuers:
                issuers[key] = node._issuing_ca_uncached(lookup)
            walked[node.id] = (node, key, issuers[key])
            node = issuers[key]

    wanted = {key: node.revocation_key(parent) for node, key, parent in walked.values()
              if key not in revocations}
    serials = {k[1] for k in wanted.values() if k is not None}
    found = {}
    for row in sorted(_in_chunks(lambda part: RevokedSerial.query.filter(
            RevokedSerial.serial_number.in_(part)).all(), serials), key=record_precedence):
        found.setdefault((row.caref, row.serial_number), row)
    for key, record_key in wanted.items():
        revocations[key] = None if record_key is None else found.get(record_key)
    # Every walked CA's record is read: whether one holds it asks no statement of its own
    _request_cache('_ucm_external_hold')['_holds'] = True


def issuer_counts() -> Dict[str, int]:
    """Number of certificates per stored issuer string, for the CN fallback."""
    return {issuer: total for issuer, total in db.session.query(
        Certificate.issuer, db.func.count(Certificate.id)).filter(current_condition()).group_by(Certificate.issuer).all() if issuer}


def count_by_issuer_cn(counts: Dict[str, int], cn: str) -> int:
    """Certificates whose issuer holds `CN=<cn>` as a whole RDN, as the ILIKE patterns did.

    The patterns were `CN=cn,%`, `%,CN=cn,%` and `%,CN=cn`; `%` and `_` in the
    name kept their LIKE meaning, and the match ignores case. `cn` is the unescaped
    value, written back as RFC 4514 stores it (`Doe, John` as `Doe\\, John`).
    """
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    stored = x509.NameAttribute(NameOID.COMMON_NAME, cn, _validate=False).rfc4514_string()
    body = ''.join('.*' if ch == '%' else '.' if ch == '_' else re.escape(ch) for ch in stored)
    pattern = re.compile(rf'{body},.*|.*,{body},.*|.*,{body}', re.IGNORECASE | re.DOTALL)
    return sum(total for issuer, total in counts.items() if pattern.fullmatch(issuer))


# Stays under the bound-parameter ceiling of every backend.
_CHUNK = 500


def _in_chunks(run, values):
    values = list(values)
    for start in range(0, len(values), _CHUNK):
        yield from run(values[start:start + _CHUNK])


