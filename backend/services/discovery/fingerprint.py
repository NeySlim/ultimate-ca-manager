"""
Fingerprint cache mixin — builds and caches a SHA-256 → cert_id index.
"""
import base64
import hashlib
import logging
import time
from functools import lru_cache
from typing import Dict

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from sqlalchemy import func

from models import CA, Certificate, db
from utils.cooperative import give_turn

logger = logging.getLogger(__name__)

# Module-level fingerprint cache
_fingerprint_cache: Dict[str, int] = {}
_cache_built_at = None
_cache_state = None
_CACHE_TTL_SECONDS = 300  # 5 min


@lru_cache(maxsize=4096)
def _fingerprint(crt_b64):
    try:
        cert = x509.load_pem_x509_certificate(base64.b64decode(crt_b64))
    except Exception:
        return None
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest().upper()


def _prints(rows):
    index = {}
    for cert_id, crt_b64 in rows:
        give_turn()
        fingerprint = _fingerprint.__wrapped__(crt_b64)
        if fingerprint:
            index[fingerprint] = cert_id
    return index


class Inventory:
    """What UCM holds, by fingerprint: the certificates with their number, the CAs' own without one."""

    def __init__(self, certificates, authorities):
        self._certificates, self._authorities = certificates, authorities

    def get(self, fingerprint):
        """(certificate id or None, whether UCM holds it)."""
        number = self._certificates.get(fingerprint)
        return number, number is not None or fingerprint in self._authorities


class FingerprintMixin:

    def inventory(self) -> Inventory:
        """The inventory as it stands: a scan reads it again with each batch it writes."""
        return Inventory(self._build_fingerprint_index(), self._authorities())

    @staticmethod
    def _authorities():
        return {_fingerprint(crt): ca_id
                for ca_id, crt in db.session.query(CA.id, CA.crt).filter(CA.crt.isnot(None))}

    def authority_of(self, fingerprint):
        """The number of the CA whose own certificate has this fingerprint, or None."""
        return self._authorities().get(fingerprint)

    def _build_fingerprint_index(self) -> Dict[str, int]:
        """Build { sha256_hex: cert_id } from UCM certificate inventory."""
        global _fingerprint_cache, _cache_built_at, _cache_state

        now = time.time()
        # A certificate issued or renewed since, on any node, is not "not in inventory"
        state = tuple(db.session.query(
            func.count(Certificate.crt), func.count(Certificate.id), func.max(Certificate.id),
            func.max(Certificate.renewed_at)).one())
        fresh = _cache_built_at and (now - _cache_built_at) < _CACHE_TTL_SECONDS
        if fresh and state == _cache_state:
            return _fingerprint_cache

        rows = Certificate.query.filter(Certificate.crt.isnot(None)).with_entities(Certificate.id, Certificate.crt)
        if fresh and _cache_state[2]:
            # Certificates added or renewed and nothing else: only those are read
            crts, ids, last, renewed_at = _cache_state
            added = Certificate.id > last
            renewed = Certificate.renewed_at >= renewed_at if renewed_at else Certificate.renewed_at.isnot(None)
            more = db.session.query(func.count(Certificate.crt), func.count(Certificate.id)).filter(added).one()
            if (crts + more[0], ids + more[1]) == state[:2]:
                read = rows.filter(db.or_(added, renewed)).all()
                gone = {cert_id for cert_id, _crt in read}
                _fingerprint_cache = {**{f: i for f, i in _fingerprint_cache.items() if i not in gone}, **_prints(read)}
                _cache_state = state
                return _fingerprint_cache

        logger.debug("Building certificate fingerprint index...")
        index = _prints(rows.all())
        _fingerprint_cache = index
        _cache_built_at, _cache_state = now, state
        logger.debug(f"Fingerprint index built: {len(index)} certificates")
        return index

    @staticmethod
    def invalidate_fingerprint_cache():
        """Call when UCM certs change (issue, import, delete)."""
        global _cache_built_at
        _cache_built_at = None
