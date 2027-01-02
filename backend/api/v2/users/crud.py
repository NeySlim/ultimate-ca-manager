"""
Users CRUD Operations
"""

from . import bp, validate_password_strength
from flask import request, g
import logging

from auth.unified import refuse_api_key_on_own_account, require_auth
from auth.session_reverify import check_session_password
from auth.session_start import keep_own_session
from auth.twofa_enforcement import lock_user
from auth.last_admin import is_last_active_admin, locked_user, reread_under_lock
from utils.request_fields import BOOL, CHECKED, CHECKED_SECRET, OPTIONAL_ID, Body, accepts, nullable, text
from utils.response import success_response, error_response, created_response
from auth.permissions import BUILTIN_ROLES
from utils.db_transaction import safe_commit
from sqlalchemy.exc import IntegrityError

from models import db, User
from models.user import local_email_holder, local_email_taken
from services.audit_service import AuditService
from services.audit.changes import changes, user_state
from services.deletion_blockers import parse_bulk_ids

logger = logging.getLogger(__name__)


def _cancelled_text(count):
    return f', {count} open approval request(s) cancelled' if count else ''


def _numbers(certificate_ids):
    return ', '.join(f'#{cid}' for cid in certificate_ids)


def _revoked_note(revoked, kept=()):
    """What a failure after the revocations must add: they are not undone, and the rows of
    the revoked certificates are already deleted, but for the ``kept`` ones."""
    deleted = [cid for cid in revoked if cid not in kept]
    parts = []
    if revoked:
        parts.append(f'Already revoked for this deletion: certificate(s) {_numbers(revoked)}')
    if deleted:
        parts.append(f'the row(s) of {_numbers(deleted)} are already deleted')
    if kept:
        parts.append(f'certificate(s) {_numbers(kept)} could not be deleted '
                     'and are still listed under Certificates')
    return '. ' + '; '.join(parts) if parts else ''


def _acme_untold(upstream):
    """``(meta, note)`` for the certificates of ``upstream`` (``(id, outcome, detail)``)
    whose ACME CA did not confirm the revocation, or ``(None, '')``."""
    from services.acme.upstream_revocation import NOT_ACME, OWED, REVOKED, local_only_message
    untold = [(cid, outcome, detail) for cid, outcome, detail in upstream
              if outcome not in (REVOKED, NOT_ACME)]
    if not untold:
        return None, ''
    meta = {'acme_local_only': [cid for cid, _o, _d in untold]}
    owed = [cid for cid, outcome, _d in untold if outcome == OWED]
    if owed:
        meta['acme_upstream_pending'] = owed
    note = ''.join(f' Certificate #{cid}: {local_only_message(outcome, detail)}'
                   for cid, outcome, detail in untold)
    return meta, note


def _unrevoked_entry(certificate_id):
    from models import Certificate
    row = db.session.get(Certificate, certificate_id)
    return {'id': certificate_id, 'serial_number': row.serial_number if row else None,
            'name': (row.descr or row.subject_cn if row else None) or f'Certificate #{certificate_id}'}


def _unrevoked_text(unrevoked):
    return ', '.join(f"#{c['id']} (serial {c['serial_number']})" for c in unrevoked)


def _withdraw_enrolled_certificates(user_id, actor, upstream=None):
    """Revoke each certificate the user enrolled for mTLS, then delete it with its
    enrolments, as removing the enrolment does. Returns ``(revoked, unrevoked, kept,
    None)`` or ``(None, None, None, refusal)``; ``upstream`` collects the ACME outcomes.

    A policy refusal is found before anything is revoked and blocks the deletion; a
    certificate the CA cannot revoke never does: it stays, with its enrolment, in
    ``unrevoked``. Withdrawn enrolments are committed before the user is touched.
    """
    from models import AuthCertificate
    from services.mtls_enrollment import removal_check, revoke_checked
    enrolments = AuthCertificate.query.filter_by(user_id=user_id).order_by(AuthCertificate.id).all()
    planned, bound, seen = [], [], set()
    for enrolment in enrolments:
        certificate_id, needs_revoking, refusal = removal_check(enrolment, actor)
        if refusal is not None:
            return None, None, None, refusal
        bound.append((enrolment.id, certificate_id))
        # Two enrolments of one certificate: revoked and deleted once
        if certificate_id is not None:
            if certificate_id in seen:
                continue
            seen.add(certificate_id)
        planned.append((enrolment, certificate_id, needs_revoking))
    withdrawn, revoked, unrevoked = [], [], []
    for enrolment, certificate_id, needs_revoking in planned:
        if needs_revoking:
            refusal = revoke_checked(enrolment, certificate_id, actor.username, upstream)
            if refusal is not None:
                unrevoked.append(_unrevoked_entry(certificate_id))
                continue
            revoked.append(certificate_id)
        if certificate_id:
            withdrawn.append(certificate_id)
    left_valid = {c['id'] for c in unrevoked}
    for enrolment_id, certificate_id in bound:
        if certificate_id is None or certificate_id not in left_valid:
            AuthCertificate.query.filter_by(id=enrolment_id).delete()
    if not safe_commit(logger, f'Withdraw the mTLS enrolments of user {user_id}')[0]:
        return revoked, unrevoked, withdrawn, None
    return revoked, unrevoked, _delete_withdrawn_certificates(withdrawn, actor.username), None


def _delete_withdrawn_certificates(certificate_ids, username):
    """Delete the withdrawn certificate rows; ids left behind."""
    from services.cert_service import CertificateService
    return [cid for cid in certificate_ids
            if not CertificateService.delete_certificate(cid, username=username)]


def _purge_user_dependencies(user_id):
    """Clean up all FK dependencies before hard-deleting a user.

    Its approval requests stay, under its name; those still open are cancelled.
    Returns ``(invalidated sessions, cancelled requests)`` for the audit detail.
    """
    from models.user import UserSession
    from services.approval_evidence import release_account
    actor = getattr(g, 'current_user', None)
    user = db.session.get(User, user_id)
    cancelled = release_account(user, getattr(actor, 'username', 'system'), getattr(actor, 'id', None)) if user else 0
    sessions_deleted = UserSession.query.filter_by(user_id=user_id).delete()

    # WebAuthn credentials + challenges
    try:
        from models import WebAuthnCredential, WebAuthnChallenge
        WebAuthnCredential.query.filter_by(user_id=user_id).delete()
        WebAuthnChallenge.query.filter_by(user_id=user_id).delete()
    except Exception as e:
        logger.debug(f"WebAuthn cleanup skipped for user {user_id}: {e}")

    # mTLS auth certificates
    try:
        from models import AuthCertificate
        AuthCertificate.query.filter_by(user_id=user_id).delete()
    except Exception as e:
        logger.debug(f"AuthCertificate cleanup skipped for user {user_id}: {e}")

    # Provider attachments (SQLite applies no ON DELETE CASCADE)
    from models import UserSSOIdentity
    UserSSOIdentity.query.filter_by(user_id=user_id).delete()
    # Sign-in tests keep an emptied row for a day: none outlives its owner, whose id may be reused
    from models.sso import SSOSignInTest
    SSOSignInTest.query.filter_by(user_id=user_id).delete()

    # SSO sessions
    try:
        from models import SSOSession
        SSOSession.query.filter_by(user_id=user_id).delete()
    except Exception as e:
        logger.debug(f"SSOSession cleanup skipped for user {user_id}: {e}")

    # API keys
    try:
        from models import APIKey
        from services.code_signing import profiles
        profiles.drop_links(h for (h,) in db.session.query(APIKey.key_hash).filter_by(user_id=user_id))
        APIKey.query.filter_by(user_id=user_id).delete()
    except Exception as e:
        logger.debug(f"APIKey cleanup skipped for user {user_id}: {e}")

    # Group memberships
    try:
        from models import GroupMember
        GroupMember.query.filter_by(user_id=user_id).delete()
    except Exception as e:
        logger.debug(f"GroupMember cleanup skipped for user {user_id}: {e}")

    # Key recovery requests keep their history; the account ids go (ON DELETE SET NULL,
    # which SQLite does not enforce here)
    try:
        from models import KeyRecoveryRequest
        for column in ('requested_by_id', 'decided_by_id'):
            KeyRecoveryRequest.query.filter(getattr(KeyRecoveryRequest, column) == user_id).update(
                {column: None}, synchronize_session=False)
    except Exception as e:
        logger.debug(f"KeyRecoveryRequest cleanup skipped for user {user_id}: {e}")

    # HSM providers created_by → NULL (nullable FK, preserve the provider)
    try:
        from models import HsmProvider
        HsmProvider.query.filter_by(created_by=user_id).update(
            {'created_by': None}, synchronize_session=False
        )
    except Exception as e:
        logger.debug(f"HsmProvider cleanup skipped for user {user_id}: {e}")

    return sessions_deleted, cancelled


@bp.route('/api/v2/users', methods=['GET'])
@require_auth(['read:users'])
def list_users():
    """
    List all users (admin only)

    Query params:
    - role: Filter by role (admin/operator/viewer)
    - active: Filter by active status (true/false)
    - search: Search username, email, full_name
    """
    # SECURITY: Only admins can list all users
    if g.current_user.role != 'admin':
        # Non-admins can only see themselves
        return success_response(data=[g.current_user.to_dict()])

    # Filters (support multi-select: ?role=admin&role=operator)
    role_list = request.args.getlist('role')
    active_str = request.args.get('active')
    search = request.args.get('search', '').strip()

    from sqlalchemy.orm import selectinload
    query = User.query.options(selectinload(User.sso_identities))

    if role_list:
        query = query.filter(User.role.in_(role_list))

    if active_str:
        active = active_str.lower() == 'true'
        query = query.filter_by(active=active)

    if search:
        safe_search = search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        search_pattern = f'%{safe_search}%'
        query = query.filter(
            db.or_(
                User.username.ilike(search_pattern, escape='\\'),
                User.email.ilike(search_pattern, escape='\\'),
                User.full_name.ilike(search_pattern, escape='\\')
            )
        )

    users = query.order_by(User.created_at.desc()).all()

    return success_response(
        data=[user.to_dict() for user in users]
    )


_ACCOUNT_FIELDS = {
    'username': text(80), 'email': nullable(text(255)), 'password': nullable(text(secret=True)),
    'full_name': nullable(text(255)), 'role': CHECKED, 'custom_role_id': OPTIONAL_ID, 'active': BOOL,
}
# What User.to_dict adds; the attachments and the second factor have their own routes
_ACCOUNT_READ_ONLY = (
    'id', 'custom_role_source', 'custom_role_name', 'totp_enabled', 'two_factor_enabled', 'webauthn_2fa',
    'force_password_change', 'created_at', 'last_login', 'login_count', 'failed_logins', 'auth_source',
    'sso_identities')


@bp.route('/api/v2/users', methods=['POST'])
@require_auth(['write:users'])
@accepts(Body(_ACCOUNT_FIELDS))
def create_user():
    """
    Create new user (admin only)

    POST /api/v2/users
    {
        "username": "john.doe",
        "email": "john@example.com",
        "password": "SecurePass123!",
        "full_name": "John Doe",
        "role": "operator"
    }
    """
    # SECURITY: Only admins can create users
    if g.current_user.role != 'admin':
        return error_response('Insufficient permissions', 403)

    data = request.get_json()

    # Required fields
    if not data.get('username'):
        return error_response('Username is required', 400)
    if not data.get('email'):
        return error_response('Email is required', 400)
    if not data.get('password'):
        return error_response('Password is required', 400)

    # SECURITY: Validate password strength with username check
    is_valid, error_msg = validate_password_strength(data['password'], username=data['username'])
    if not is_valid:
        return error_response(error_msg, 400)

    # Check if user exists
    if User.query.filter_by(username=data['username']).first():
        return error_response('Username already exists', 409)

    # Email is unique only among local accounts (an SSO account may share it).
    if local_email_holder(data['email']) is not None:
        return error_response('Email already exists', 409)

    # Validate role — only admins can assign non-viewer roles
    valid_roles = list(BUILTIN_ROLES)
    role = data.get('role', 'viewer')
    if role not in valid_roles:
        return error_response(f'Invalid role. Must be one of: {", ".join(valid_roles)}', 400)
    if role not in ('viewer', 'none') and g.current_user.role != 'admin':
        return error_response('Only admins can assign elevated roles', 403)

    # Validate custom_role_id if provided — admin only
    custom_role_id = data.get('custom_role_id')
    if custom_role_id:
        if g.current_user.role != 'admin':
            return error_response('Only admins can assign custom roles', 403)
        try:
            from models.rbac import CustomRole
            if not db.session.get(CustomRole, int(custom_role_id)):
                return error_response('Custom role not found', 404)
            custom_role_id = int(custom_role_id)
        except (ValueError, ImportError):
            custom_role_id = None

    # Create user
    user = User(
        username=data['username'],
        email=data['email'],
        full_name=data.get('full_name', ''),
        role=role,
        custom_role_id=custom_role_id,
        active=data.get('active', True)
    )
    user.set_password(data['password'])

    db.session.add(user)
    email = data['email']
    ok, err = safe_commit(logger, "Failed to create user", on_conflict=lambda: local_email_taken(
        email, message='Email already exists'))
    if not ok:
        return err

    AuditService.log_action(
        action='user_create',
        resource_type='user',
        resource_id=str(user.id),
        resource_name=user.username,
        details=f'Created user: {user.username} (role: {role})',
        success=True
    )

    try:
        from websocket.emitters import on_user_created
        on_user_created(user.id, user.username, g.current_user.username)
    except Exception:
        pass

    return created_response(
        data=user.to_dict(),
        message=f'User {user.username} created successfully'
    )


@bp.route('/api/v2/users/<int:user_id>', methods=['GET'])
@require_auth(['read:users'])
def get_user(user_id):
    """Get user by ID"""
    # SECURITY: Non-admins can only view themselves
    if g.current_user.role != 'admin' and g.current_user.id != user_id:
        return error_response('Access denied', 403)

    user = db.session.get(User, user_id)
    if not user:
        return error_response('User not found', 404)
    return success_response(data=user.to_dict())


def _audit_update(user, before, password_changed):
    """A role and a state have the entry of their own route; the other fields, one of theirs."""
    after = user_state(user)

    def part(*fields):
        kept = [{f: state[f] for f in fields} for state in (before, after)]
        return changes(*kept) if kept[0] != kept[1] else None
    others = part('email', 'full name', '2FA exemption')
    told = [('role_change', part('role', 'custom role')),
            ('user_activate' if after['active'] else 'user_deactivate', part('active'))]
    if others or password_changed or not any(text for _action, text in told):
        told.append(('user_update', '; '.join(filter(None, (others, password_changed and 'password changed')))
                     or 'no change'))
    for action, said in told:
        if said:
            AuditService.log_action(action=action, resource_type='user', resource_id=str(user.id),
                                    resource_name=user.username, details=f'Updated user: {user.username}; {said}')


@bp.route('/api/v2/users/<int:user_id>', methods=['PUT'])
@require_auth(['write:users'])
@accepts(Body({
    **{key: field for key, field in _ACCOUNT_FIELDS.items() if key != 'username'}, 'totp_exempt': BOOL,
    'current_password': CHECKED_SECRET, 'old_password': CHECKED_SECRET,
}, read_only=(*_ACCOUNT_READ_ONLY, 'username')))
def update_user(user_id):
    """
    Update existing user

    PUT /api/v2/users/{user_id}
    {
        "email": "newemail@example.com",
        "full_name": "John Doe Updated",
        "role": "admin",
        "active": true
    }
    """
    refused = refuse_api_key_on_own_account(user_id)
    if refused:
        return refused
    # SECURITY: Non-admins can only update themselves (limited fields)
    if g.current_user.role != 'admin' and g.current_user.id != user_id:
        return error_response('Access denied', 403)

    user = db.session.get(User, user_id)
    if not user:
        return error_response('User not found', 404)

    data = request.get_json()

    # SECURITY: Self-password change requires current-password proof (defends against
    # stolen-cookie / XSS account takeover); checked before any field changes, as its
    # attempt counter commits.
    if 'password' in data and data['password'] and g.current_user.id == user_id:
        is_valid, error_msg = validate_password_strength(data['password'])
        if not is_valid:
            return error_response(error_msg, 400)
        current = data.get('current_password') or data.get('old_password')
        if not current:
            return error_response('Current password is required', 400)
        refused = check_session_password(
            user, current, error_response('Current password is required', 400))
        if refused:
            return refused

    # Update fields
    before = user_state(user)
    old_email = user.email
    moved_own = (g.current_user.id == user_id and 'email' in data
                 and (data['email'] or None) != (old_email or None))
    if 'email' in data:
        # Email is unique only among local accounts. Only block when this change
        # would put two local accounts on the same email (an SSO account may
        # share an email with a local one).
        if user.is_local and local_email_holder(data['email'], other_than=user_id) is not None:
            return error_response('Email already in use', 409)
        # Your own address receives your reset link: the proof of the Account page
        # (`password` here is the new password, never the proof)
        if moved_own:
            from api.v2.account.profile import email_move_refused
            refused = email_move_refused(user, data.get('current_password'))
            if refused:
                return refused
        user.email = data['email']

    if 'full_name' in data:
        user.full_name = data['full_name']

    # Read again under the administrators' lock, after the proofs above (they commit)
    if (('role' in data and data['role'] != 'admin')
            or ('active' in data and not bool(data['active']))):
        reread_under_lock(user)

    # SECURITY: Only admins can change roles
    if 'role' in data:
        if g.current_user.role != 'admin':
            return error_response('Only admins can change roles', 403)
        valid_roles = list(BUILTIN_ROLES)
        if data['role'] not in valid_roles:
            return error_response(f'Invalid role. Must be one of: {", ".join(valid_roles)}', 400)
        # Block self-demotion away from admin (operator-level lockout risk)
        if g.current_user.id == user_id and user.role == 'admin' and data['role'] != 'admin':
            return error_response('Cannot demote your own admin account', 403)
        # Preserve at least one active admin
        if user.role == 'admin' and data['role'] != 'admin' and is_last_active_admin(user):
            return error_response('Cannot demote the last active admin', 409)
        user.role = data['role']

    # SECURITY: Only admins can assign custom roles
    if 'custom_role_id' in data:
        if g.current_user.role != 'admin':
            return error_response('Only admins can assign custom roles', 403)
        if data['custom_role_id']:
            try:
                from models.rbac import CustomRole
                if not db.session.get(CustomRole, int(data['custom_role_id'])):
                    return error_response('Custom role not found', 404)
                user.custom_role_id = int(data['custom_role_id'])
                user.custom_role_source = None
            except (ValueError, ImportError):
                return error_response('Invalid custom role ID', 400)
        else:
            user.custom_role_id = None
            user.custom_role_source = None

    # SECURITY: Only admins can change active status
    if 'active' in data:
        if g.current_user.role != 'admin':
            return error_response('Only admins can change active status', 403)
        new_active = bool(data['active'])
        # Block self-disable (lockout risk)
        if g.current_user.id == user_id and not new_active:
            return error_response('Cannot disable your own account', 403)
        # Preserve at least one active admin
        if not new_active and is_last_active_admin(user):
            return error_response('Cannot disable the last active admin', 409)
        user.active = new_active

    # SECURITY: Only admins can change 2FA exemption (#141)
    if 'totp_exempt' in data:
        if g.current_user.role != 'admin':
            return error_response('Only admins can change 2FA exemption', 403)
        user.totp_exempt = bool(data['totp_exempt'])

    # Update password if provided
    password_changed = False
    if 'password' in data and data['password']:
        # SECURITY: Validate password strength
        is_valid, error_msg = validate_password_strength(data['password'])
        if not is_valid:
            return error_response(error_msg, 400)
        user.set_password(data['password'])
        password_changed = True

    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        # The local e-mail index refused a change a concurrent request beat this one to
        if isinstance(e, IntegrityError) and 'email' in data:
            taken = local_email_taken(data['email'], other_than=user_id)
            if taken is not None:
                return taken
        logger.error(f"Failed to update user: {e}", exc_info=True)
        return error_response('Failed to update user', 500)

    if moved_own:
        from api.v2.account.profile import record_email_change
        record_email_change(user, old_email, user.email)

    _audit_update(user, before, password_changed)
    # Committed and audited: a renewal that fails answers that (SessionNotKept)
    if password_changed:
        keep_own_session(user)
    return success_response(
        data=user.to_dict(),
        message=f'User {user.username} updated successfully'
    )


@bp.route('/api/v2/users/<int:user_id>', methods=['DELETE'])
@require_auth(['delete:users'])
def delete_user(user_id):
    """
    Permanently delete a user and clean up FK dependencies.
    Admin only. Use the activate/deactivate toggle for soft state.

    DELETE /api/v2/users/{user_id}
    """
    # SECURITY: Only admins can delete users
    if g.current_user.role != 'admin':
        return error_response('Insufficient permissions', 403)

    # Prevent deleting yourself
    if g.current_user.id == user_id:
        return error_response('Cannot delete your own account', 403)

    user = db.session.get(User, user_id)
    if not user:
        return error_response('User not found', 404)

    # Preserve at least one active admin (deleting last admin = lockout); read again under
    # the lock before the deletion, as the withdrawal below commits
    if is_last_active_admin(user):
        return error_response('Cannot delete the last active admin', 409)

    username = user.username
    upstream = []
    revoked, unrevoked, kept, refusal = _withdraw_enrolled_certificates(
        user_id, g.current_user, upstream)
    if refusal is not None:
        # Found before any revocation: nothing was withdrawn
        message, status = refusal
        return error_response(f'User not deleted: {message}', status)
    # Revocations already made stand: a failure past them still says what the CA was not told
    acme_meta, acme_note = _acme_untold(upstream)
    try:
        # The administrators' lock, then the account row, as a factor change takes it: never in reverse
        if is_last_active_admin(locked_user(user_id)):
            db.session.rollback()
            return error_response('Cannot delete the last active admin' + _revoked_note(revoked, kept),
                                  409, meta=acme_meta)
        user = lock_user(user_id)
        if user is None:
            db.session.rollback()
            return error_response('User not found', 404)
        sessions_deleted, cancelled = _purge_user_dependencies(user_id)
        db.session.delete(user)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to delete user {user_id}: {e}", exc_info=True)
        return error_response(f'Failed to delete user{_revoked_note(revoked, kept)}.{acme_note}'
                              if acme_note else 'Failed to delete user' + _revoked_note(revoked, kept),
                              500, meta=acme_meta)

    if sessions_deleted > 0:
        logger.info(f"Invalidated {sessions_deleted} sessions for deleted user {username}")

    details = f'Deleted user: {username} ({sessions_deleted} sessions invalidated{_cancelled_text(cancelled)})'
    if unrevoked:
        details += f'; mTLS certificates not revoked: {_unrevoked_text(unrevoked)}'
    AuditService.log_action(
        action='user_delete',
        resource_type='user',
        resource_id=str(user_id),
        resource_name=username,
        details=details,
        success=True
    )

    try:
        from websocket.emitters import on_user_deleted
        on_user_deleted(user_id, username, g.current_user.username)
    except Exception:
        pass

    extra = {'meta': acme_meta} if acme_meta else {}
    if unrevoked:
        extra['data'] = {'unrevoked_certificates': unrevoked}
    if not (kept or unrevoked):
        return success_response(
            message=f'User {username} deleted successfully.{acme_note}' if acme_note
            else f'User {username} deleted successfully', **extra)
    message = f'User {username} deleted'
    if unrevoked:
        message += (f'; its mTLS certificate(s) {_unrevoked_text(unrevoked)} could not be revoked '
                    'and remain valid: revoke them under Certificates')
    if kept:
        message += (f'; its revoked mTLS certificate(s) {_numbers(kept)} '
                    'could not be deleted and are still listed under Certificates')
    return success_response(message=f'{message}.{acme_note}', **extra)


# ============================================================
# Bulk Operations
# ============================================================

@bp.route('/api/v2/users/bulk/delete', methods=['POST'])
@require_auth(['delete:users'])
def bulk_delete_users():
    """Delete users, each with the mTLS certificates it enrolled (a real deletion, not a deactivation)."""
    if g.current_user.role != 'admin':
        return error_response('Insufficient permissions', 403)

    ids, ids_error = parse_bulk_ids(request.get_json())
    if ids_error:
        return ids_error

    results = {'success': [], 'failed': [], 'unrevoked': []}
    total_sessions_invalidated = total_cancelled = 0

    for user_id in ids:
        if g.current_user.id == user_id:
            results['failed'].append({'id': user_id, 'error': 'Cannot delete your own account'})
            continue
        user = db.session.get(User, user_id)
        if not user:
            results['failed'].append({'id': user_id, 'error': 'Not found'})
            continue
        if is_last_active_admin(user):
            results['failed'].append({'id': user_id, 'error': 'Cannot delete the last active admin'})
            continue

        upstream = []
        revoked, unrevoked, kept, refusal = _withdraw_enrolled_certificates(
            user_id, g.current_user, upstream)
        acme_meta, _note = _acme_untold(upstream)
        for key, certificate_ids_of_key in (acme_meta or {}).items():
            results.setdefault(key, []).extend(certificate_ids_of_key)
        if refusal is not None:
            results['failed'].append({'id': user_id, 'error': refusal[0]})
            continue
        try:
            # Each deletion commits: the lock is taken again for each, in its own transaction
            user = locked_user(user_id)
            if is_last_active_admin(user):
                db.session.rollback()
                results['failed'].append({'id': user_id, 'error': 'Cannot delete the last active admin'
                                          + _revoked_note(revoked, kept)})
                continue
            sessions_deleted, cancelled = _purge_user_dependencies(user_id)
            db.session.delete(user)
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to delete user {user_id}: {e}", exc_info=True)
            results['failed'].append({'id': user_id, 'error': 'Deletion failed' + _revoked_note(revoked, kept)})
            continue
        ok, _err = safe_commit(logger, f"Delete user {user_id}")
        if not ok:
            results['failed'].append({'id': user_id, 'error': 'Deletion failed' + _revoked_note(revoked, kept)})
            continue
        total_sessions_invalidated += sessions_deleted
        total_cancelled += cancelled
        if kept:
            logger.warning(f"User {user_id} deleted, revoked certificate(s) {_numbers(kept)} not deleted")
        results['success'].append(user_id)
        # Named only once the user is gone: a failed deletion reports nothing as deleted
        if unrevoked:
            results['unrevoked'].append({'user_id': user_id, 'certificates': unrevoked})

    details = f'Bulk deleted {len(results["success"])} users ({total_sessions_invalidated} sessions invalidated{_cancelled_text(total_cancelled)})'
    left_valid = [c for entry in results['unrevoked'] for c in entry['certificates']]
    if left_valid:
        details += f'; mTLS certificates not revoked: {_unrevoked_text(left_valid)}'
    AuditService.log_action(
        action='users_bulk_deleted',
        resource_type='user',
        resource_id=','.join(str(i) for i in results['success']),
        resource_name=f'{len(results["success"])} users',
        details=details,
        success=True
    )

    message = f'{len(results["success"])} users deleted'
    if left_valid:
        message += (f'; mTLS certificate(s) {_unrevoked_text(left_valid)} could not be revoked '
                    'and remain valid: revoke them under Certificates')
    return success_response(data=results, message=message)
