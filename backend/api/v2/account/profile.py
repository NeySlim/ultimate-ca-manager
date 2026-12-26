import re
import logging
import threading

from flask import request, g
from models import db, User
from models.user import local_email_holder, local_email_taken
from utils.response import success_response, error_response
from utils.db_transaction import safe_commit
from utils.datetime_utils import utc_isoformat
from auth.unified import require_auth
from auth.session_reverify import check_session_password
from api.v2.sso.account_state import SSO_NO_PASSWORD
from auth.twofa_enforcement import enforcement_active_for, second_factor_methods

from . import bp

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# User preferences (issue #73)
#
# Stored as a JSON object in ``users.preferences`` so they follow the user
# across browsers and devices instead of being limited to localStorage.
# ---------------------------------------------------------------------------

# Registry ids as the shell pins them: the server does not know the frontend
# registry, only the id format and the cap of three.
_PIN_ID = re.compile(r'^[A-Za-z][A-Za-z0-9_-]{0,39}$')
MAX_PINS = 3


def _valid_pins(v):
    return (isinstance(v, list) and len(v) <= MAX_PINS
            and all(isinstance(i, str) and _PIN_ID.fullmatch(i) for i in v)
            and len(set(v)) == len(v))


def _valid_inspector(v):
    if not isinstance(v, dict) or set(v) - {'position', 'height', 'width'}:
        return False
    if 'position' in v and v['position'] not in ('bottom', 'right'):
        return False
    for key, lo, hi in (('height', 160, 4000), ('width', 280, 4000)):
        if key in v and not (type(v[key]) is int and lo <= v[key] <= hi):
            return False
    return True


def _valid_dashboard(value):
    """Overview layout: card ids in display order, hidden and folded card ids, and the queue's unfolding."""
    ids = lambda v: isinstance(v, list) and len(v) <= 20 and all(  # noqa: E731
        isinstance(i, str) and 1 <= len(i) <= 30 for i in v)
    return (isinstance(value, dict) and set(value) <= {'order', 'hidden', 'folded', 'queueShowAll'}
            and ids(value.get('order', [])) and ids(value.get('hidden', []))
            and ids(value.get('folded', []))
            and isinstance(value.get('queueShowAll', False), bool))


# The bell's read marks: item keys such as ``approval_pending:12``, newest last.
_READ_KEY = re.compile(r'^[A-Za-z0-9_.:-]{1,120}$')
MAX_READ_MARKS = 200


def _valid_notifications_read(v):
    return (isinstance(v, list) and len(v) <= MAX_READ_MARKS
            and all(isinstance(i, str) and _READ_KEY.fullmatch(i) for i in v)
            and len(set(v)) == len(v))


# Whitelist of allowed preference keys + value validators. Anything not listed here is
# silently dropped to avoid storing arbitrary blobs (a bad pin list is refused instead).
_PREF_VALIDATORS = {
    'language': lambda v: isinstance(v, str) and 1 <= len(v) <= 10,
    'theme_family': lambda v: isinstance(v, str) and 1 <= len(v) <= 30,
    'theme_mode': lambda v: v in ('light', 'dark', 'system'),
    'density': lambda v: v in ('compact', 'comfortable', 'spacious'),
    'sidebar_collapsed': lambda v: isinstance(v, bool),
    'dashboard': _valid_dashboard,
    'force_desktop': lambda v: isinstance(v, bool),
    'pins': _valid_pins,
    'notifications_read': _valid_notifications_read,
    # `date_format`, `show_time` and `timezone` are deliberately absent. They
    # are instance-wide SystemConfig rows, served at the top level of the
    # same `/auth/verify` body that carries this blob, and that top-level
    # copy is the one the SPA applies. Accepting them here stored a second
    # value under the same name, echoed it back from
    # `GET /account/preferences`, and never acted on it: a user who turned
    # the clock off for themselves was told it had been saved and saw no
    # change anywhere.
    # Last version acknowledged in the post-update popup (#308)
    'update_popup_seen_version': lambda v: isinstance(v, str) and 1 <= len(v) <= 32,
    # Last version for which the admin dismissed the Ko-fi support card
    'kofi_seen_version': lambda v: isinstance(v, str) and 1 <= len(v) <= 32,
    # Inspector dock: anchor side and size; a malformed value is refused (400)
    'inspector': lambda v: _valid_inspector(v),
}


def _sanitize_preferences(payload):
    """Return only valid known preference keys."""
    if not isinstance(payload, dict):
        return {}
    cleaned = {}
    for key, value in payload.items():
        validator = _PREF_VALIDATORS.get(key)
        if validator is None:
            continue
        try:
            if validator(value):
                cleaned[key] = value
        except Exception:  # noqa: BLE001 - reject anything that explodes
            continue
    return cleaned


@bp.route('/api/v2/account/profile', methods=['GET'])
@require_auth(session_only=True)
def get_profile():
    """Get current user profile with full details"""
    user = db.session.get(User, g.current_user.id)
    if not user:
        return error_response('User not found', 404)

    return success_response(
        data={
            'id': user.id,
            'username': user.username,
            'email': getattr(user, 'email', None),
            'full_name': getattr(user, 'full_name', None),
            'role': user.role,
            'active': getattr(user, 'active', True),
            'created_at': utc_isoformat(user.created_at) if hasattr(user, 'created_at') and user.created_at else None,
            'last_login': utc_isoformat(user.last_login) if hasattr(user, 'last_login') and user.last_login else None,
            'login_count': getattr(user, 'login_count', 0),
            'two_factor_enabled': getattr(user, 'totp_confirmed', False),
            'webauthn_2fa': bool(user.webauthn_2fa),
            'two_factor_enforced': enforcement_active_for(user),
            'two_factor_methods': second_factor_methods(user),
            # Which proof a change of sign-in credentials asks: the password, else the TOTP code
            'has_local_password': user.password_hash != SSO_NO_PASSWORD,
            'password_changed_at': utc_isoformat(user.password_changed_at) if hasattr(user, 'password_changed_at') and user.password_changed_at else None,
        }
    )


@bp.route('/api/v2/account/profile', methods=['PATCH'])
@require_auth(session_only=True)
def update_profile():
    """
    Update current user profile

    PATCH /api/account/profile
    Body: {
        "email": "new@email.com",
        "full_name": "John Doe",
        "timezone": "UTC"
    }
    """
    data = request.json

    if not data:
        return error_response('No data provided', 400)

    user = g.current_user
    old_email = user.email
    moved = 'email' in data and (data['email'] or None) != (old_email or None)

    # Update allowed fields
    if 'email' in data:
        email = data['email']
        if email and not re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email):
            return error_response('Invalid email format', 400)
        # E-mail is unique among local accounts (#136); ix_users_email_local refuses a race
        if email and user.is_local and local_email_holder(email, other_than=user.id) is not None:
            return error_response('Email already in use', 409)
        if moved:
            refused = email_move_refused(user, data.get('current_password'))
            if refused:
                return refused
        user.email = email

    if 'full_name' in data:
        user.full_name = data.get('full_name')

    if 'timezone' in data:
        user.timezone = data.get('timezone', 'UTC')

    uid, email = user.id, data.get('email')
    ok, _err = safe_commit(logger, "Failed to update profile",
                           on_conflict=lambda: local_email_taken(email, other_than=uid))
    if not ok:
        return _err
    if moved:
        record_email_change(user, old_email, email)

    return success_response(
        data={
            'id': user.id,
            'username': user.username,
            'email': getattr(user, 'email', None),
            'full_name': getattr(user, 'full_name', None),
            'timezone': getattr(user, 'timezone', 'UTC')
        },
        message='Profile updated successfully'
    )


def email_move_refused(user, current):
    """The address receives the password-reset link: moving it proves the password, which
    an account without one cannot give. Before any field changes: its counter commits."""
    if user.password_hash == SSO_NO_PASSWORD:
        return None
    if not isinstance(current, str) or not current:
        return error_response('Enter your current password to change the email', 403,
                              details={'reauth': 'password'})
    return check_session_password(
        user, current, error_response('Current password is incorrect', 403,
                                      details={'reauth': 'password'}))


def record_email_change(user, old_email, new_email):
    """Audit the change and tell the old address; a failed notice never undoes it."""
    from html import escape
    from flask import current_app
    from services.audit_service import AuditService
    AuditService.log_action(
        action='profile_email_change',
        resource_type='user',
        resource_id=str(user.id),
        resource_name=user.username,
        details=f'Email changed from {old_email or "(none)"} to {new_email or "(none)"}',
        success=True,
    )
    if not old_email:
        return
    username = user.username
    message = (
        f'The email of the UCM account <strong>{escape(username)}</strong> was changed '
        f'from {escape(old_email)} to {escape(new_email or "(none)")}. If you did not make '
        'this change, contact your administrator: password reset links now go to the new address.')

    def send():
        try:
            from services.notification_service import NotificationService
            sent = NotificationService.send_email(
                to=old_email, subject='UCM - Account email changed', template='generic',
                context={'message': message})
            if not sent:
                logger.warning('Email change notice to the old address of %s not sent', username)
        except Exception as exc:  # noqa: BLE001 - the change stands without its notice
            logger.warning('Email change notice to the old address of %s failed: %s',
                           username, type(exc).__name__)

    app = current_app._get_current_object()
    if app.config.get('TESTING'):
        send()  # inline on the caller's session (a single shared connection in tests)
        return

    def run():
        with app.app_context():
            send()
    # The relay is reached off the request: a slow or dead one never holds the reply
    threading.Thread(target=run, name='email-change-notice', daemon=True).start()


@bp.route('/api/v2/account/preferences', methods=['GET'])
@require_auth(session_only=True)
def get_preferences():
    """Return the current user's stored preferences."""
    user = db.session.get(User, g.current_user.id)
    if not user:
        return error_response('User not found', 404)
    return success_response(data=user.get_preferences())


@bp.route('/api/v2/account/preferences', methods=['PUT'])
@require_auth(session_only=True)
def update_preferences():
    """
    Replace the current user's preferences with the provided object.

    Body: { "language": "fr", "theme_mode": "dark", "theme_family": "gray", ... }
    Unknown keys are dropped. Returns the persisted preferences.
    """
    payload = request.get_json(silent=True)
    if payload is None:
        return error_response('JSON body required', 400)

    user = db.session.get(User, g.current_user.id)
    if not user:
        return error_response('User not found', 404)

    # A bad pin list is refused with 400, not silently dropped like other bad values.
    if isinstance(payload, dict) and 'pins' in payload and not _valid_pins(payload['pins']):
        return error_response('pins must be a list of at most 3 distinct module ids', 400)

    if (isinstance(payload, dict) and 'notifications_read' in payload
            and not _valid_notifications_read(payload['notifications_read'])):
        return error_response(
            f'notifications_read must be a list of at most {MAX_READ_MARKS} distinct item keys', 400)

    # PUT replaces; PATCH would merge — frontend currently uses PUT after
    # merging client-side, which keeps the contract simple.
    cleaned = _sanitize_preferences(payload)
    if isinstance(payload, dict) and 'inspector' in payload and 'inspector' not in cleaned:
        return error_response('Invalid inspector preference', 400)
    try:
        user.set_preferences(cleaned)
        db.session.commit()
    except Exception as exc:  # noqa: BLE001
        db.session.rollback()
        logger.error(f"Failed to save preferences for user {user.id}: {exc}")
        return error_response('Failed to save preferences', 500)

    return success_response(data=cleaned, message='Preferences updated')
