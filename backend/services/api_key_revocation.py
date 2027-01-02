"""Revoke-then-delete of an API key, shared by its owner and an administrator, and the end of the
keys it created: a key stops working with the key it descends from."""
import logging

from flask import g

from models import db
from models.api_key import APIKey
from services.audit_service import AuditService
from utils.db_transaction import safe_commit
from utils.response import error_response

logger = logging.getLogger(__name__)


def descendants(key_hash):
    """Every key that descends from the key of this hash, whatever its state."""
    found, seen, frontier = [], {key_hash}, [key_hash]
    while frontier:
        rows = APIKey.query.filter(APIKey.parent_key_hash.in_(frontier)).all()
        frontier = []
        for row in rows:
            if row.key_hash not in seen:
                seen.add(row.key_hash)
                found.append(row)
                frontier.append(row.key_hash)
    return found


def end_descendants(key_hash):
    """Revoke, uncommitted, the active keys descending from this hash; returns how many."""
    ended = 0
    for row in descendants(key_hash):
        if row.is_active:
            row.is_active = False
            ended += 1
    return ended


def created_suffix(count):
    """What an audit text adds for the keys a change ended."""
    if not count:
        return ''
    return f' and {count} key{"s" if count != 1 else ""} it created'


def revoke_or_delete(api_key, action_prefix, details):
    """Revoke a usable key (kept for audit history), delete a revoked or expired one; in both
    cases its descendants are revoked in the same transaction, which frees their places.

    ``details(verb, name)`` builds the audit text. Returns (verb, error_response):
    verb is 'revoked' or 'deleted', and the error response is None unless the
    commit failed or an API key asks to delete.
    """
    from services.code_signing import profiles
    refused = profiles.session_only(api_key)
    if refused:
        return None, refused
    key_id, key_name, reference = api_key.id, api_key.name, profiles.reference_suffix(api_key)
    usable = api_key.is_active and not api_key.is_expired
    # A key only revokes: the inactive row of a retired secret stays, or a merged archive revives it
    if not usable and getattr(g, 'auth_method', None) == 'api_key':
        return None, error_response('An API key cannot delete a revoked or expired key; a signed-in session deletes it', 403)
    ended = end_descendants(api_key.key_hash)
    if usable:
        api_key.is_active = False
        verb, suffix = 'revoked', 'revoke'
    else:
        profiles.drop_links([api_key.key_hash])
        db.session.delete(api_key)
        verb, suffix = 'deleted', 'delete'
    ok, err = safe_commit(logger, f'Failed to {suffix} API key')
    if not ok:
        return None, err

    AuditService.log_action(
        action=f'{action_prefix}_{suffix}',
        resource_type='api_key',
        resource_id=str(key_id),
        resource_name=key_name,
        details=details(verb.capitalize(), key_name) + reference + created_suffix(ended),
        success=True,
    )
    return verb, None
