"""Turning the CA/Browser Forum mode on and off, and the mode of a new CA (#483)."""
from __future__ import annotations

from typing import Optional

from .errors import CabfRefused, Requirement
from .mode import DEFAULT_VALIDATION_TYPE, MIN_NODE_VERSION, VALIDATION_TYPES


def normalize_validation_type(value):
    """(type, error): dv, ov, iv or ev; None or '' clears it."""
    if value in (None, ''):
        return None, None
    if isinstance(value, str) and value.strip().lower() in VALIDATION_TYPES:
        return value.strip().lower(), None
    return None, f'cabfValidationType must be one of {", ".join(VALIDATION_TYPES)}'


def refuse_older_nodes() -> None:
    """CabfRefused while a running node is older than the mode: it would sign unchecked (HA); else
    the keys such a node generated during the upgrade are recorded (BR 6.1.1.3)."""
    from services.scheduler_leader import cluster_nodes_below
    older = cluster_nodes_below(MIN_NODE_VERSION)
    if older:
        raise CabfRefused([Requirement(
            '-', 'cabf.cluster_node_version',
            f'node(s) {", ".join(older)} run a version older than {MIN_NODE_VERSION} and would ignore '
            'the mode: update every node first', {'nodes': ', '.join(older), 'version': MIN_NODE_VERSION})])
    from models.generated_key import record_older_node_keys
    record_older_node_keys()


def require_weak_key_lists() -> None:
    """CabfRefused when the Debian weak key lists are not in place and cannot be put there:
    no CA enters the mode without them (BR 6.1.1.3)."""
    from . import weak_key_lists
    try:
        weak_key_lists.ensure_lists()
    except weak_key_lists.ListsUnavailable as exc:
        raise CabfRefused([Requirement('6.1.1.3', 'cabf.weak_key_list_unavailable', str(exc),
                                       {'variant': 'detail', 'detail': str(exc)})]) from exc


def _tls_ekus(extended_key_usage) -> bool:
    """A CA certificate built with these EKU names or OIDs may issue TLS server certificates."""
    if not extended_key_usage:
        return True
    from utils.eku_validation import normalize_extra_ekus
    oids, _err = normalize_extra_ekus(extended_key_usage)
    return bool(set(oids or ()) & {'1.3.6.1.5.5.7.3.1', '2.5.29.37.0'})


def requested_for_new_ca(parent, requested: Optional[bool], extended_key_usage=None) -> bool:
    """Whether a new CA's own signature or its parent's is gated; refuses, before any signature,
    what cannot be created in the mode."""
    if parent is None:
        if requested:
            refuse_older_nodes()
            require_weak_key_lists()
        return bool(requested)
    if requested and not parent.cabf_mode:
        raise ValueError('cabfMode: the parent CA is not in CA/Browser Forum mode; create the subordinate, '
                         'then turn the mode on, which runs its preflight')
    if parent.cabf_mode:
        tls = _tls_ekus(extended_key_usage)
        if tls and requested is False:
            raise ValueError(f'BR 1.1: a TLS subordinate of {parent.descr}, which is in CA/Browser Forum mode, '
                             'is in the mode too')
        if not tls and requested:
            raise ValueError('BR 7.1.2.3: a CA whose certificate excludes serverAuth issues out of scope of '
                             'the Baseline Requirements and cannot be in CA/Browser Forum mode')
        refuse_older_nodes()
        require_weak_key_lists()
    return bool(parent.cabf_mode)


def enters_mode(parent, requested: Optional[bool], extended_key_usage=None) -> bool:
    """Whether a new CA is in the mode from its creation: a root asking for it, a TLS subordinate
    of a CA in it (the contradictions are refused by requested_for_new_ca)."""
    if parent is None:
        return bool(requested)
    return bool(parent.cabf_mode) and _tls_ekus(extended_key_usage)


PROTOCOL_BASE_URL_MISSING = Requirement(
    '4.9.7', 'cabf.protocol_base_url_missing',
    'no protocol base URL is configured: a CA created in CA/Browser Forum mode publishes its CRL from the '
    'start, at a CRL distribution point built on that URL')


def refuse_unpublished(base_url) -> None:
    """CabfRefused, before any key is generated, when a CA created in the mode could not publish its
    CRL (BR 4.9.7) in http (BR 7.1.2.11.2, as enter_published's preflight) or tell whether CAA
    records name it (BR 4.2.2.1)."""
    from .issuance import caa_identity_violations
    from .preflight import _url_findings
    missing = [] if base_url else [PROTOCOL_BASE_URL_MISSING]
    if base_url:  # the preflight's finding, on the URL the CA would get (its name not chosen yet)
        missing += [Requirement(f['section'], f['code'], f['message'], f.get('params')) for f in _url_findings(
            [f'{base_url}/cdp/<CA>.crl'], ('http',), '7.1.2.11.2', 'cabf.cdp_not_http', 'CRL distribution point')]
    missing += caa_identity_violations()
    if missing:
        raise CabfRefused(missing)


def enter_published(ca, base_url, keep_http_cdp: bool = False) -> None:
    """Points the CRL distribution point of *ca*, created in the mode, at *base_url* (*keep_http_cdp*:
    unless the operator already set it in http), then refuses it as the preflight would (the row
    is not committed yet)."""
    from .preflight import activation_findings, blockers
    urls = ca.get_cdp_urls() if keep_http_cdp else []
    if not (urls and all(url.lower().startswith('http://') for url in urls)):
        if not base_url:
            raise CabfRefused([PROTOCOL_BASE_URL_MISSING])
        ca.set_cdp_urls([f"{base_url}/cdp/{ca.url_ref}.crl"])
    ca.cdp_enabled = True
    found = blockers(activation_findings(ca))
    if found:
        raise CabfRefused([Requirement(f['section'], f['code'], f['message'], f.get('params')) for f in found])


def mode_of_new_ca(parent, requested: Optional[bool], certificate) -> bool:
    """The mode of a CA created with *certificate*: a TLS subordinate of a CA in the mode is in it
    (BR 1.1, flowed down), a non-TLS one is out of scope (BR 7.1.2.3)."""
    from .preflight import _is_non_tls_ca
    if parent is None:
        return bool(requested)
    if not parent.cabf_mode:
        return False
    if _is_non_tls_ca(certificate):
        if requested:
            raise ValueError('BR 7.1.2.3: a CA whose certificate excludes serverAuth issues out of scope of '
                             'the Baseline Requirements and cannot be in CA/Browser Forum mode')
        return False
    if requested is False:
        raise ValueError(f'BR 1.1: a TLS subordinate of {parent.descr}, which is in CA/Browser Forum mode, '
                         'is in the mode too')
    return True


def default_validation_type(current) -> str:
    return current or DEFAULT_VALIDATION_TYPE


def refuse_unpublished_subordinate(parent, extended_key_usage) -> None:
    """Before *parent* signs a CA certificate outside create_internal_ca (CSR signed as a CA): the
    refusals a creation in the mode gives before any signature (requested_for_new_ca, refuse_unpublished)."""
    requested_for_new_ca(parent, None, extended_key_usage)
    if enters_mode(parent, None, extended_key_usage):
        from utils.protocol_url import get_protocol_base_url
        refuse_unpublished(get_protocol_base_url())


def flow_down(parent, ca, certificate) -> bool:
    """Puts *ca*, made under *parent* outside create_internal_ca (CSR signed, import), in the mode it
    inherits (BR 1.1); one holding a key publishes its CRL past the preflight's blockers (enter_published)."""
    if parent is None or not mode_of_new_ca(parent, None, certificate):
        return False
    from utils.datetime_utils import utc_now
    ca.cabf_mode = True
    ca.cabf_validation_type = default_validation_type(ca.cabf_validation_type)
    ca.cabf_enabled_at = utc_now()
    if ca.has_private_key:
        from utils.protocol_url import get_protocol_base_url
        enter_published(ca, get_protocol_base_url())
    return True


def flow_down_linked(cas) -> None:
    """flow_down for each CA of *cas*, new records of one import, once its caref is set: parents
    before children, so a chain imported under a CA in the mode is in it to its last subordinate."""
    from models import CA
    from .preflight import _certificate
    pending = [ca for ca in cas if ca.caref and not ca.cabf_mode]
    while pending:
        ready = [(parent, ca) for ca in pending
                 if (parent := CA.query.filter_by(refid=ca.caref).first()) is not None and parent.cabf_mode]
        if not ready:
            return
        for parent, ca in ready:
            flow_down(parent, ca, _certificate(ca))
            pending.remove(ca)



def key_arrived(ca, had_key) -> None:
    """A CA in the mode that held no key and now holds one publishes its CRL past the preflight's
    blockers (enter_published), as one created with it; CabfRefused leaves the caller to roll back."""
    if ca.cabf_mode and not had_key and ca.has_private_key:
        from utils.protocol_url import get_protocol_base_url
        enter_published(ca, get_protocol_base_url(), keep_http_cdp=True)
