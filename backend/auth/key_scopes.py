"""``/auth/verify`` tells an API key what it is and holds, never its owner's account details."""
from utils.datetime_utils import utc_isoformat


def api_key_identity(auth_result) -> dict:
    """``/auth/verify`` for an API key: the key, its owner's name and role, what it holds."""
    from models import db
    from models.api_key import APIKey
    user = auth_result['user']
    key = db.session.get(APIKey, auth_result.get('api_key_id')) if auth_result.get('api_key_id') else None
    return {
        'authenticated': True,
        'auth_method': 'api_key',
        'user_id': user.id,
        'user': {'id': user.id, 'username': user.username, 'role': user.role},
        'role': user.role,
        'permissions': auth_result['permissions'],
        'api_key': {
            'id': auth_result.get('api_key_id'),
            'name': auth_result.get('api_key_name'),
            'expires_at': utc_isoformat(key.expires_at) if key and key.expires_at else None,
        },
    }
