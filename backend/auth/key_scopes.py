"""What an API key must hold on a route that sessions reach without a named permission.

``require_auth(key_scopes=[...])`` leaves sessions as they are and asks a key for one of the
scopes, held on every CA or on some CAs only (#464). ``/auth/verify`` tells a key what it is,
never its owner's account details.
"""
from flask import has_request_context, jsonify, request

from utils.datetime_utils import utc_isoformat


# What the key of a code signing profile opens (#537); any other route refuses it, a new one included
SIGNING_ENDPOINTS = frozenset({'code_signing_v2.sign'})


class SigningKeyOnly(Exception):
    """The key of a code signing profile was presented to a route that is not for signing: answered 403."""

    def __init__(self):
        super().__init__('This API key only signs code, with the profile it was created for')


def hold_signing_key(api_key) -> None:
    """Raise SigningKeyOnly when *api_key*, made to sign code, is used for anything else."""
    from services.code_signing import profiles
    if has_request_context() and request.endpoint in SIGNING_ENDPOINTS:
        return
    if profiles.signs_code(api_key):
        raise SigningKeyOnly()


def key_scope_refusal(key_scopes, auth_result):
    """403 when an API key holds none of ``key_scopes``; None for a session or a key that holds one."""
    if not key_scopes or auth_result.get('auth_method') != 'api_key':
        return None
    from auth.unified import has_permission
    held = auth_result.get('permissions') or []
    limited = auth_result.get('ca_scope') or {}
    if any(has_permission(scope, held) or limited.get(scope) for scope in key_scopes):
        return None
    named = key_scopes[0] if len(key_scopes) == 1 else 'one of ' + ', '.join(key_scopes)
    return jsonify({
        'error': 'Forbidden',
        'message': f'This API key needs the scope {named}',
    }), 403


def api_key_identity(auth_result) -> dict:
    """``/auth/verify`` for an API key: the key, its owner's name and role, what it holds."""
    from auth.permissions import ca_scopes_payload
    from auth.session_payload import custom_role_name
    user = auth_result['user']
    return {
        'authenticated': True,
        'auth_method': 'api_key',
        'user_id': user.id,
        'user': {
            'id': user.id,
            'username': user.username,
            'role': user.role,
            'custom_role_name': custom_role_name(user),
        },
        'role': user.role,
        'permissions': auth_result['permissions'],
        'ca_scopes': ca_scopes_payload(auth_result.get('ca_scope') or {}),
        'api_key': {
            'id': auth_result.get('api_key_id'),
            'name': auth_result.get('api_key_name'),
            'expires_at': utc_isoformat(auth_result.get('api_key_expires_at')),
        },
    }
