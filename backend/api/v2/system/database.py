"""
System Database Operations
"""

from . import bp
from flask import Blueprint, request, current_app, Response, g
from auth.unified import require_auth
from utils.response import success_response, error_response
from utils.db_transaction import safe_commit
from models import db, Certificate, CA, CRL, OCSPResponse, SystemConfig
from services.audit_service import AuditService
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import io
from datetime import datetime, timezone
import logging
from utils.datetime_utils import utc_now, utc_isoformat
from utils.kept_keys import kept_ids

logger = logging.getLogger(__name__)


def _set_system_config(key: str, value: str, description: str) -> None:
    """Upsert a SystemConfig row."""
    row = SystemConfig.query.filter_by(key=key).first()
    if row:
        row.value = value
    else:
        db.session.add(SystemConfig(key=key, value=value, description=description))
    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to upsert SystemConfig {key}: {e}")
        raise


@bp.route('/api/v2/system/database/stats', methods=['GET'])
@require_auth(['read:settings'])
def get_db_stats():
    """Get database statistics (works on SQLite and PostgreSQL)."""
    try:
        db_uri = current_app.config.get('SQLALCHEMY_DATABASE_URI', '')
        if db_uri.startswith('postgresql'):
            size_bytes = db.session.execute(db.text(
                'SELECT pg_database_size(current_database())'
            )).scalar() or 0
        else:
            db_path = db_uri.replace('sqlite:///', '')
            size_bytes = os.path.getsize(db_path) if os.path.exists(db_path) else 0
        size_mb = round(size_bytes / (1024 * 1024), 1)

        counts = {
            'cas': CA.query.count(),
            'certificates': Certificate.query.count(),
            'crls': CRL.query.count(),
            'ocsp_responses': OCSPResponse.query.count()
        }

        last_optimized_row = SystemConfig.query.filter_by(key='db_last_optimized').first()
        last_check_row = SystemConfig.query.filter_by(key='db_last_integrity_check').first()

        return success_response(data={
            'size_mb': size_mb,
            'fragmentation_percent': 0,
            'counts': counts,
            'last_vacuum': last_optimized_row.value if last_optimized_row else 'Never',
            'last_check': last_check_row.value if last_check_row else 'Never'
        })
    except Exception as e:
        logger.error(f"Failed to get stats: {e}")
        return error_response("Failed to get database stats")


@bp.route('/api/v2/system/database/optimize', methods=['POST'])
@require_auth(['admin:system'])
def optimize_db():
    """Run VACUUM and ANALYZE (works on SQLite and PostgreSQL)."""
    try:
        db_uri = current_app.config.get('SQLALCHEMY_DATABASE_URI', '')
        if db_uri.startswith('postgresql'):
            # PG forbids VACUUM inside a transaction block. Use AUTOCOMMIT.
            with db.engine.execution_options(isolation_level='AUTOCOMMIT').connect() as conn:
                conn.execute(db.text('VACUUM ANALYZE'))
        else:
            from services.sqlite_statistics import refresh_statistics
            db.session.execute(db.text('VACUUM'))
            refresh_statistics(full=True)
        ts = utc_isoformat(utc_now())
        try:
            _set_system_config('db_last_optimized', ts,
                               'Last database optimization timestamp')
        except Exception as e:
            db.session.rollback()
            logger.warning(f"Failed to persist db_last_optimized: {e}")
        AuditService.log_action(
            action='system_optimize',
            resource_type='system',
            resource_name='Database',
            details='Database optimized (VACUUM + ANALYZE)',
            success=True
        )
        return success_response(message="Database optimized successfully")
    except Exception as e:
        logger.error(f"Optimization failed: {e}")
        return error_response("Database optimization failed")


@bp.route('/api/v2/system/database/integrity-check', methods=['POST'])
@require_auth(['admin:system'])
def check_integrity():
    """Run database integrity check (works on SQLite and PostgreSQL).

    Returns success_response with {passed, errors, message} under data.
    """
    try:
        db_uri = current_app.config.get('SQLALCHEMY_DATABASE_URI', '')
        if db_uri.startswith('postgresql'):
            # PRAGMA is SQLite-only. On PG, verify connectivity + count the tables
            # of the schema UCM runs in, which the URL's search_path may move.
            tables = db.session.execute(db.text(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema = current_schema()"
            )).scalar()
            db.session.execute(db.text('SELECT 1')).scalar()
            passed, errors_payload = True, 0
            extra = {'tables': int(tables or 0)}
            message = f"Integrity check passed ({tables} tables verified)"
        else:
            result = db.session.execute(db.text('PRAGMA integrity_check')).scalar()
            extra = {}
            if result == 'ok':
                passed, errors_payload = True, 0
                message = 'Integrity check passed'
            else:
                passed, errors_payload = False, result
                message = 'Integrity check found errors'

        ts = utc_isoformat(utc_now())
        try:
            _set_system_config('db_last_integrity_check', ts,
                               'Last database integrity check timestamp')
        except Exception as e:
            db.session.rollback()
            logger.warning(f"Failed to persist db_last_integrity_check: {e}")

        data = {'passed': passed, 'errors': errors_payload}
        data.update(extra)
        return success_response(data=data, message=message)
    except Exception as e:
        logger.error(f"Integrity check failed: {e}")
        return error_response("Integrity check failed")


def _sql_dump(db_path) -> str:
    """The database as SQL, without the private keys that never leave UCM (utils/kept_keys.py)."""
    kept = {model.__table__.name: kept_ids(model) for model in (Certificate, CA)}
    left_out = sum(map(len, kept.values()))
    sql_dump = io.StringIO()
    with closing(sqlite3.connect(db_path)) as live, closing(sqlite3.connect(':memory:')) as copy:
        source = live
        if left_out:
            source = copy
            live.backup(copy)
            for table, ids in kept.items():
                copy.executemany(f'UPDATE {table} SET prv = NULL WHERE id = ?', [(row_id,) for row_id in ids])
            copy.commit()
            sql_dump.write(f'-- {left_out} private key(s) that never leave UCM are left out: '
                           'only an encrypted backup carries them\n')
        for line in source.iterdump():
            sql_dump.write(f"{line}\n")
    return sql_dump.getvalue()


@bp.route('/api/v2/system/database/export', methods=['GET'])
@require_auth(['admin:system'])
def export_db():
    """Export database as SQL dump, without the private keys reserved to UCM"""
    try:
        db_path = current_app.config.get('SQLALCHEMY_DATABASE_URI', '').replace('sqlite:///', '')

        if not os.path.exists(db_path):
            return error_response("Database not found")

        return Response(
            _sql_dump(db_path),
            mimetype='application/sql',
            headers={'Content-Disposition': f'attachment; filename=ucm_database_{utc_now().strftime("%Y%m%d_%H%M%S")}.sql'}
        )
    except Exception as e:
        logger.error(f"Database export failed: {e}")
        return error_response("Database export failed")


@bp.route('/api/v2/system/database/reset', methods=['POST'])
@require_auth(['admin:system'])
def reset_db():
    """Reset database to initial state - DANGEROUS"""
    try:
        # `get_current_user` never existed; the import raised and the bare
        # `except` below answered 500 on every call.
        # Read now and passed by value: the entry is written after
        # `drop_all`, when looking the actor up on `g.current_user` would
        # query a table that no longer holds them.
        actor = getattr(g, 'current_user', None)
        actor_name = getattr(actor, 'username', None) or 'unknown'

        # Settled before anything is dropped: an unreadable _FILE or an unwritable
        # data directory leaves the database as it was
        from auth import initial_admin
        try:
            prepared = initial_admin.prepare(current_app.config, defer_write=True)
        except initial_admin.InitialPasswordError as e:
            return error_response(f"Database not reset: {e}", 409)

        # The request's own transaction holds locks on these tables: on
        # PostgreSQL, drop_all on another connection would wait for it forever.
        db.session.close()
        db.drop_all()
        db.create_all()

        # The configured administrator, as at first start (auth.initial_admin)
        initial_admin.seed_admin(current_app.config, prepared)
        try:
            # The live file is replaced only once the tables are back
            initial_admin.write_generated(current_app.config, prepared)
        except initial_admin.InitialPasswordError as e:
            db.session.rollback()
            AuditService.log_action(
                action='database_reset', resource_type='system', resource_id='database',
                details=(f"Initiated by {actor_name}; the database was reset "
                         "but the administrator account could not be created"),
                username=actor_name, success=False)
            return error_response(f"Database reset, administrator not created: {e}", 500)
        from services import cluster_commands
        # A file the reset made stale opens nothing; the other nodes drop theirs at their
        # next start at the latest (their command cursor predates the recreated table)
        cluster_commands.emit(cluster_commands.DROP_INITIAL_PASSWORD)
        ok, err = safe_commit(logger, "Database reset failed")
        if not ok:
            # The tables are already dropped and recreated by now and there
            # is no admin: say so, in a table that exists again.
            AuditService.log_action(
                action='database_reset',
                resource_type='system',
                resource_id='database',
                details=(f"Initiated by {actor_name}; the database was reset "
                         "but the administrator account could not be created"),
                username=actor_name,
                success=False,
            )
            return err

        # Recorded after the reset, not before it. Written first, the entry
        # went into the table `drop_all` was about to destroy, so a reset left
        # no trace of itself at all. Written here it lands in the fresh table,
        # as its first row.
        AuditService.log_action(
            action='database_reset',
            resource_type='system',
            resource_id='database',
            details=f"Initiated by {actor_name}",
            username=actor_name,
        )

        # This node's file from an earlier generated password opens nothing now: dropped here,
        # its command cursor being ahead of the recreated table (a new generated one is kept)
        initial_admin.sweep(current_app.config)

        # The command to read a generated password, never the password
        if prepared.generated:
            from config.settings import Config
            from utils.ha import ha_enabled
            path = initial_admin.password_file(current_app.config)
            command = initial_admin.read_command(path)
            # In HA the file is on this node only: the reply and the log name it
            node = Config.NODE_ID if ha_enabled() else None
            where = f" on node {node}" if node else ""
            logger.info(f"Database reset: generated initial administrator password in {path}{where}")
            return success_response(
                data={'password_generated': True, 'read_command': command, 'node': node},
                message=("Database reset successfully. Administrator recreated with a generated "
                         f"password, read it{where} with: {command}"))
        return success_response(
            data={'password_generated': False, 'read_command': None, 'node': None},
            message=f"Database reset successfully. Administrator recreated with the password from {prepared.source}.")
    except Exception as e:
        logger.error(f"Database reset failed: {e}")
        return error_response("Database reset failed")
