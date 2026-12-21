"""Stored certificates and CAs that strict X.509 readers refuse: a non-ASCII IA5String
(emailAddress, domainComponent) or an off-alphabet PrintableString in the subject or
the issuer, an empty or non-ASCII subjectAltName. UCM 3.11 still reads them; a newer
cryptography release will not, so they are to be renewed or reissued."""
import base64
import logging
import threading

from sqlalchemy import func

from models import CA, Certificate, db
from utils.strict_readers import certificate_defects

logger = logging.getLogger(__name__)

_cache = {'marks': {}, 'items': {}}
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


def _item(kind, row_id, refid, name, crt):
    der = _der(crt)
    defects = certificate_defects(der) if der else None
    if defects:
        return {'type': kind, 'id': row_id, 'refid': refid, 'name': name, 'defects': describe(defects)}
    return None


def _scan(model, kind, ids=None, wanted=None):
    """Items of the rows named by *ids* (every row when None); a row outside *wanted* is not decoded."""
    query = db.session.query(model.id, model.refid, model.descr, model.crt).filter(model.crt.isnot(None))
    if ids is not None:
        query = query.filter(model.id.in_(sorted(ids)))
    for row in query.order_by(model.id).yield_per(500):
        if wanted is not None and row[0] not in wanted:
            continue
        item = _item(kind, *row)
        if item:
            yield item


def inventory() -> list:
    """Every stored CA, then certificate, that strict readers refuse, with its defects."""
    return list(_scan(CA, 'ca')) + list(_scan(Certificate, 'certificate'))


_MODELS = (('ca', CA), ('certificate', Certificate))
# Base64 characters of crt read as its mark: they hold the end of the signature, which
# ends the DER, so a new certificate written in place changes them
_MARK_TAIL = 128


def _marks(model):
    """{id: mark} of the stored rows; the mark changes with every write of crt, its name or refid.
    Read from the database, so a write by another node shows as well."""
    length = func.length(model.crt)
    rows = (db.session.query(model.id, model.refid, model.descr, length,
                             func.substr(model.crt, length - (_MARK_TAIL - 1)))
            .filter(model.crt.isnot(None)))
    return {row_id: mark for row_id, *mark in rows}


def cached_inventory() -> list:
    """inventory(), reading again only the rows whose mark changed since the last read."""
    with _lock:
        for kind, model in _MODELS:
            marks, known = _marks(model), _cache['marks'].setdefault(kind, {})
            items = _cache['items'].setdefault(kind, {})
            changed = [row_id for row_id, mark in marks.items() if known.get(row_id) != tuple(mark)]
            for row_id in set(known) - set(marks):
                known.pop(row_id)
                items.pop(row_id, None)
            for row_id in changed:
                items.pop(row_id, None)
            # Past one batch, one streamed read of every row costs fewer statements than id lists
            batches = [changed[i:i + 500] for i in range(0, len(changed), 500)] if len(changed) <= 500 else [None]
            wanted = set(changed)
            for batch in batches:
                for item in _scan(model, kind, batch, wanted):
                    items[item['id']] = item
            for row_id in changed:
                known[row_id] = tuple(marks[row_id])
        return [_cache['items'][kind][i] for kind, _model in _MODELS for i in sorted(_cache['items'][kind])]


# The startup line names this many refids, then how many more there are
LOG_MAX_REFIDS = 50


def _bounded(refids):
    shown = ', '.join(refids[:LOG_MAX_REFIDS]) or 'none'
    more = len(refids) - LOG_MAX_REFIDS
    return f'{shown} and {more} more' if more > 0 else shown


def log_at_startup():
    """One WARNING naming the count and the refids, when there is any."""
    items = cached_inventory()
    if not items:
        return
    cas = [i['refid'] for i in items if i['type'] == 'ca']
    certs = [i['refid'] for i in items if i['type'] == 'certificate']
    logger.warning(
        '%d stored certificate(s) carry values strict X.509 readers refuse (a non-ASCII e-mail '
        'address or domainComponent, or an off-alphabet PrintableString, in the subject or the '
        'issuer; an empty or non-ASCII subjectAltName): renew or reissue them, a future '
        'cryptography release will not read them. CAs: %s. Certificates: %s',
        len(items), _bounded(cas), _bounded(certs))


def start_startup_log(app):
    """log_at_startup() in a daemon thread: the scheduler's loop does not wait for the read."""
    def run():
        try:
            with app.app_context():
                log_at_startup()
        except Exception as e:
            logger.warning('Certificates strict readers refuse not inventoried (non-fatal): %s',
                           type(e).__name__)
    thread = threading.Thread(target=run, name='strict-reader-inventory', daemon=True)
    thread.start()
    return thread
