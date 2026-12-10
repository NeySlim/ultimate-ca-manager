"""Certificates under a revoked CA (#479).

The certificate's own state does not change (neither its CRL nor its OCSP lists it), but path
validation fails under a revoked CA (RFC 5280 section 6): the API says so in ``chain_status``,
and the certificates neither revoked nor expired under one form the ``chain_revoked`` bucket,
out of valid and expiring, so the buckets still partition (utils/cert_status).
"""
import logging

from sqlalchemy import and_, false, not_, or_

from models import CA, Certificate, db
from models.ca import _request_cache, cached_scope
from utils.cert_status import expiring_condition, valid_condition
from utils.datetime_utils import utc_isoformat, utc_now

_CACHE = '_ucm_chain_revocation_by_refid'
_ALL = object()
_SERVED = object()
_OWN = object()
_EVERY = object()
_UNREADABLE_LOGGED = set()
logger = logging.getLogger(__name__)


def revoked_ca_facts(ca):
    """The revoked CA as the API names it: id, refid, name, date and reason."""
    from auth.ca_scope import covers, scope_of
    revoked_at, reason = ca.revocation_facts()
    # A CA out of the caller's read:cas scope is named, not identified (as related_* in #464)
    known = covers(scope_of('read:cas'), ca.id)
    return {'id': ca.id if known else None, 'refid': ca.refid if known else None,
            'name': ca.common_name or ca.descr, 'revoked_at': utc_isoformat(revoked_at), 'revoke_reason': reason}


def _any_served_cross():
    """Whether some CA serves a cross-certificate, asked once per request."""
    cache = _request_cache(_CACHE)
    if cache is not None and _SERVED in cache:
        return cache[_SERVED]
    from models.ca_cross_certificate import CACrossCertificate
    found = db.session.query(CACrossCertificate.id).filter(CACrossCertificate.served.is_(True)).first() is not None
    if cache is not None:
        cache[_SERVED] = found
    return found


def _served_path_culprit(ca):
    """The first revoked CA of the chain *ca* presents through a served cross-certificate, or None.
    A chain holding an unreadable certificate is left out (logged once per CA), never a failed request."""
    if not _any_served_cross():
        return None
    from utils.ca_chain import issuer_chain
    try:
        links = issuer_chain(ca)
    except (TypeError, ValueError) as exc:  # binascii.Error is a ValueError
        if ca.refid not in _UNREADABLE_LOGGED:
            _UNREADABLE_LOGGED.add(ca.refid)
            logger.warning("Served chain of CA %s not walked, a certificate on it is unreadable: %s", ca.descr, exc)
        return None
    return next((link.ca for link in links if link.ca.is_revoked), None)


@cached_scope
def ca_chain_revocation(ca):
    """``{'status': 'revoked' | 'broken', 'revoked_ca': facts or None, 'own_chain': bool}`` for what
    *ca* signs, or None. The primary chain and the path presented through a served cross-certificate
    both count; own_chain says the primary chain fails, which alone stops renewal under *ca*."""
    if ca is None:
        return None
    state, culprit = ca.chain_revocation_cause()
    own_chain = state is not None
    if state is None:
        culprit = _served_path_culprit(ca)
        state = 'revoked' if culprit is not None else None
    if state is None:
        return None
    return {'status': state, 'revoked_ca': revoked_ca_facts(culprit) if culprit is not None else None,
            'own_chain': own_chain}


@cached_scope
def chain_revocation_of(caref):
    """ca_chain_revocation of the CA *caref* names, walked once per CA and request (the list rows)."""
    if not caref:
        return None
    cache = _request_cache(_CACHE)
    if cache is not None and caref in cache:
        return cache[caref]
    value = ca_chain_revocation(CA.query.filter_by(refid=caref).first())
    if cache is not None:
        cache[caref] = value
    return value


@cached_scope
def revoked_chain_refids():
    """The refids of every CA under a revoked or broken chain, walked once per request."""
    cache = _request_cache(_CACHE)
    if cache is not None and _ALL in cache:
        return cache[_ALL]
    found = set()
    every_ca = CA.query.all()
    # Primed caches: the walks below run no query of their own, whatever the number of CAs
    from services.ca.list_prefetch import prime_chains
    prime_chains(every_ca, every_ca)
    # A served path fails only on a revoked CA: with none, no cross-certificate is read
    if cache is not None and _SERVED not in cache and not any(row.is_revoked for row in every_ca):
        cache[_SERVED] = False
    for ca in (row for row in every_ca if row.refid is not None):
        value = cache[ca.refid] if cache is not None and ca.refid in cache else ca_chain_revocation(ca)
        if cache is not None:
            cache[ca.refid] = value
        if value is not None:
            found.add(ca.refid)
    if cache is not None:
        cache[_ALL] = found
    return found


@cached_scope
def every_ca_of_request():
    """Every CA record, read once per request: the rows the dashboard queue judges in Python."""
    cache = _request_cache(_CACHE)
    if cache is not None and _EVERY in cache:
        return cache[_EVERY]
    every_ca = CA.query.order_by(CA.id).all()
    if cache is not None:
        cache[_EVERY] = every_ca
    return every_ca


@cached_scope
def own_chain_revoked_refids():
    """The refids of the CAs whose own chain is revoked, broken, or listed by an issuer's uploaded
    CRL, on hold included (CA.revoked_in_chain): the refusal of renewal (services/cert/renewal.py).
    A served cross path does not count."""
    cache = _request_cache(_CACHE)
    if cache is not None and _OWN in cache:
        return cache[_OWN]
    every_ca = every_ca_of_request()
    from services.ca.list_prefetch import prime_chains
    prime_chains(every_ca, every_ca)
    found = {ca.refid for ca in every_ca if ca.refid is not None and ca.revoked_in_chain}
    if cache is not None:
        cache[_OWN] = found
    return found


def chain_revoked_condition():
    """SQL condition: the certificate's CA, by caref, sits under a revoked or broken chain.
    Never NULL, so its negation keeps the certificates without caref."""
    refids = sorted(revoked_chain_refids())
    return and_(Certificate.caref.isnot(None), Certificate.caref.in_(refids)) if refids else false()


def chain_revoked_bucket(now=None):
    """The ``chain_revoked`` bucket and filter: neither revoked nor expired, under a revoked chain.
    It joins valid, expiring, expired and revoked as a fifth part of the certificates' partition."""
    now = now or utc_now()
    return and_(Certificate.revoked == False,  # noqa: E712
                or_(Certificate.valid_to.is_(None), Certificate.valid_to > now),
                chain_revoked_condition())


def sound_valid_condition(now=None):
    """The valid bucket: valid_condition outside a revoked chain."""
    return and_(valid_condition(now), not_(chain_revoked_condition()))


def sound_expiring_condition(now=None):
    """The expiring bucket: expiring_condition outside a revoked chain."""
    return and_(expiring_condition(now), not_(chain_revoked_condition()))
