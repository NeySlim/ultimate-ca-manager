"""
System Service Operations (HSM, Chain Repair, Service Status)
"""

from . import bp
from flask import g, request
from auth.unified import has_permission, require_auth
from utils.response import success_response, error_response
from services.audit_service import AuditService
from services.ski_aki_backfill import get_last_run, note_requested, requested_running
from services.scheduler_service import get_scheduler
from services.updates import get_current_version
from services import compliance_preflight, fips_preflight
import compliance_profiles
from models import db
from config.settings import CONTAINER_RESTART_REFUSAL, is_docker
from utils.ha import ha_enabled
import os
import psutil
import fips_mode
from datetime import datetime, timezone
import logging

logger = logging.getLogger(__name__)


@bp.route('/api/v2/system/hsm-status', methods=['GET'])
@require_auth(['read:settings'])
def get_hsm_status():
    """Get HSM availability status"""
    try:
        from utils.hsm_check import get_hsm_status as _get_status
        status = _get_status()
        return success_response(data=status)
    except Exception as e:
        logger.error(f"HSM status check failed: {e}")
        return error_response("HSM status check failed", 500)


# Friendly, admin-facing labels for the registered scheduler tasks. Falls back
# to the task's own description / a title-cased name when not listed here.
_TASK_LABELS = {
    'crl_auto_regen': 'CRL regeneration',
    'audit_log_cleanup': 'Audit log cleanup',
    'cert_expiry_alerts': 'Certificate expiry alerts',
    'acme_auto_renewal': 'ACME auto-renewal',
    'acme_order_recovery': 'ACME interrupted orders',
    'ski_aki_backfill': 'Certificate chain repair',
    'cert_auto_renewal': 'Certificate auto-renewal',
    'ocsp_cache_cleanup': 'OCSP cache cleanup',
    'update_check': 'Update check',
    'update_result': 'Update result',
    'files_reconcile': 'Certificate and key files',
    'kept_events': 'Events kept during a database outage',
    'previous_certificates': 'Previous versions of certificates',
    'certificate_dates_recheck': 'Certificate dates after a rolling update',
    'sqlite_statistics': 'Database statistics',
    'discovery_scan': 'Discovery scans',
    'scheduled_reports': 'Scheduled reports',
    'scheduled_backup': 'Scheduled backups',
    'session_cleanup': 'Session cleanup',
    'validation_type_catch_up': 'Validation type catch-up',
}


@bp.route('/api/v2/system/scheduler', methods=['GET'])
@require_auth(['read:settings'])
def get_scheduler_tasks():
    """List all registered scheduler tasks with their live status."""
    try:
        statuses = get_scheduler().get_all_tasks_status()
        tasks = []
        for name, st in statuses.items():
            st = dict(st)
            st['label'] = _TASK_LABELS.get(name, (st.get('description') or name.replace('_', ' ').title()))
            tasks.append(st)
        tasks.sort(key=lambda t: t['label'].lower())
        warnings = sum(1 for t in tasks if t.get('last_error') or t.get('last_status') == 'warning')
        return success_response(data={
            'tasks': tasks,
            'total': len(tasks),
            'warnings': warnings,
            'stale': any(t.get('stale') for t in tasks),
        })
    except Exception as e:
        logger.error(f"Failed to list scheduler tasks: {e}")
        return error_response("Failed to list scheduler tasks", 500)


@bp.route('/api/v2/system/scheduler/<task_name>/run', methods=['POST'])
@require_auth(['admin:system'])
def run_scheduler_task(task_name):
    """Trigger an immediate run of a registered scheduler task."""
    try:
        scheduler = get_scheduler()
        if task_name not in scheduler.get_all_tasks_status():
            return error_response("Task not found", 404)
        result = scheduler.run_task_now(task_name)
        if result is None:
            return error_response("Task not found", 404)
        queued = bool(result.get('queued'))
        if queued and task_name == 'ski_aki_backfill':
            # The CAs page reads a chain repair asked here as running, as one asked from that page
            note_requested(result)
        # A run still going has no outcome yet: its last_error is the previous run's
        AuditService.log_action(
            action='scheduler_task_run', resource_type='system', resource_name=task_name,
            details=(f"Started scheduler task: {task_name} (still running)" if queued
                     else f"Manually ran scheduler task: {task_name}"),
            success=True if queued else not bool(result.get('last_error')),
        )
        result['label'] = _TASK_LABELS.get(task_name, task_name.replace('_', ' ').title())
        if queued:  # still running in the scheduler process
            return success_response(data=result, message=f"Task '{task_name}' started")
        return success_response(data=result, message=f"Task '{task_name}' executed")
    except Exception as e:
        logger.error(f"Failed to run scheduler task {task_name}: {e}")
        return error_response("Failed to run scheduler task", 500)


def _chain_repair_payload(task_status, running=False):
    """The task's status and the counts its last run stored; `stats` is None before the first run.

    `error` is the last run's failure, None once a run succeeds or while one is still going."""
    last = get_last_run() or {}
    failed = not running and (task_status or {}).get('last_status') == 'failed'
    return {
        'task': task_status,
        'stats': last.get('stats'),
        'stats_at': last.get('finished_at'),
        'running': running,
        'error': ((task_status.get('last_error') or 'failed') if failed else None),
    }


@bp.route('/api/v2/system/chain-repair', methods=['GET'])
@require_auth(['read:cas'])
def get_chain_repair_status():
    """Get chain repair task status and last run stats"""
    try:
        task_status = get_scheduler().get_task_status('ski_aki_backfill') or {}
        # A run asked of the scheduler process and not over, from any worker or node
        return success_response(data=_chain_repair_payload(task_status, running=requested_running(task_status)))
    except Exception as e:
        logger.error(f"Failed to get chain repair status: {e}")
        return error_response("Failed to get chain repair status", 500)


@bp.route('/api/v2/system/chain-repair/run', methods=['POST'])
@require_auth(['write:cas'])
def run_chain_repair():
    """Trigger immediate chain repair"""
    try:
        result = get_scheduler().run_task_now('ski_aki_backfill')
        if result is None:
            return error_response("Chain repair task not found", 404)
        # Still going in the scheduler process: the stored counts are the previous run's
        running = bool(result.get('queued'))
        if running:
            note_requested(result)
        return success_response(data=_chain_repair_payload(result, running=running))
    except Exception as e:
        logger.error(f"Chain repair failed: {e}")
        return error_response("Chain repair failed", 500)


def _visible_blockers():
    """Startup blockers; their examples name users and objects, so only admin:system sees them."""
    blockers = fips_preflight.startup_blockers()
    if blockers is None or has_permission('admin:system', getattr(g, 'permissions', None) or []):
        return blockers
    return [{k: f[k] for k in ('id', 'severity', 'title', 'count')} for f in blockers]


@bp.route('/api/v2/system/service/status', methods=['GET'])
@require_auth(['read:settings'])
def get_service_status():
    """Get UCM service status: version, uptime, PID, memory"""
    try:
        proc = psutil.Process(os.getpid())
        parent = proc.parent()
        # Use parent (gunicorn master) if available, else current worker
        main_proc = parent if parent and 'gunicorn' in (parent.name() or '') else proc

        create_time = datetime.fromtimestamp(main_proc.create_time(), tz=timezone.utc)
        uptime_seconds = int((datetime.now(timezone.utc) - create_time).total_seconds())

        # Memory in MB
        mem_info = main_proc.memory_info()
        memory_mb = round(mem_info.rss / 1024 / 1024, 1)

        # Check if running in Docker
        is_docker_env = os.path.exists('/.dockerenv') or os.path.exists('/run/.containerenv') or os.environ.get('UCM_DOCKER') == '1'

        data = {
            'version': get_current_version(),
            'pid': main_proc.pid,
            'uptime_seconds': uptime_seconds,
            'started_at': create_time.isoformat(),
            'memory_mb': memory_mb,
            'is_docker': is_docker_env,
            'python_version': f"{os.sys.version_info.major}.{os.sys.version_info.minor}.{os.sys.version_info.micro}",
            'crypto': {**fips_mode.status(), 'blockers': _visible_blockers(),
                       'blockers_checked_at': fips_preflight.startup_state()['checked_at']},
        }
        if ha_enabled():
            # Per-node detail stays behind authentication; /health names no other node
            from services.scheduler_leader import cluster_nodes_detail
            from config.settings import Config
            data['cluster'] = {'node_id': Config.NODE_ID,
                               'nodes': cluster_nodes_detail(get_scheduler().wake_interval)}
        return success_response(data=data)
    except Exception as e:
        logger.error(f"Failed to get service status: {e}")
        return error_response("Failed to get service status", 500)


@bp.route('/api/v2/system/fips-preflight', methods=['GET'])
@require_auth(['admin:system'])
def get_fips_preflight():
    """What FIPS mode would refuse on this instance; reads only."""
    try:
        return success_response(data=fips_preflight.run())
    except Exception as e:
        logger.error(f"FIPS preflight failed: {e}")
        return error_response("FIPS preflight failed", 500)
    finally:
        db.session.rollback()


@bp.route('/api/v2/system/compliance-profiles', methods=['GET'])
@require_auth()
def list_compliance_profiles():
    """The compliance profiles and what each leaves a form to offer."""
    return success_response(data=[compliance_profiles.describe(n) for n in compliance_profiles.PROFILE_NAMES])


@bp.route('/api/v2/system/compliance-preflight', methods=['GET'])
@require_auth(['admin:system'])
def get_compliance_preflight():
    """What a compliance profile would refuse on this instance (or on one CA); reads only."""
    name, error = compliance_profiles.normalize(request.args.get('profile'))
    if error or name is None:
        return error_response(error or 'profile is required', 400)
    ca_id = request.args.get('ca', type=int)
    if request.args.get('ca') not in (None, '') and ca_id is None:
        return error_response('ca must be a CA id', 400)
    try:
        return success_response(data=compliance_preflight.run(name, ca_id))
    except LookupError:
        return error_response('CA not found', 404)
    except Exception as e:
        logger.error(f"Compliance preflight failed: {e}")
        return error_response("Compliance preflight failed", 500)
    finally:
        db.session.rollback()


@bp.route('/api/v2/system/service/restart', methods=['POST'])
@require_auth(['write:settings'])
def restart_service():
    """Restart the UCM service; in HA mode, every node in turn"""
    if is_docker() and not ha_enabled():
        return error_response(CONTAINER_RESTART_REFUSAL, 400)

    try:
        AuditService.log_action(
            action='service_restart',
            resource_type='system',
            details='Manual service restart requested from settings',
            success=True
        )

        from utils.service_manager import restart_service as do_restart
        success, message = do_restart()

        if success:
            return success_response(message=message)
        else:
            return error_response(message, 500)
    except Exception as e:
        logger.error(f"Failed to restart service: {e}")
        return error_response("Failed to restart service", 500)
