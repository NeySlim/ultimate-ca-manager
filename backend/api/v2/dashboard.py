"""
Dashboard & Stats Routes v2.0
/api/dashboard/* - Statistics and overview
/api/stats/* - Public stats (login page)
"""

from flask import Blueprint, request, g
import logging
import os
from datetime import datetime, timedelta
from auth import ca_scope
from auth.ca_scope import scope_of
from auth.unified import require_auth
from utils.response import error_response, success_response
from utils.pagination import parse_request_limit

# The dashboard widgets show a handful of rows each. The number is the
# client's to choose, the ceiling is not: without one, `?limit=1000000` on
# /dashboard/activity loaded and serialised the whole audit table for any
# authenticated account.
DASHBOARD_MAX_ROWS = 100
from models import db, CA, Certificate, SystemConfig
from utils.cert_status import (
    count_rows, current_condition, expired_condition, issued_certificates, issued_condition,
    pending_condition, revoked_condition,
)
from services.cert.chain_revocation import chain_revoked_bucket, sound_expiring_condition, sound_valid_condition
from models.ssh import SSHCertificateAuthority, SSHCertificate
from sqlalchemy import and_, func, select, text, true
from utils.datetime_utils import utc_now, utc_isoformat, utc_iso_text, to_naive_utc
from utils.days_remaining import days_remaining

logger = logging.getLogger(__name__)

bp = Blueprint('dashboard_v2', __name__)

# A dedicated TSA signer within this many days of expiry shows as `warning` on
# the System Health widget; the overview alerts at the same threshold.
from services.dashboard_aggregates import TSA_SIGNER_WARN_DAYS, utc_day  # noqa: E402


def _scep_ca_usable(ca):
    """Whether api/scep_protocol.get_scep_service would accept *ca*: it
    refuses a CA without private key or certificate, an offline CA, and an
    HSM-backed or non-RSA CA (SCEP needs RSA envelope decryption)."""
    return bool(ca.has_private_key and ca.crt and not ca.offline and not ca.revoked_in_chain and not ca.uses_hsm
                and str(ca.key_type).startswith('RSA'))


def _scep_global_ca(value):
    """The CA scep_ca_id points at (numeric id or refid), or None."""
    if not value or value == '0':
        return None
    ca = None
    try:
        ca = db.session.get(CA, int(value))
    except (ValueError, TypeError):
        ca = None
    if ca is None:
        ca = CA.query.filter_by(refid=str(value)).first()
    return ca


def _holds(perm):
    """Whether the caller holds ``perm`` (on every CA for a limitable one)."""
    from auth.unified import has_permission
    return has_permission(perm, g.permissions or [])


def _status_rollback():
    """Reset the session after a failed status probe.

    On PostgreSQL a failed statement aborts the whole transaction; without a
    rollback every later probe in the same request fails with
    InFailedSqlTransaction and the remaining badges lie about their service.
    """
    try:
        db.session.rollback()
    except Exception:
        pass

_LEGACY_WITNESS = {
    ('smtp', 'not_configured'): ('offline', 'Not configured'),
    ('smtp', 'disabled'): ('warning', 'Configured but disabled'),
    ('smtp', 'incomplete'): ('warning', 'Enabled, port or From address missing'),
    ('webhooks', 'not_configured'): ('offline', 'No endpoints'),
    ('auto_renewal', 'enabled'): ('online', 'Scheduled'),
    ('auto_renewal', 'disabled'): ('offline', 'Disabled'),
    ('strict_readers', 'ok'): ('online', 'No stored certificate refused by strict readers'),
}


def _legacy_detail(read):
    """The figure a legacy message adds to its state, or None when it cannot be read."""
    try:
        return read()
    except Exception:
        logger.debug('legacy status detail unreadable', exc_info=True)
        _status_rollback()
        return None


def _legacy_witness(name, witness):
    """A witness of /health as the {status, message} pair of the historical route."""
    state, count = witness['state'], witness['count']
    if state == 'unavailable':
        return {'status': 'warning', 'message': 'Status unavailable'}
    if name == 'smtp' and state == 'ready':
        from models.email_notification import SMTPConfig
        host = _legacy_detail(lambda: (SMTPConfig.query.first().smtp_host or '').strip())
        return {'status': 'online', 'message': f'Host: {host}' if host else 'Configured'}
    if name == 'webhooks' and state == 'active':
        return {'status': 'online', 'message': f'{count} active endpoint(s)'}
    if name == 'webhooks' and state == 'none_active':
        return {'status': 'warning', 'message': f'{count} endpoint(s), none active'}
    if name == 'strict_readers' and state == 'found':
        return {'status': 'warning', 'message': f'{count} stored certificate(s) refused by strict readers'}
    if name == 'auto_renewal' and state == 'enabled':
        now_dt = utc_now()
        # Counted over the CAs whose certificates the caller reads (#464)
        scope = ca_scope.scope_of('read:certificates')
        pending = _legacy_detail(lambda: Certificate.query.filter(
            Certificate.revoked.isnot(True), Certificate.valid_to >= now_dt,
            Certificate.valid_to <= now_dt + timedelta(days=30), current_condition(),
            ca_scope.scope_condition(scope)).count()) if scope else None
        return {'status': 'online', 'message': f'Scheduled ({pending} pending)' if pending else 'Scheduled'}
    status, message = _LEGACY_WITNESS[(name, state)]
    return {'status': status, 'message': message}


# Client-safe messages for a dedicated TSA signer that /tsa cannot load, keyed
# by the coarse `reason` from describe_configured_signer(). The underlying
# detail (which can embed parse / key-loading exception text) is logged, never
# handed to the plain-auth dashboard caller.
_TSA_SIGNER_UNUSABLE_MSG = {
    'expired': 'Signer certificate has expired',
    'revoked': 'Signer certificate is revoked',
    'key_unavailable': 'Signer private key is unavailable',
    'invalid': 'Signer certificate is not usable',
}


@bp.route('/api/v2/stats/overview', methods=['GET'])
@require_auth(ca_scoped=True, key_scopes=['read:dashboard'])
def get_public_stats():
    """Overview counters; the CAs and certificates are those the caller reads (#464)"""
    try:
        
        total_cas = CA.query.filter(ca_scope.ca_filter('read:cas')).count()
        # Certificates, not signing requests: counting every row announced
        # the pending requests as certificates here too
        total_certs = issued_certificates(scope=scope_of('read:certificates')).count()
        
        # Account counts are told to the readers of the accounts only: 0 to anyone else
        acme_accounts = active_users = 0
        if _holds('read:acme'):
            try:
                acme_accounts = db.session.execute(text("SELECT COUNT(*) FROM acme_accounts")).scalar() or 0
            except Exception:
                _status_rollback()
                logger.debug("ACME accounts table not available")
        if _holds('read:users'):
            try:
                from models import User
                active_users = User.query.filter(User.active.is_(True)).count()
            except Exception:
                _status_rollback()
                logger.debug("Users table query failed")
        
        return success_response(data={
            'total_cas': total_cas,
            'total_certs': total_certs,
            'acme_accounts': acme_accounts,
            'active_users': active_users
        })
    except Exception as e:
        # Fallback if DB not ready
        return success_response(data={
            'total_cas': 0,
            'total_certs': 0,
            'acme_accounts': 0,
            'active_users': 0
        })


@bp.route('/api/v2/dashboard/stats', methods=['GET'])
@require_auth(ca_scoped=True, key_scopes=['read:dashboard'])
def get_dashboard_stats():
    """Dashboard statistics; certificate and CA figures within the caller's scope (#464)"""
    
    total_cas = CA.query.filter(ca_scope.ca_filter('read:cas')).count()

    # Rows holding a certificate. A row holding only a signing request is a
    # pending request, read through the same definition as the list that
    # shows it (utils/cert_status). The certificate figures are a partition,
    # like the certificates page: valid excludes the expiring ones, so the
    # status pie slices add up to the total, the certificates under a revoked
    # CA counted apart (#479); the Prometheus metrics answer the other way
    # round. One statement for all of them.
    now = utc_now()
    cert = issued_condition(scope=scope_of('read:certificates'))
    counts = count_rows({
        'total': cert,
        'expired': and_(cert, expired_condition(now)),
        'expiring': and_(cert, sound_expiring_condition(now)),
        'revoked': and_(cert, revoked_condition()),
        'valid': and_(cert, sound_valid_condition(now)),
        'chain_revoked': and_(cert, chain_revoked_bucket(now)),
        'pending': pending_condition(scope=scope_of('read:csrs'),
                                     owner=getattr(getattr(g, 'current_user', None), 'username', None)),
    })

    # Count ACME renewals (last 30 days)
    acme_renewals = 0
    try:
        thirty_days_ago = (utc_now() - timedelta(days=30)).isoformat()
        acme_renewals = db.session.execute(
            text("SELECT COUNT(*) FROM acme_orders WHERE created_at >= :date"),
            {'date': thirty_days_ago}
        ).scalar() or 0
    except Exception:
        logger.debug("ACME renewals query failed")

    # SSH statistics
    ssh_cas = 0
    ssh = {'certs': 0, 'user': 0, 'host': 0}
    try:
        ssh_cas = SSHCertificateAuthority.query.count()
        ssh = count_rows({'certs': true(), 'user': SSHCertificate.cert_type == 'user',
                          'host': SSHCertificate.cert_type == 'host'}, SSHCertificate)
    except Exception:
        logger.debug("SSH stats query failed - tables may not exist")

    return success_response(data={
        'total_cas': total_cas,
        'total_certificates': counts['total'],
        'valid': counts['valid'],
        'expiring_soon': counts['expiring'],
        'expired': counts['expired'],
        'revoked': counts['revoked'],
        'chain_revoked': counts['chain_revoked'],
        'pending_csrs': counts['pending'],
        'acme_renewals': acme_renewals,
        'ssh_cas': ssh_cas,
        'ssh_certificates': ssh['certs'],
        'ssh_user_certs': ssh['user'],
        'ssh_host_certs': ssh['host'],
    })


@bp.route('/api/v2/dashboard/recent-cas', methods=['GET'])
@require_auth(['read:cas'], ca_scoped=True)
def get_recent_cas():
    """Get recently created CAs"""
    
    limit = parse_request_limit(5, DASHBOARD_MAX_ROWS)
    
    recent = CA.query.filter(ca_scope.ca_filter('read:cas')).order_by(CA.created_at.desc()).limit(limit).all()
    
    return success_response(data=[{
        'id': ca.id,
        'refid': ca.refid,
        'descr': ca.descr,
        'common_name': ca.common_name,
        'is_root': ca.is_root,
        'created_at': utc_isoformat(ca.created_at),
        'valid_to': utc_isoformat(ca.valid_to)
    } for ca in recent])


@bp.route('/api/v2/dashboard/expiring-certs', methods=['GET'])
@require_auth(['read:certificates'], ca_scoped=True)
def get_expiring_certificates():
    """Get next certificates to expire (soonest first, not yet expired)"""
    
    limit = parse_request_limit(10, DASHBOARD_MAX_ROWS)
    
    # Only certs that haven't expired yet, sorted by soonest expiration
    certs = Certificate.query.filter(
        Certificate.valid_to != None,
        Certificate.valid_to > utc_now(),
        Certificate.revoked == False,
        current_condition(),
        ca_scope.certificate_filter('read:certificates'),
    ).order_by(Certificate.valid_to.asc()).limit(limit).all()

    # Flag the configured dedicated TSA signer so the widget can mark it as
    # infrastructure — its expiry means /tsa starts returning 503.
    from services.tsa_service import configured_signer_refid
    tsa_signer_refid = configured_signer_refid() or None

    # Delegated OCSP responders are infrastructure too: their expiry ends OCSP answers for the CA
    ocsp_ids = set()
    for row in SystemConfig.query.filter(
            SystemConfig.key.startswith('ocsp_responder_cert_', autoescape=True)).all():
        try:
            ocsp_ids.add(int(row.value))
        except (TypeError, ValueError):
            continue

    return success_response(data=[{
        'id': cert.id,
        'refid': cert.refid,
        'descr': cert.descr,
        'common_name': cert.common_name,
        'subject': cert.subject,
        'valid_from': utc_isoformat(cert.valid_from),
        'valid_to': utc_isoformat(cert.valid_to),
        'is_tsa_signer': bool(tsa_signer_refid) and cert.refid == tsa_signer_refid,
        'is_ocsp_responder': cert.id in ocsp_ids,
    } for cert in certs])


@bp.route('/api/v2/dashboard/activity', methods=['GET'])
@require_auth(key_scopes=['read:audit'])
def get_activity_log():
    """Get recent activity"""
    
    limit = parse_request_limit(20, DASHBOARD_MAX_ROWS)
    
    # Human-readable action labels
    ACTION_LABELS = {
        'login_success': 'Logged in',
        'login_failed': 'Login failed',
        'logout': 'Logged out',
        'create': 'Created',
        'update': 'Updated',
        'delete': 'Deleted',
        'revoke': 'Revoked',
        'export': 'Exported',
        'import': 'Imported',
        'sign': 'Signed',
        'renew': 'Renewed',
    }
    
    # The whole trail needs read:audit, as /audit/logs does; anyone else sees
    # their own events only (never the names typed at someone's failed login).
    from auth.unified import has_permission
    own_only = not has_permission('read:audit', g.permissions or [])
    try:
        results = db.session.execute(
            text(f"""
                SELECT action, resource_type, resource_id, username, timestamp, details
                FROM audit_logs
                {'WHERE username = :username' if own_only else ''}
                ORDER BY timestamp DESC
                LIMIT :limit
            """),
            {'limit': limit, 'username': g.current_user.username}
        ).fetchall()
        
        activity = []
        for row in results:
            action = row.action or 'Unknown'
            resource = row.resource_type or ''
            
            # Use details if available, otherwise build message
            if row.details:
                message = row.details
            else:
                action_label = ACTION_LABELS.get(action, action.replace('_', ' ').title())
                if resource and resource != 'user':
                    message = f"{action_label} {resource}"
                else:
                    message = action_label
            
            # A raw query gives SQLite's text, PostgreSQL's datetime: both UTC, sent with their 'Z'
            ts = row.timestamp
            ts = utc_isoformat(ts) if hasattr(ts, 'isoformat') else utc_iso_text(ts)
            
            activity.append({
                'type': resource or 'system',
                'action': action,
                'message': message,
                'timestamp': ts,
                'user': row.username or 'System',
            })
        
        return success_response(data={'activity': activity})
    except Exception as e:
        # A failure is an error, never an empty feed: the card tells the two apart
        logger.error(f"Activity log error: {e}")
        _status_rollback()
        return error_response('Activity log unavailable', 500)


@bp.route('/api/v2/dashboard/certificate-trend', methods=['GET'])
@require_auth(ca_scoped=True, key_scopes=['read:dashboard'])
def get_certificate_trend():
    """Get certificate activity trend (issued/revoked/expired per day)"""
    
    days = request.args.get('days', 7, type=int)
    days = min(max(days, 1), 90)  # clamp 1-90
    
    try:
        today = utc_now().date()
        start_date = today - timedelta(days=days - 1)
        start_dt = datetime.combine(start_date, datetime.min.time())
        end_dt = datetime.combine(today, datetime.max.time())
        
        # 3 grouped queries instead of 3×N, by whole UTC days on both engines, over the
        # certificates the caller reads (#464)
        seen = ca_scope.certificate_filter('read:certificates')

        def per_day(column, *where):
            day = utc_day(column)
            return db.session.execute(
                select(day, func.count()).select_from(Certificate)
                .where(column >= start_dt, column <= end_dt, seen, current_condition(), *where).group_by(day)
            ).fetchall()

        issued_rows = per_day(Certificate.created_at)
        revoked_rows = per_day(Certificate.revoked_at)
        expired_rows = per_day(Certificate.valid_to, Certificate.revoked.is_not(True))

        # Index by date string for O(1) lookup
        issued_map = {str(r[0]): r[1] for r in issued_rows}
        revoked_map = {str(r[0]): r[1] for r in revoked_rows}
        expired_map = {str(r[0]): r[1] for r in expired_rows}
        
        trend_data = []
        for i in range(days):
            day = start_date + timedelta(days=i)
            day_str = day.isoformat()
            label = day.strftime('%a') if days <= 7 else day.strftime('%d/%m')
            
            trend_data.append({
                'name': label,
                'date': day_str,
                'issued': issued_map.get(day_str, 0),
                'revoked': revoked_map.get(day_str, 0),
                'expired': expired_map.get(day_str, 0),
            })
        
        return success_response(data={'trend': trend_data})
    except Exception as e:
        # A failure is an error, never an empty trend: the Revocations card would read it as none
        logger.error(f"Certificate trend error: {e}")
        _status_rollback()
        return error_response('Certificate trend unavailable', 500)


@bp.route('/api/v2/dashboard/system-status', methods=['GET'])
@require_auth(ca_scoped=True, key_scopes=['read:dashboard'])
def get_system_status():
    """Get system services status (any authenticated caller)"""
    
    status = {
        'database': {'status': 'online', 'message': 'Connected'},
        'acme': {'status': 'online', 'message': 'Running'},
        'scep': {'status': 'online', 'message': 'Running'},
        'core': {'status': 'online', 'message': 'Operational'}
    }
    
    # Check database
    try:
        db.session.execute(text('SELECT 1'))
        status['database'] = {'status': 'online', 'message': 'Connected'}
    except Exception:
        _status_rollback()
        logger.debug('Database status check failed')
        status['database'] = {'status': 'offline', 'message': 'Connection failed'}
    
    # Check ACME service - check config first, then accounts
    try:
        acme_enabled = db.session.execute(text("SELECT value FROM system_config WHERE key = 'acme.enabled'")).scalar()
        acme_count = db.session.execute(text("SELECT COUNT(*) FROM acme_accounts")).scalar() or 0
        
        # Default to enabled when no config key exists (matches acme.py settings logic)
        is_enabled = acme_enabled != 'false' and acme_enabled != '0'
        
        if is_enabled:
            if acme_count > 0 and _holds('read:acme'):
                status['acme'] = {'status': 'online', 'message': f'{acme_count} accounts'}
            else:
                status['acme'] = {'status': 'online', 'message': 'Enabled'}
        else:
            status['acme'] = {'status': 'offline', 'message': 'Disabled'}
    except Exception:
        _status_rollback()
        logger.debug('ACME status check failed')
        status['acme'] = {'status': 'offline', 'message': 'Not configured'}
    
    # SCEP: the same rules as api/scep_protocol.get_scep_service (#328: the
    # tile used to be hardcoded online). The global toggle gates every
    # endpoint, profiles included, and only the literal 'true' (or no row at
    # all) enables it. A CA the endpoint would refuse (no key, no
    # certificate, offline, HSM-backed) does not count as serving, nor does
    # an enabled profile bound to such a CA.
    try:
        from models.scep import ScepProfile
        scep_enabled = db.session.execute(
            text("SELECT value FROM system_config WHERE key = 'scep_enabled'")
        ).scalar()
        if scep_enabled is not None and scep_enabled != 'true':
            status['scep'] = {'status': 'offline', 'message': 'Disabled'}
        else:
            scep_ca_id = db.session.execute(
                text("SELECT value FROM system_config WHERE key = 'scep_ca_id'")
            ).scalar()
            global_ca = _scep_global_ca(scep_ca_id)
            global_ok = global_ca is not None and _scep_ca_usable(global_ca)
            enabled_profiles = ScepProfile.query.filter_by(enabled=True).all()
            usable_profiles = 0
            for profile in enabled_profiles:
                profile_ca = CA.query.filter_by(refid=profile.ca_refid).first()
                if profile_ca is not None and _scep_ca_usable(profile_ca):
                    usable_profiles += 1
            # The profiles are counted to their readers only
            if (global_ok or usable_profiles) and not _holds('read:scep'):
                status['scep'] = {'status': 'online', 'message': 'Configured'}
            elif global_ok and usable_profiles:
                status['scep'] = {'status': 'online',
                                  'message': f'Configured, {usable_profiles} profile(s)'}
            elif global_ok:
                status['scep'] = {'status': 'online', 'message': 'Configured'}
            elif usable_profiles:
                status['scep'] = {'status': 'online', 'message': f'{usable_profiles} profile(s)'}
            elif global_ca is not None or enabled_profiles:
                status['scep'] = {'status': 'warning', 'message': 'Enabled, CA not usable'}
            else:
                status['scep'] = {'status': 'warning', 'message': 'Enabled, no CA assigned'}
    except Exception:
        _status_rollback()
        logger.debug('SCEP status check failed')
        status['scep'] = {'status': 'offline', 'message': 'Status unknown'}
    
    # EST status - check if configured
    try:
        est_enabled = db.session.execute(
            text("SELECT value FROM system_config WHERE key = 'est_enabled'")
        ).scalar()
        est_ca = db.session.execute(
            text("SELECT value FROM system_config WHERE key = 'est_ca_refid'")
        ).scalar()
        if est_enabled == 'true' and est_ca:
            status['est'] = {'status': 'online', 'message': 'Configured'}
        elif est_enabled == 'true':
            status['est'] = {'status': 'warning', 'message': 'Enabled, no CA assigned'}
        else:
            status['est'] = {'status': 'offline', 'message': 'Disabled'}
    except Exception:
        _status_rollback()
        logger.debug('EST status check failed')
        status['est'] = {'status': 'offline', 'message': 'Disabled'}
    
    # OCSP responder status - check if any CA has OCSP enabled
    try:
        # The service state is global; the CAs counted are those of the read:cas scope
        ocsp_enabled_count = CA.query.filter(CA.ocsp_enabled.is_(True)).count()
        ocsp_seen = CA.query.filter(CA.ocsp_enabled.is_(True), ca_scope.ca_filter('read:cas')).count()
        if ocsp_seen > 0:
            status['ocsp'] = {'status': 'online', 'message': f'{ocsp_seen} CA(s) with OCSP'}
        elif ocsp_enabled_count > 0:
            status['ocsp'] = {'status': 'online', 'message': 'Enabled'}
        else:
            status['ocsp'] = {'status': 'offline', 'message': 'No CA has OCSP enabled'}
    except Exception:
        _status_rollback()
        logger.debug('OCSP status check failed')
        status['ocsp'] = {'status': 'offline', 'message': 'Status unknown'}
    
    # CRL distribution status - check if any CA has CDP enabled
    try:
        cdp_count = CA.query.filter(CA.cdp_enabled.is_(True), ca_scope.ca_filter('read:cas')).count()
        if cdp_count > 0:
            status['crl'] = {'status': 'online', 'message': f'{cdp_count} CA(s) with CDP'}
        else:
            status['crl'] = {'status': 'online', 'message': 'Available on demand'}
    except Exception:
        _status_rollback()
        status['crl'] = {'status': 'online', 'message': 'Distribution active'}
    
    # Mail, webhook and renewal witnesses: the rules and the read:settings gate of /health
    from services.dashboard_aggregates import WITNESS_PERMISSION, allowed, witness_health
    for name in allowed(WITNESS_PERMISSION, g.permissions or []):
        status[name] = _legacy_witness(name, witness_health(name, db.session))

    # TSA (RFC 3161). A configured dedicated signer is a single point of failure:
    # /tsa returns 503 the moment it expires, is revoked, or its key stops
    # decrypting, with no CA fallback. Surface its health before that happens.
    # The status rules mirror api/tsa_protocol.py: the grandfathered enable rule
    # (missing tsa_enabled row = enabled) and the CA-path gates both live in
    # tsa_service helpers so the widget and the endpoint cannot drift apart.
    try:
        from services.tsa_service import (
            describe_configured_signer, tsa_ca_certificate_path_ready,
            tsa_is_enabled,
        )
        if not tsa_is_enabled():
            status['tsa'] = {'status': 'offline', 'message': 'Disabled'}
        else:
            signer = describe_configured_signer()
            if not signer.get('configured'):
                if tsa_ca_certificate_path_ready():
                    # Only with tsa_require_dedicated_cert turned off: RFC 3161 §2.3 refuses these tokens
                    status['tsa'] = {'status': 'warning',
                                     'message': 'Signing with CA certificate, not RFC 3161 compliant'}
                else:
                    status['tsa'] = {'status': 'offline',
                                     'message': 'No signing certificate configured'}
            elif not signer.get('usable'):
                logger.warning('TSA dashboard: dedicated signer unusable: %s',
                               signer.get('error'))
                status['tsa'] = {
                    'status': 'offline',
                    'message': _TSA_SIGNER_UNUSABLE_MSG.get(
                        signer.get('reason'), 'Signer certificate is not usable'),
                }
            else:
                dt = to_naive_utc(
                    datetime.fromisoformat(signer['not_after'])
                ) if signer.get('not_after') else None
                days_left = days_remaining(dt)
                if days_left is not None and days_left <= TSA_SIGNER_WARN_DAYS:
                    status['tsa'] = {
                        'status': 'warning',
                        'message': f'Signer expires in {max(days_left, 0)} day(s)',
                    }
                else:
                    status['tsa'] = {'status': 'online', 'message': 'Dedicated signer'}
    except Exception:
        _status_rollback()
        # A resolver bug is exactly when the dashboard must not claim health.
        logger.debug('TSA status check failed', exc_info=True)
        status['tsa'] = {'status': 'warning', 'message': 'Status unavailable'}

    # Off (no key, or a disable done and in its grace): private keys are written to the
    # database unencrypted; only those who can enable encryption are told, as the status says
    from security.dek_rotation import shown_as_enabled
    from auth.unified import has_permission
    if has_permission('admin:system', g.permissions):
        if shown_as_enabled():
            status['key_encryption'] = {'status': 'online', 'message': 'Private keys encrypted'}
        else:
            status['key_encryption'] = {'status': 'warning', 'message': 'Private keys not encrypted'}

    # Core is online if we can respond
    status['core'] = {'status': 'online', 'message': 'Operational'}

    return success_response(data=status)
