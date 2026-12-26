"""What has to happen once a restore has been applied, for either route.

There are two ways to ask for a restore and they had drifted apart on every
step after the archive was read: one recorded the restore in a way that could
turn a success into a failure, one asked the service to restart and the other
told the operator to do it themselves, and only one of them handed back what
the archive had said about itself.

The steps live here so that the page an operator happened to use stops
deciding what their restore does.
"""
import logging

from services.audit_service import AuditService

logger = logging.getLogger(__name__)


def record_restore(**fields) -> None:
    """Write an audit entry without letting it undo the answer.

    `AuditService.log_action` catches its own failures, but its handler calls
    `db.session.rollback()`, which can raise in turn on a connection a
    replacing restore has just invalidated. Called bare inside a route whose
    outer handler answers 500, that turned a restore that had completed into
    "Restore failed". One route had always guarded it and the other had not.
    """
    try:
        AuditService.log_action(**fields)
    except Exception:
        logger.exception("Operation completed but audit logging failed")


def record_failure(action: str, resource_name: str, reason: str) -> None:
    """Audit a backup or restore that was refused or failed, with `success=False`.

    One rule for both routes: every attempt the route itself refuses or sees fail leaves
    exactly one line, whose reason is a fixed phrase, never exception text, password or path.
    A request stopped before the route (body over the upload limit, HA guard, wrong media type) leaves none.
    """
    record_restore(action=action, resource_type='system',
                   resource_name=resource_name, details=reason, success=False)


# Stable prefix of a restore refused before the archive was read (the bell keys on it).
REQUEST_REFUSED = 'Restore request refused: '


def record_request_refusal(resource_name: str, reason: str) -> None:
    record_failure('system_restore', resource_name, REQUEST_REFUSED + reason)


def request_restart() -> tuple:
    """Ask the service to restart, the one way this project restarts.

    A restore replaces the certificate authorities, their keys and the
    identities; the running workers hold the previous ones in memory.

    Returns (requested, message). `restart_service` returns a pair, and
    reading it as a single truth value made `restart_requested` true even
    when the restart had not been asked for: the operator was told to sign in
    again and nothing was coming.
    """
    try:
        from utils.service_manager import restart_service
        requested, detail = restart_service()
        return bool(requested), (detail or "restart requested")
    except Exception as exc:
        logger.warning("Restore: could not request a restart: %s", exc)
        return False, "restart the service manually"


def restore_message(results) -> str:
    """The sentence both routes answer with, warnings included."""
    from services.backup.restore_report import with_restore_warnings

    requested = (results or {}).get('restart_requested')
    detail = (results or {}).get('restart_detail') or 'restart the service manually'
    opening = ("Backup restored successfully. Sign in again"
               if requested else
               f"Backup restored successfully. Restart the service to "
               f"finish: {detail}")
    return with_restore_warnings(opening, results)


def attach_restore_todo(results) -> None:
    """Put the per-element lines in the answer, on both restore routes: `todo`, and in
    `todo_info` those of them that only tell what was done."""
    from services.backup.restore_report import restore_info_lines, restore_todo_lines
    results['todo'] = restore_todo_lines(results)
    results['todo_info'] = restore_info_lines(results)


def restore_actor():
    """The account asking for the restore, named in the cluster maintenance it holds."""
    from flask import g
    return getattr(getattr(g, 'current_user', None), 'username', None)


def maintenance_refusal(refused):
    """409 for a restore the HA cluster maintenance refused: nothing was restored."""
    from flask import jsonify
    from utils.response import PROBLEM_CONTENT_TYPE, build_problem
    body = build_problem(str(refused), 409)
    body['code'] = refused.code
    missing = getattr(refused, 'missing', None)
    if missing:
        body['nodes'] = missing
    response = jsonify(body)
    response.mimetype = PROBLEM_CONTENT_TYPE
    return response, 409


def preflight_v4(stream, password) -> None:
    """A v4 archive's password, header and schema, checked in the request (cheap: its
    header and first chunk); an older archive is checked by the job, which decrypts it."""
    from services.backup import container
    from services.backup_service import BackupService
    start = stream.tell()
    head = stream.read(container.HEADER_PREFIX_SIZE)
    stream.seek(start)
    if container.format_version_of(head) == container.FORMAT_VERSION_V4:
        BackupService().check_archive_opens(stream, password)


def start_restore(file, password, audited_name, mode='replace'):
    """Both restore routes: the archive in the job's file, then the job, then the bounded
    wait. A start refused (slot held, maintenance) removes the file at once."""
    import uuid
    from api.v2.system.jobs import busy_response, started_response, suspended_response
    from models import db
    from services import jobs
    from services.jobs import restore as restore_job
    from services.jobs import store
    from utils.response import error_response
    job_id = str(uuid.uuid4())
    try:
        name = restore_job.write_archive(job_id, file.stream)
    except OSError as exc:
        logger.error("Restore: the upload could not be stored: %s", type(exc).__name__)
        record_failure('system_restore', audited_name,
                       'Restore failed: the upload could not be stored')
        return error_response('The uploaded archive could not be stored on this server', 500)
    try:
        jobs.start_job(restore_job.KIND, params=restore_job.params_of(audited_name, file.filename, mode),
                       secret=password, file_name=name, job_id=job_id)
    except jobs.JobsSuspended:
        store.purge_file(name)
        return suspended_response()
    except jobs.SlotBusy as busy:
        store.purge_file(name)
        record_request_refusal(audited_name, 'a backup or another restore is running')
        return busy_response(busy)
    except BaseException:
        store.purge_file(name)
        raise
    # No transaction of this request stays open while the restore runs
    db.session.rollback()
    response = started_response(job_id)
    _forget_revoked_session(job_id)
    return response


def _forget_revoked_session(job_id):
    """The answer of a restore that revoked every session never writes the caller's back."""
    from flask import has_request_context, session
    from services import jobs
    from services.jobs import restore as restore_job
    if not has_request_context():
        return
    try:
        row = jobs.get_job(job_id)
    except Exception:
        return
    if row is None or row['phase'] not in restore_job.REVOKED or not session:
        return
    from auth.session_epoch import holds_current_epoch
    try:
        stale = not holds_current_epoch(session)
    except Exception:
        stale = True
    if stale:
        session.clear()
