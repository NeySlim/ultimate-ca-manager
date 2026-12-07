"""The CAA issuer domain names of the local ACME server."""
import logging

logger = logging.getLogger(__name__)


def _configured_identifiers() -> list:
    from models import SystemConfig
    try:
        cfg = SystemConfig.query.filter_by(key='acme_caa_identifiers').first()
        return [v.strip() for v in (cfg.value or '').split(',') if v.strip()] if cfg else []
    except Exception as exc:
        logger.warning(f"Could not read acme_caa_identifiers: {exc}")
        return []


def configured_caa_identities() -> list:
    """``acme_caa_identifiers``, else a configured ``acme_public_vhost``; never the request's Host,
    which a client chooses (RFC 8659 §4.2: the issuer domain names are the CA's own)."""
    configured = _configured_identifiers()
    if configured:
        return configured
    try:
        from utils.acme_public_url import _configured_acme_host_port, is_valid_public_vhost
        host, _port = _configured_acme_host_port()
    except Exception:  # noqa: BLE001
        return []
    return [host.lower()] if is_valid_public_vhost(host) else []


def caa_identities(req=None) -> list:
    """The configured ``acme_caa_identifiers``, else the public ACME host.

    The directory's ``caaIdentities`` and the finalize CAA check both read this
    list (RFC 8555 §7.1.1: the same strings the server expects in CAA records).
    A CA in CA/Browser Forum mode reads ``configured_caa_identities`` instead.
    """
    configured = _configured_identifiers()
    if configured:
        return configured
    try:
        from flask import request
        from utils.acme_public_url import get_acme_public_host
        return [get_acme_public_host(req if req is not None else request)]
    except Exception:
        return []
