"""The ACME terms of service: one text for the settings, the /acme/terms page and what a client agrees to."""
import json

KEY = 'acme.terms_of_service'
DEFAULT = {
    'title': 'Terms of Service',
    'body': ('By using this ACME server, you agree to these terms.\n\n1. No abusive or unlawful use.\n'
             '2. Rate limits apply: excessive requests may be temporarily blocked.\n'
             '3. Accounts that violate these terms may be revoked.'),
}


def terms_of_service():
    """``{'title', 'body'}`` in force: the default until a text is saved; one saved empty stays empty."""
    from models import SystemConfig
    row = SystemConfig.query.filter_by(key=KEY).first()
    try:
        stored = json.loads(row.value) if row and row.value else None
    except (TypeError, ValueError):
        stored = None
    if not isinstance(stored, dict):
        return dict(DEFAULT)
    return {field: str(stored.get(field) or '') for field in DEFAULT}


def directory_meta(base_url):
    """The directory's ``termsOfService`` (RFC 8555 §7.1.1, optional): absent when the terms are saved empty."""
    held = terms_of_service()
    return {'termsOfService': f'{base_url}/acme/terms'} if any(text.strip() for text in held.values()) else {}
