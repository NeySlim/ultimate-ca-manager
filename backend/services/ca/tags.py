"""The free tag of a CA (issue #499): it sorts CAs and certificates in lists. It grants nothing and
is read by no certificate, CRL or issuance decision."""
import unicodedata

from sqlalchemy import and_, or_, true

from auth import ca_scope
from models import CA, Certificate, db

TAG_MAX = 64


def normalized(value):
    """``(tag or None, error or None)``: edges trimmed, inner spaces reduced to one, blank is no tag."""
    if value is None:
        return None, None
    if not isinstance(value, str):
        return None, 'tag must be a string or null'
    if any(unicodedata.category(ch) in ('Cc', 'Cs') for ch in value):
        return None, 'tag may not hold control characters'
    tag = ' '.join(unicodedata.normalize('NFC', value).split())
    if len(tag) > TAG_MAX:
        return None, f'tag must be {TAG_MAX} characters or fewer'
    return tag or None, None


def _key(tag):
    """What two spellings of one tag share."""
    return ' '.join(unicodedata.normalize('NFC', tag).split()).casefold()


def to_store(value, own_id=None):
    """``normalized``, in the spelling another CA already gives this tag (*own_id*: the CA written)."""
    tag, error = normalized(value)
    if tag is None:
        return tag, error
    stored = db.session.query(CA.id, CA.tag).filter(CA.tag.isnot(None)).order_by(CA.id)
    return next((held for ca_id, held in stored if ca_id != own_id and _key(held) == _key(tag)), tag), None


def effective(cas=None):
    """``{refid: (effective tag or None, inherited)}`` of every CA: its own tag, else that of its
    nearest tagged ancestor. *cas* is the whole table when loaded, else one query reads it."""
    if cas is None:
        cas = db.session.query(CA.refid, CA.caref, CA.tag)
    rows = {ca.refid: (ca.caref, ca.tag) for ca in cas}
    return {refid: _nearest(refid, rows.get) for refid in rows}


def effective_of(ca):
    """``(effective tag or None, inherited)`` of one CA, a query per untagged ancestor."""
    def read(refid):
        if refid == ca.refid:
            return ca.caref, ca.tag
        return db.session.query(CA.caref, CA.tag).filter(CA.refid == refid).first()
    return _nearest(ca.refid, read)


def _nearest(refid, read):
    seen, at = set(), refid
    # A loop of parents ends where it closes
    while at and at not in seen:
        seen.add(at)
        row = read(at)
        if row is None:
            break
        at, tag = row
        if tag:
            return tag, len(seen) > 1
    return None, False


def matching(values, tags):
    """The refids of *tags* (an ``effective`` answer) whose tag is one of *values*, any case; '' is no tag."""
    wanted = {_key(value) for value in values}
    return {refid for refid, (tag, _inherited) in tags.items() if _key(tag or '') in wanted}


def certificate_condition(values):
    """Condition on Certificate: its CA's effective tag is one of *values*. Without a CA known here
    a certificate is untagged; under a CA the caller does not read it answers no value, '' included.
    To be ANDed with the caller's scope, never in its place."""
    tags = effective()
    named = and_(Certificate.caref.in_(sorted(matching(values, tags))),
                 ca_scope.scope_condition(ca_scope.scope_of('read:cas')))
    if not any(_key(value) == '' for value in values):
        return named
    return or_(named, Certificate.caref.is_(None), Certificate.caref.notin_(sorted(tags)) if tags else true())
