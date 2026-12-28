"""
EST Management Routes v2.0
/api/v2/est/* - EST configuration and statistics
"""

from utils.signing_ca import signing_ca_problem
from api.est_protocol import EST_OPERATIONS, _est_label_map, est_validity
from flask import Blueprint, request, g
from auth.unified import require_auth
from utils.response import success_response, error_response
from utils.cert_status import current_condition, holds_certificate
from utils.db_transaction import safe_commit
from utils.request_fields import BOOL, CHECKED, OPTIONAL_ID, Body, accepts, choice, nullable, text
from models import db, SystemConfig, CA, AuditLog, Certificate
from services.audit_service import AuditService
from services.est_presented import ANY, CERTIFICATE_NAMES_KEY, OWN, certificate_names_policy
from services.protocol_activity import EST_REFUSALS, protocol_activity
import json
import logging
import re

logger = logging.getLogger(__name__)

# Same safe charset the EST protocol layer accepts for a path label.
_EST_LABEL_RE = re.compile(r'^[A-Za-z0-9._-]{1,64}$')

bp = Blueprint('est_v2', __name__)


def get_config(key, default=None):
    """Get config value from database"""
    config = SystemConfig.query.filter_by(key=key).first()
    return config.value if config else default


def set_config(key, value):
    """Set config value in database"""
    config = SystemConfig.query.filter_by(key=key).first()
    if config:
        config.value = str(value) if value is not None else None
    else:
        config = SystemConfig(key=key, value=str(value) if value is not None else None)
        db.session.add(config)


@bp.route('/api/v2/est/config', methods=['GET'])
@require_auth(['read:est'])
def get_est_config():
    """Get EST configuration from database"""
    ca_refid = get_config('est_ca_refid', '')
    ca_id = None
    ca_name = None
    if ca_refid:
        ca = CA.query.filter_by(refid=ca_refid).first()
        if ca:
            ca_id = ca.id
            ca_name = ca.descr

    # RFC 7030 §3.2.2 CA labels, with each CA's name; only those enrolment serves,
    # since one it ignores would be listed here and then refused on save.
    labels = {}
    for label, refid in _est_label_map().items():
        ca_row = CA.query.filter_by(refid=refid).first()
        labels[label] = {
            'ca_refid': refid,
            'ca_name': ca_row.descr if ca_row else None,
        }

    return success_response(data={
        'enabled': get_config('est_enabled', 'false') == 'true',
        'ca_refid': ca_refid,
        'ca_id': ca_id,
        'ca_name': ca_name,
        'username': get_config('est_username', ''),
        'password_set': bool(get_config('est_password', '')),
        # The duration in seconds (#477) and its ceiling in days
        **dict(zip(('validity_days', 'validity_seconds'), est_validity())),
        'response_include_chain': get_config('est_response_include_chain', 'false') == 'true',
        'csrattrs_legacy_encoding': get_config('est_csrattrs_legacy_encoding', 'false') == 'true',
        'allow_empty_username': get_config('est_allow_empty_username', 'false') == 'true',
        'ignore_challenge_password': get_config('est_ignore_challenge_password', 'false') == 'true',
        'certificate_names': certificate_names_policy(),
        'labels': labels,
    })


def _basic_auth_refusal(data):
    """400 when the request changes the Basic credentials into a username (or the empty one
    allowed) with no password, which leaves Basic off; a state already saved so stays saveable."""
    if 'username' in data:
        username = data['username']
        if username is not None and not isinstance(username, str):
            return error_response('username must be a string', 400, details={'field': 'username'})
        data['username'] = (username or '').strip()
    stored_username = (get_config('est_username', '') or '').strip()
    stored_allow = get_config('est_allow_empty_username', 'false') == 'true'
    username = data.get('username', stored_username)
    allow_empty = data.get('allow_empty_username', stored_allow)
    new_password = bool('password' in data and data['password'])
    if username != stored_username and ':' in username:
        # RFC 7617 §2: a user-id containing a colon is invalid
        return error_response('The username cannot contain a colon (:).', 400,
                              details={'reason': 'est_username_invalid', 'field': 'username'})
    changed = username != stored_username or allow_empty != stored_allow or new_password
    has_password = new_password or bool(get_config('est_password', ''))
    if changed and (username or allow_empty) and not has_password:
        return error_response(
            'HTTP Basic authentication needs a password: enter one, or clear the username to keep '
            'certificate authentication only.', 400,
            details={'reason': 'est_password_required', 'field': 'password'})
    return None


@bp.route('/api/v2/est/config', methods=['PATCH'])
@require_auth(['write:est'])
@accepts(Body({
    **{key: BOOL for key in ('enabled', 'response_include_chain', 'csrattrs_legacy_encoding',
                             'allow_empty_username', 'ignore_challenge_password')},
    'ca_id': OPTIONAL_ID, 'ca_refid': nullable(text()), 'username': CHECKED,
    'password': nullable(text(secret=True)), 'validity_days': CHECKED, 'validity_seconds': CHECKED,
    'labels': CHECKED, 'certificate_names': choice(OWN, ANY),
}, read_only=('ca_name', 'password_set')))
def update_est_config():
    """Update EST configuration in database"""
    data = request.json or {}
    refused = _basic_auth_refusal(data)
    if refused:
        return refused
    names_before = certificate_names_policy()

    if 'enabled' in data:
        set_config('est_enabled', 'true' if data['enabled'] else 'false')
    # ca_id and ca_refid are two names for the same setting. When both are
    # sent, ca_id wins: the UI round-trips the GET response, so ca_refid may
    # hold a stale value (e.g. pointing at a since-deleted CA) while ca_id
    # carries the user's fresh selection. Validating the stale refid first
    # would reject a perfectly valid update with "CA not found".
    if 'ca_id' in data:
        # Look up refid from CA id
        if data['ca_id']:
            ca = db.session.get(CA, data['ca_id'])
            if not ca:
                return error_response('CA not found', 404)
            if ca.refid != get_config('est_ca_refid', '') and signing_ca_problem(ca):
                return error_response(signing_ca_problem(ca), 400)
            set_config('est_ca_refid', ca.refid)
        else:
            set_config('est_ca_refid', '')
    elif 'ca_refid' in data:
        # Validate CA exists if a non-empty refid was provided
        if data['ca_refid']:
            ca = CA.query.filter_by(refid=str(data['ca_refid'])).first()
            if not ca:
                return error_response('CA not found', 404)
            if ca.refid != get_config('est_ca_refid', '') and signing_ca_problem(ca):
                return error_response(signing_ca_problem(ca), 400)
        set_config('est_ca_refid', data['ca_refid'] or '')
    if 'username' in data:
        set_config('est_username', data['username'])  # stripped by _basic_auth_refusal
    if 'password' in data and data['password']:
        from utils.password_hash import hash_password
        set_config('est_password', hash_password(data['password']))
    if 'validity_days' in data or 'validity_seconds' in data:
        from utils.validity import (coerce_validity_days, days_rule, requested_seconds, stored_pair,
                                    validity_days_in_range)
        vd = None
        if 'validity_days' in data:
            vd = coerce_validity_days(data['validity_days'])
            if vd is None:
                return error_response('validity_days must be an integer', 400)
            if not validity_days_in_range(vd):
                return error_response(f'validity_days must be {days_rule()}', 400)
        if data.get('validity_seconds') not in (None, ''):
            seconds, err = requested_seconds(data, vd)
            if err:
                return error_response(err, 400)
            vd, seconds = stored_pair(seconds)
            set_config('est_validity_seconds', '' if seconds is None else str(seconds))
        elif 'validity_seconds' in data or vd != est_validity()[0]:
            # null: the days alone; days alone equal to the stored ones keep the seconds a
            # days-only client sent back
            set_config('est_validity_seconds', '')
        if vd is not None:
            set_config('est_validity_days', str(vd))
    for field in ('response_include_chain', 'csrattrs_legacy_encoding', 'allow_empty_username',
                  'ignore_challenge_password'):
        if field in data:
            set_config(f'est_{field}', 'true' if data[field] else 'false')

    if 'certificate_names' in data:
        set_config(CERTIFICATE_NAMES_KEY, data['certificate_names'])

    if 'labels' in data:
        # RFC 7030 §3.2.2 CA labels. Accepts {label: ca_refid} or the enriched
        # {label: {ca_refid: ...}} shape the GET returns, so a client can round
        # -trip what it read. Every CA must exist: a label pointing at nothing
        # would 404 at enrollment time with no hint of the misconfiguration.
        labels_in = data['labels'] or {}
        if not isinstance(labels_in, dict):
            return error_response('labels must be an object', 400)
        if len(labels_in) > 50:
            return error_response('too many EST labels (max 50)', 400)

        saved_refids = set(_est_label_map().values())
        cleaned = {}
        for label, value in labels_in.items():
            if not isinstance(label, str) or not _EST_LABEL_RE.match(label):
                return error_response(
                    f"Invalid EST label '{str(label)[:20]}': use letters, digits, "
                    "dot, dash or underscore (max 64 characters)", 400)
            if label.lower() in EST_OPERATIONS:
                return error_response(
                    f"Invalid EST label '{label}': an operation name cannot be a label "
                    "(RFC 7030 §3.2.2)", 400)
            refid = value.get('ca_refid') if isinstance(value, dict) else value
            if not isinstance(refid, str) or not refid:
                return error_response(f"Label '{label}' has no CA", 400)
            ca = CA.query.filter_by(refid=refid).first()
            if not ca:
                return error_response(f"Label '{label}': CA not found", 404)
            # A CA a label already points to stays saveable, as for the default CA (#426)
            if refid not in saved_refids and signing_ca_problem(ca):
                return error_response(f"Label '{label}': {signing_ca_problem(ca)}", 400)
            cleaned[label] = refid
        set_config('est_labels', json.dumps(cleaned))

    # BR 6.3.2: under a CA in CA/Browser Forum mode, the default's or a label's duration beyond
    # the maximum is not saved
    from services.cabf.profile import configured_validity_refusal
    est_cas = [CA.query.filter_by(refid=refid).first()
               for refid in {get_config('est_ca_refid', ''), *_est_label_map().values()} if refid]
    refusal = configured_validity_refusal(est_cas, est_validity()[1], 'the EST validity')
    if refusal:
        db.session.rollback()
        return error_response(refusal, 400)

    ok, _err = safe_commit(logger, "Failed to update EST configuration")
    if not ok:
        return _err

    names_after = certificate_names_policy()
    AuditService.log_action(
        action='est_config_update',
        resource_type='est',
        resource_name='EST Configuration',
        details='Updated EST configuration' + (
            f": names a certificate may request, '{names_before}' to '{names_after}'"
            if names_after != names_before else ''),
        success=True
    )

    return success_response(message='EST configuration saved')


@bp.route('/api/v2/est/stats', methods=['GET'])
@require_auth(['read:est'])
def get_est_stats():
    """Certificates issued over EST, refusals recorded, and the last of each"""
    issued = Certificate.query.filter(Certificate.source == 'est', holds_certificate(), current_condition()).count()
    refused = AuditLog.query.filter(AuditLog.action.in_(EST_REFUSALS), AuditLog.success.is_(False)).count()
    return success_response(data={
        'total': issued + refused,
        'successful': issued,
        'failed': refused,
        **protocol_activity('est'),
    })
