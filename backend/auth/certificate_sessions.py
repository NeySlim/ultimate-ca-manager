"""Sessions a client certificate opened end when that certificate is withdrawn: revoked in UCM, its CA
or a CA above it revoked, or its enrolment disabled or removed. The store is the one every node shares in HA."""
import logging
from types import SimpleNamespace

from auth.session_start import CERTIFICATE_METHOD, LEGACY_CERTIFICATE_METHOD

logger = logging.getLogger(__name__)


def is_certificate_session(data) -> bool:
    """Whether session ``data`` was opened, or unlocked, with a client certificate."""
    return data.get('auth_method') in (CERTIFICATE_METHOD, LEGACY_CERTIFICATE_METHOD)


def close_all_certificate_sessions(why, username=None):
    """Ends every session a client certificate opened or unlocked, on every node, audited when
    any ended: their count, or None when the store could not be read. Never raises."""
    try:
        from utils.session_census import remove_sessions
        closed = remove_sessions(lambda data: is_certificate_session(data))
    except Exception as exc:  # noqa: BLE001 - verify_session refuses them anyway while mTLS is off
        logger.error("mTLS: the client certificate sessions were not closed: %s", exc, exc_info=True)
        return None
    if closed is None:
        logger.warning("mTLS: the session store cannot be listed, client certificate sessions "
                       "are refused at their next request")
        return None
    if closed:
        logger.info("mTLS: %s client certificate session(s) closed: %s", closed, why)
        try:
            from services.audit_service import AuditService
            AuditService.log_action(
                action='session_revoke', resource_type='session', resource_name='mTLS',
                details=f"{closed} session{'' if closed == 1 else 's'} opened or unlocked with a "
                        f"client certificate closed: {why}",
                success=True, username=username)
        except Exception as exc:  # noqa: BLE001
            logger.warning("mTLS: closing the client certificate sessions not audited: %s", exc)
    return closed


def opened_with(data, enrolment) -> bool:
    """Whether session ``data`` was opened, or reopened by an unlock, with this enrolment's
    certificate; sessions without ``cert_id`` (sign-ins before 3.8) are known by the serial."""
    if not isinstance(data, dict) or data.get('user_id') != enrolment.user_id:
        return False
    if data.get('cert_id') is not None:
        return data.get('cert_id') == enrolment.id
    return (is_certificate_session(data)
            and bool(enrolment.cert_serial) and data.get('cert_serial') == enrolment.cert_serial)


def close_certificate_sessions(enrolments, why, username=None):
    """Ends the sessions opened with these enrolments' certificates, logged and audited when
    any ended: their count, or None when the store could not be read. Never raises."""
    # Plain values: a later commit may delete or expire the rows while the store is read
    marks = [SimpleNamespace(id=e.id, user_id=e.user_id, cert_serial=e.cert_serial,
                             name=e.name or e.cert_subject or f'#{e.id}')
             for e in enrolments if e is not None]
    if not marks:
        return 0
    hit = {}  # the enrolments one of whose sessions matched: only those are named

    def matches(data):
        mark = next((m for m in marks if opened_with(data, m)), None)
        if mark is not None:
            hit.setdefault(mark.id, mark)
        return mark is not None

    try:
        from utils.session_census import remove_sessions
        closed = remove_sessions(matches)
    except Exception as exc:  # noqa: BLE001 - the withdrawal stands; its sessions end at expiry
        logger.error("mTLS: the sessions of withdrawn certificate(s) %s were not closed: %s",
                     ', '.join(m.cert_serial or f'#{m.id}' for m in marks), exc, exc_info=True)
        return None
    if closed is None:
        logger.warning("mTLS: the session store cannot be listed, the sessions of withdrawn "
                       "certificate(s) %s end at their expiry",
                       ', '.join(m.cert_serial or f'#{m.id}' for m in marks))
        return None
    if closed:
        named = [m for m in marks if m.id in hit] or marks
        names = ', '.join(f'{m.name} (serial {m.cert_serial})' for m in named)
        logger.info("mTLS: %s session(s) opened with %s closed: %s", closed, names, why)
        try:
            from services.audit_service import AuditService
            AuditService.log_action(
                action='session_revoke', resource_type='session', resource_name=named[0].name,
                details=f"{closed} session{'' if closed == 1 else 's'} opened with client "
                        f"certificate {names} closed: {why}",
                success=True, username=username)
        except Exception as exc:  # noqa: BLE001
            logger.warning("mTLS: closing the sessions of %s not audited: %s", names, exc)
    return closed


def close_sessions_under_ca(ca, why, username=None):
    """Ends the sessions opened with a client certificate whose path climbs through ``ca``, now
    revoked or on hold; as close_certificate_sessions, never raises: the CA's state stands."""
    name = getattr(ca, 'descr', None) or f'#{getattr(ca, "id", "?")}'
    try:
        from services.mtls_enrollment import enrolments_under
        enrolments = enrolments_under(ca)
    except Exception as exc:  # noqa: BLE001 - a new sign-in is refused by the issuer check anyway
        from models import db
        db.session.rollback()
        logger.error("mTLS: the sessions of the certificates under CA %s were not looked up: %s",
                     name, exc, exc_info=True)
        return None
    return close_certificate_sessions(enrolments, why, username=username)


def signs_no_one_in(ca):
    """Whether ``ca`` refuses a new sign-in: revoked, or its chain revoked or on hold (#494)."""
    from models import db
    with db.session.no_autoflush:
        return bool(getattr(ca, 'revoked', False)) or ca.chain_block() is not None


def _read_in_savepoint(ca):
    """signs_no_one_in in a connection savepoint: a failed read rolls back to it without aborting the
    caller's transaction (PostgreSQL), and, unlike Session.begin_nested, flushes none of its changes."""
    from models import db
    with db.session.no_autoflush:
        savepoint = db.session.connection().begin_nested()
        try:
            blocked = signs_no_one_in(ca)
        except BaseException:
            savepoint.rollback()
            raise
        savepoint.commit()
        return blocked


def blocked_before(ca):
    """signs_no_one_in read before a change; an unreadable state counts as active, so a change
    that blocks the CA still closes its sessions. Never raises."""
    try:
        return _read_in_savepoint(ca)
    except Exception as exc:  # noqa: BLE001
        logger.warning("mTLS: the state of CA %s before its change was not read: %s",
                       getattr(ca, 'descr', None), exc)
        return False


def close_if_now_blocked(ca, was_blocked, why, username=None):
    """After the commit of a change that may revoke or hold ``ca`` (an import, an installed renewal):
    the sessions under it end when it went from signing in to refusing. Never raises."""
    if was_blocked:
        return 0
    try:
        from models.ca import clear_request_caches
        clear_request_caches()
        if not _read_in_savepoint(ca):
            return 0
    except Exception as exc:  # noqa: BLE001 - the change stands; a new sign-in is still checked
        logger.error("mTLS: the state of CA %s after its change was not read: %s",
                     getattr(ca, 'descr', None), exc, exc_info=True)
        return None
    return close_sessions_under_ca(ca, why, username=username)


def close_under_new_cas(ca_ids, username=None):
    """After the commit that created the CAs ``ca_ids``: one imported into a revoked or held chain
    (itself or a CA above it) ends the sessions of the CAs already held below it. Never raises."""
    from models import CA, db
    for ca_id in ca_ids:
        if ca_id is None:
            continue
        try:
            ca = db.session.get(CA, ca_id)
            if ca is None:
                continue
            why = f'their CA {ca.descr} was imported into a revoked or held chain'
        except Exception as exc:  # noqa: BLE001 - the import stands; a new sign-in is still checked
            logger.warning("mTLS: imported CA #%s not read after its commit: %s", ca_id, exc)
            continue
        close_if_now_blocked(ca, False, why, username=username)
