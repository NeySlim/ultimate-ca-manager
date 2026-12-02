"""
WebSocket event integration helpers.
Use these functions in services to emit events after actions.
"""

from typing import Dict, Any, Optional
import logging

logger = logging.getLogger(__name__)


def _extract_cn(subject: str) -> str:
    """Extract clean CN from a full subject string like 'CN=host.example.com,O=Org,...'."""
    if not subject:
        return 'Unknown'
    from utils.dn_parse import stored_dn_common_name
    cn = stored_dn_common_name(subject)  # escapes honoured, as the models read it
    return cn.strip() if cn else subject.split(',')[0].strip()


# Server-managed scope rooms; each socket joins those its permissions allow.
ROOM_CERTIFICATES = 'scope:certificates'
ROOM_CAS = 'scope:cas'
ROOM_SSH_CAS = 'scope:ssh-cas'
ROOM_SSH = 'scope:ssh'
ROOM_SYSTEM_ALERTS = 'scope:system-alerts'
ROOM_AUDIT = 'scope:audit'


def emit_ws_event(event_type, data: Dict[str, Any], room: Optional[str] = None):
    """Emit to one room; business callers never see an error from here."""
    if not room:
        logger.warning("WebSocket event %s dropped: no room given",
                       getattr(event_type, 'value', event_type))
        return
    try:
        from .events import emit_event  # circular: events imports the room names above
        emit_event(event_type, data, room=room)
    except Exception as e:  # noqa: BLE001  # emission is best effort for business code
        logger.warning("Failed to emit WebSocket event %s: %s",
                       getattr(event_type, 'value', event_type), e)


def _ca_number(value):
    """The id of the CA ``value`` names: an id, or a refid (the event bus passes the caref)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value:
        # Read once per application context: a bulk operation emits one event per certificate
        from flask import g, has_app_context
        known = g.setdefault('_ws_ca_numbers', {}) if has_app_context() else {}
        if value in known:
            return known[value]
        try:
            from models import CA, db
            # A savepoint: a failed lookup must not abort the session's transaction on PostgreSQL
            with db.session.begin_nested():
                row = CA.query.filter_by(refid=value).first()
        except Exception:  # noqa: BLE001  # the scope room still gets it
            return None
        if row is None:
            return None
        known[value] = row.id   # a refid never names another CA
        return row.id
    return None


# Keys of a certificate event that name another certificate, possibly on another CA
_PARTNER_KEYS = ('related_certificate_id', 'previous_id', 'old_id')


def _for_ca_room(data: Dict[str, Any], ca_id: int) -> Dict[str, Any]:
    """``data`` as the room of CA ``ca_id`` hears it: a partner certificate not on that CA is
    None, since a socket limited to that CA may not read it (one query)."""
    named = {data[k] for k in _PARTNER_KEYS
             if isinstance(data.get(k), int) and not isinstance(data.get(k), bool)}
    if not named:
        return data
    from models import CA, Certificate, db
    try:
        # A savepoint: a failed lookup must not leave the caller's transaction aborted (PostgreSQL)
        with db.session.begin_nested():
            same_ca = set(db.session.execute(
                db.select(Certificate.id).join(CA, CA.refid == Certificate.caref)
                .where(Certificate.id.in_(sorted(named)), CA.id == ca_id)).scalars())
    except Exception:  # noqa: BLE001  # unreadable: name none of them
        same_ca = set()
    return {k: (None if k in _PARTNER_KEYS and v in named and v not in same_ca else v)
            for k, v in data.items()}


def emit_ws_ca_event(event_type, data: Dict[str, Any], room: str, ca) -> None:
    """emit_ws_event to the scope room, and to its room for the CA ``ca`` names (#464): the
    sockets limited to that CA. An event without a CA reaches the global holders only."""
    emit_ws_event(event_type, data, room)
    ca_id = _ca_number(ca)
    if ca_id is not None:
        from .events import ca_room
        emit_ws_event(event_type, _for_ca_room(data, ca_id), ca_room(room, ca_id))


# ==================== Certificate Events ====================

def on_certificate_issued(cert_id: int, cn: str, ca_id: int, issuer: str, valid_to: str):
    """Emit event when a certificate is issued."""
    from websocket.event_types import EventType
    emit_ws_ca_event(EventType.CERTIFICATE_ISSUED, {
        'id': cert_id,
        'cn': cn,
        'ca_id': ca_id,
        'issuer': issuer,
        'valid_to': valid_to
    }, ROOM_CERTIFICATES, ca_id)


def on_certificate_revoked(cert_id: int, cn: str, reason: str, revoked_by: str, ca=None):
    """Emit event when a certificate is revoked; *ca* (id or refid) adds the room of its CA."""
    from websocket.event_types import EventType
    emit_ws_ca_event(EventType.CERTIFICATE_REVOKED, {
        'id': cert_id,
        'cn': cn,
        'reason': reason,
        'revoked_by': revoked_by
    }, ROOM_CERTIFICATES, ca)


def on_certificate_unheld(cert_id: int, cn: str, unheld_by: str, ca=None):
    """Emit event when a certificate hold is lifted."""
    from websocket.event_types import EventType
    emit_ws_ca_event(EventType.CERTIFICATE_UNHELD, {
        'id': cert_id,
        'cn': cn,
        'unheld_by': unheld_by
    }, ROOM_CERTIFICATES, ca)


def on_certificate_renewed(cert_id: int, old_cert_id: int, cn: str, ca=None):
    """Emit event when a certificate is renewed."""
    from websocket.event_types import EventType
    emit_ws_ca_event(EventType.CERTIFICATE_RENEWED, {
        'id': cert_id,
        'old_id': old_cert_id,
        'cn': cn
    }, ROOM_CERTIFICATES, ca)


def on_certificate_binding_left_behind(cert_id: int, previous_id, binding: dict, ca=None):
    """Emit event when a renewal leaves a binding on the previous certificate."""
    from websocket.event_types import EventType
    emit_ws_ca_event(EventType.CERTIFICATE_BINDING_LEFT_BEHIND, {
        'id': cert_id,
        'previous_id': previous_id,
        'binding': binding,
    }, ROOM_CERTIFICATES, ca)


def on_certificate_deleted(cert_id: int, cn: str, deleted_by: str, ca=None):
    """Emit event when a certificate is deleted."""
    from websocket.event_types import EventType
    emit_ws_ca_event(EventType.CERTIFICATE_DELETED, {
        'id': cert_id,
        'cn': cn,
        'deleted_by': deleted_by
    }, ROOM_CERTIFICATES, ca)


# ==================== CA Events ====================

def on_ca_created(ca_id: int, name: str, common_name: str, created_by: str):
    """Emit event when a CA is created."""
    from websocket.event_types import EventType
    # A CA just created is in no scope yet: its room has nobody to hear it
    emit_ws_event(EventType.CA_CREATED, {
        'id': ca_id,
        'name': name,
        'common_name': common_name,
        'created_by': created_by
    }, ROOM_CAS)


def on_ca_updated(ca_id: int, name: str, changes: Dict[str, Any]):
    """Emit event when a CA is updated."""
    from websocket.event_types import EventType
    emit_ws_ca_event(EventType.CA_UPDATED, {
        'id': ca_id,
        'name': name,
        'changes': changes
    }, ROOM_CAS, ca_id)


def on_ca_deleted(ca_id: int, name: str, deleted_by: str):
    """Emit event when a CA is deleted."""
    from websocket.event_types import EventType
    emit_ws_ca_event(EventType.CA_DELETED, {
        'id': ca_id,
        'name': name,
        'deleted_by': deleted_by
    }, ROOM_CAS, ca_id)


def on_ca_revoked(ca_id: int, name: str, reason: str, revoked_by: str):
    """Emit event when a CA is revoked."""
    from websocket.event_types import EventType
    emit_ws_ca_event(EventType.CA_REVOKED, {
        'id': ca_id,
        'name': name,
        'reason': reason,
        'revoked_by': revoked_by
    }, ROOM_CAS, ca_id)


# ==================== CRL Events ====================

def on_crl_regenerated(ca_id: int, ca_name: str, next_update: str, entries_count: int):
    """Emit event when a CRL is regenerated."""
    from websocket.event_types import EventType
    emit_ws_ca_event(EventType.CRL_REGENERATED, {
        'ca_id': ca_id,
        'ca_name': ca_name,
        'next_update': next_update,
        'entries_count': entries_count
    }, ROOM_CAS, ca_id)


# ==================== User Events ====================

def on_user_login(username: str, ip_address: str, method: str = 'password'):
    """Emit event when a user logs in."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.USER_LOGIN, {
        'username': username,
        'ip': ip_address,
        'method': method
    }, ROOM_AUDIT)


def on_user_logout(username: str):
    """Emit event when a user logs out."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.USER_LOGOUT, {
        'username': username
    }, ROOM_AUDIT)


def on_user_created(user_id: int, username: str, created_by: str):
    """Emit event when a user is created."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.USER_CREATED, {
        'id': user_id,
        'username': username,
        'created_by': created_by
    }, ROOM_AUDIT)


def on_user_deleted(user_id: int, username: str, deleted_by: str):
    """Emit event when a user is deleted."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.USER_DELETED, {
        'id': user_id,
        'username': username,
        'deleted_by': deleted_by
    }, ROOM_AUDIT)


# ==================== Group Events ====================

def on_group_created(group_id: int, name: str, created_by: str):
    """Emit event when a group is created."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.GROUP_CREATED, {
        'id': group_id,
        'name': name,
        'created_by': created_by
    }, ROOM_AUDIT)


def on_group_deleted(group_id: int, name: str, deleted_by: str):
    """Emit event when a group is deleted."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.GROUP_DELETED, {
        'id': group_id,
        'name': name,
        'deleted_by': deleted_by
    }, ROOM_AUDIT)


# ==================== System Events ====================

def on_system_alert(alert_type: str, message: str, severity: str = 'info', details: Optional[Dict] = None):
    """Emit a system alert."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.SYSTEM_ALERT, {
        'alert_type': alert_type,
        'message': message,
        'severity': severity,
        'details': details or {}
    }, ROOM_SYSTEM_ALERTS)


def on_audit_critical(action: str, user: str, resource: str, details: Optional[Dict] = None):
    """Emit critical audit event."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.AUDIT_CRITICAL, {
        'action': action,
        'user': user,
        'resource': resource,
        'details': details or {}
    }, ROOM_AUDIT)


# ==================== Discovery Events ====================

def on_discovery_scan_started(scan_run_id: int, profile_name: str, total_targets: int):
    """Emit event when a discovery scan starts."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.DISCOVERY_SCAN_STARTED, {
        'scan_run_id': scan_run_id,
        'profile_name': profile_name,
        'total_targets': total_targets,
    }, ROOM_SYSTEM_ALERTS)


def on_discovery_scan_progress(scan_run_id: int, scanned: int, total: int, found: int):
    """Emit scan progress update."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.DISCOVERY_SCAN_PROGRESS, {
        'scan_run_id': scan_run_id,
        'scanned': scanned,
        'total': total,
        'found': found,
    }, ROOM_SYSTEM_ALERTS)


def on_discovery_scan_complete(scan_run_id: int, summary: Dict):
    """Emit event when a discovery scan completes."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.DISCOVERY_SCAN_COMPLETE, {
        'scan_run_id': scan_run_id,
        'summary': summary,
    }, ROOM_SYSTEM_ALERTS)


def on_discovery_new_cert(target: str, port: int, subject: str):
    """Emit event when a new unmanaged certificate is found."""
    from websocket.event_types import EventType
    cn = _extract_cn(subject)
    emit_ws_event(EventType.DISCOVERY_NEW_CERT, {
        'target': target,
        'port': port,
        'cn': cn,
        'subject': subject,
    }, ROOM_CERTIFICATES)


def on_discovery_cert_changed(target: str, port: int, old_subject: str, new_subject: str):
    """Emit event when a certificate on a monitored endpoint has changed."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.DISCOVERY_CERT_CHANGED, {
        'target': target,
        'port': port,
        'old_cn': _extract_cn(old_subject),
        'new_cn': _extract_cn(new_subject),
    }, ROOM_CERTIFICATES)


# ==================== SSH Certificate Events ====================

def on_ssh_ca_created(ca_id: int, name: str, ca_type: str, created_by: str):
    """Emit event when an SSH CA is created."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.SSH_CA_CREATED, {
        'id': ca_id, 'name': name, 'ca_type': ca_type, 'created_by': created_by,
    }, ROOM_SSH_CAS)


def on_ssh_ca_updated(ca_id: int, name: str, updated_by: str):
    """Emit event when an SSH CA is updated."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.SSH_CA_UPDATED, {
        'id': ca_id, 'name': name, 'updated_by': updated_by,
    }, ROOM_SSH_CAS)


def on_ssh_ca_deleted(ca_id: int, name: str, deleted_by: str):
    """Emit event when an SSH CA is deleted."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.SSH_CA_DELETED, {
        'id': ca_id, 'name': name, 'deleted_by': deleted_by,
    }, ROOM_SSH_CAS)


def on_ssh_certificate_issued(cert_id: int, key_id: str, ca_id: int, cert_type: str):
    """Emit event when an SSH certificate is issued."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.SSH_CERTIFICATE_ISSUED, {
        'id': cert_id, 'key_id': key_id, 'ca_id': ca_id, 'cert_type': cert_type,
    }, ROOM_SSH)


def on_ssh_certificate_revoked(cert_id: int, key_id: str, reason: str, revoked_by: str):
    """Emit event when an SSH certificate is revoked."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.SSH_CERTIFICATE_REVOKED, {
        'id': cert_id, 'key_id': key_id, 'reason': reason, 'revoked_by': revoked_by,
    }, ROOM_SSH)


def on_ssh_certificate_deleted(cert_id: int, key_id: str, deleted_by: str):
    """Emit event when an SSH certificate is deleted."""
    from websocket.event_types import EventType
    emit_ws_event(EventType.SSH_CERTIFICATE_DELETED, {
        'id': cert_id, 'key_id': key_id, 'deleted_by': deleted_by,
    }, ROOM_SSH)
