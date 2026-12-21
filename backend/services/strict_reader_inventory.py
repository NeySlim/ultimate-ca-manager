"""Stored certificates and CAs that strict X.509 readers refuse: a non-ASCII IA5String
(emailAddress, domainComponent) or an off-alphabet PrintableString in the subject or
the issuer, an empty or non-ASCII subjectAltName. UCM 3.11 still reads them; a newer
cryptography release will not, so they are to be renewed or reissued."""
import base64
import logging
import threading

from sqlalchemy import func, select

from models import CA, Certificate, db
from utils.strict_readers import certificate_defects

logger = logging.getLogger(__name__)

_cache = {'key': None, 'items': None}
_lock = threading.Lock()


def _der(crt):
    """DER of a stored certificate (base64 of its PEM), None when it is not one."""
    try:
        pem = base64.b64decode(crt).decode('ascii')
        body = ''.join(line for line in pem.splitlines() if line and not line.startswith('-----'))
        return base64.b64decode(body)
    except (ValueError, UnicodeDecodeError):
        return None


def describe(defects) -> list:
    """The defects in words, for the log and the API."""
    words = [f'subject {label} ({kind})' for label, kind in defects.subject]
    words += [f'issuer {label} ({kind})' for label, kind in defects.issuer]
    if defects.empty_san:
        words.append('empty subjectAltName')
    words += [f'subjectAltName {kind} (IA5String)' for kind, _value in defects.san]
    return words


def _scan(model, kind):
    for row_id, refid, name, crt in (db.session.query(model.id, model.refid, model.descr, model.crt)
                                     .filter(model.crt.isnot(None)).order_by(model.id).yield_per(500)):
        der = _der(crt)
        defects = certificate_defects(der) if der else None
        if defects:
            yield {'type': kind, 'id': row_id, 'refid': refid, 'name': name, 'defects': describe(defects)}


def inventory() -> list:
    """Every stored CA, then certificate, that strict readers refuse, with its defects."""
    return list(_scan(CA, 'ca')) + list(_scan(Certificate, 'certificate'))


def _fingerprint():
    """Changes when a row is added or removed, read in one statement; issuance and renewal
    no longer write a defect."""
    columns = [select(aggregate).scalar_subquery() for model in (CA, Certificate)
               for aggregate in (func.count(model.id), func.max(model.id))]
    return tuple(db.session.query(*columns).one())


def cached_inventory() -> list:
    """inventory(), read again only when the rows have changed since the last read."""
    key = _fingerprint()
    with _lock:
        if _cache['key'] == key:
            return _cache['items']
    items = inventory()
    with _lock:
        _cache['key'], _cache['items'] = key, items
    return items


def log_at_startup():
    """One WARNING naming the count and the refids, when there is any."""
    items = cached_inventory()
    if not items:
        return
    cas = [i['refid'] for i in items if i['type'] == 'ca']
    certs = [i['refid'] for i in items if i['type'] == 'certificate']
    logger.warning(
        '%d stored certificate(s) carry values strict X.509 readers refuse (non-ASCII e-mail '
        'address or domainComponent, empty or non-ASCII subjectAltName): renew or reissue them, '
        'a future cryptography release will not read them. CAs: %s. Certificates: %s',
        len(items), ', '.join(cas) or 'none', ', '.join(certs) or 'none')
