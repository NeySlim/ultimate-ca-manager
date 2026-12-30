"""
Discovery API v2
Scan profiles, async scanning, results, history.
"""
import ipaddress
import logging

from flask import Blueprint, request, current_app, g
from auth.unified import require_auth
from utils.json_body import optional_json_object
from utils.response import success_response, error_response, created_response, no_content_response
from utils.pagination import parse_request_limit, parse_request_pagination, parse_request_sort, rank_of

logger = logging.getLogger(__name__)

bp = Blueprint('discovery', __name__)

import re
from models import db
_VALID_TARGET_RE = re.compile(r'^[a-zA-Z0-9._:\-\[\]/]+$')

_MAX_TARGETS_PROFILE = 1000
_MAX_TARGETS_ADHOC = 500
_MAX_PORTS = 100
_MAX_SUBNET_HOSTS = 1024  # /22 IPv4 equivalent — covers v4 AND v6


def _validate_targets(targets, cap):
    if not isinstance(targets, list) or not targets:
        return False, "Targets must be a non-empty list"
    if len(targets) > cap:
        return False, f"Maximum {cap} targets per scan"
    for t in targets:
        if not isinstance(t, str) or not _VALID_TARGET_RE.match(t.strip()):
            return False, "Invalid target format: targets must be hostnames, IPs, or CIDR notation"
    return True, None


def _validate_ports(ports):
    if not isinstance(ports, list) or not ports:
        return False, "Ports must be a non-empty list"
    if len(ports) > _MAX_PORTS:
        return False, f"Maximum {_MAX_PORTS} ports per scan"
    for p in ports:
        if not isinstance(p, int) or isinstance(p, bool) or p < 1 or p > 65535:
            return False, "Ports must be integers between 1 and 65535"
    return True, None


def _protocol_error(data):
    """The message for a `protocol` that is none of auto, tls, smtp, imap, pop3, ldap, ftp."""
    from services.tls_starttls import normalize_protocol
    try:
        normalize_protocol(data.get('protocol'))
    except ValueError as exc:
        return str(exc)
    return None


def _validate_subnet(cidr):
    try:
        net = ipaddress.ip_network(cidr, strict=False)
    except (ValueError, TypeError):
        return None, "Invalid subnet notation"
    if net.num_addresses > _MAX_SUBNET_HOSTS:
        return None, f"Subnet too large (max {_MAX_SUBNET_HOSTS} addresses)"
    return net, None


def _safe_int(val, default, lo=None, hi=None):
    """Safely cast to int with bounds. Returns default on invalid input."""
    try:
        v = int(val)
    except (ValueError, TypeError):
        return default
    if lo is not None:
        v = max(v, lo)
    if hi is not None:
        v = min(v, hi)
    return v

_service = None


def _notify_email_error(data):
    from utils.san_parse import is_valid_san_email
    value = data.get('notify_email')
    if value in (None, ''):
        return None
    if not isinstance(value, str) or len(value.strip()) > 255 or not is_valid_san_email(value):
        return 'notify_email must be a single email address'
    return None


def _get_service():
    global _service
    if _service is None:
        from services.discovery_service import DiscoveryService
        _service = DiscoveryService()
    return _service


def _audit(action, resource_name='', resource_id=None, details=''):
    """Helper to log discovery audit events."""
    try:
        from services.audit_service import AuditService
        AuditService.log_action(
            action=action,
            resource_type='discovery',
            resource_id=resource_id,
            resource_name=resource_name,
            details=details,
            success=True,
        )
    except Exception:
        pass


# ==================== Scan Profiles ====================

@bp.route('/api/v2/discovery/profiles', methods=['GET'])
@require_auth(['read:certificates'])
def list_profiles():
    """List all scan profiles."""
    svc = _get_service()
    return success_response(data=svc.get_profiles())


@bp.route('/api/v2/discovery/profiles', methods=['POST'])
@require_auth(['admin:system'])
def create_profile():
    """Create a new scan profile."""
    data = request.get_json()
    if not data or not data.get('name'):
        return error_response("Profile name is required", 400)
    ok, err = _validate_targets(data.get('targets'), _MAX_TARGETS_PROFILE)
    if not ok:
        return error_response(err, 400)
    err = _notify_email_error(data) or _protocol_error(data)
    if err:
        return error_response(err, 400)
    if 'ports' in data:
        ok, err = _validate_ports(data['ports'])
        if not ok:
            return error_response(err, 400)
    svc = _get_service()
    try:
        profile = svc.create_profile(data)
        _audit('discovery_profile_created', resource_name=data['name'],
               resource_id=profile.get('id'), details=f"Targets: {', '.join(data['targets'][:5])}")
        return created_response(data=profile, message="Profile created")
    except Exception as e:
        if 'UNIQUE' in str(e):
            return error_response("A profile with this name already exists", 409)
        logger.error(f"Failed to create profile: {e}")
        return error_response("Failed to create profile", 500)


@bp.route('/api/v2/discovery/profiles/<int:profile_id>', methods=['GET'])
@require_auth(['read:certificates'])
def get_profile(profile_id):
    """Get a single scan profile."""
    svc = _get_service()
    profile = svc.get_profile(profile_id)
    if not profile:
        return error_response("Profile not found", 404)
    return success_response(data=profile)


@bp.route('/api/v2/discovery/profiles/<int:profile_id>', methods=['PUT'])
@require_auth(['admin:system'])
def update_profile(profile_id):
    """Update a scan profile."""
    data = request.get_json()
    if not data:
        return error_response("No data provided", 400)
    if 'targets' in data:
        ok, err = _validate_targets(data['targets'], _MAX_TARGETS_PROFILE)
        if not ok:
            return error_response(err, 400)
    err = _notify_email_error(data) or _protocol_error(data)
    if err:
        return error_response(err, 400)
    if 'ports' in data:
        ok, err = _validate_ports(data['ports'])
        if not ok:
            return error_response(err, 400)
    svc = _get_service()
    profile = svc.update_profile(profile_id, data)
    if not profile:
        return error_response("Profile not found", 404)
    _audit('discovery_profile_updated', resource_name=profile.get('name', ''),
           resource_id=profile_id, details=f"Updated fields: {', '.join(data.keys())}")
    return success_response(data=profile, message="Profile updated")


@bp.route('/api/v2/discovery/profiles/<int:profile_id>', methods=['DELETE'])
@require_auth(['admin:system'])
def delete_profile(profile_id):
    """Delete a scan profile."""
    svc = _get_service()
    if not svc.delete_profile(profile_id):
        return error_response("Profile not found", 404)
    _audit('discovery_profile_deleted', resource_id=profile_id,
           details=f"Profile {profile_id} deleted")
    return no_content_response()


# ==================== Scanning ====================

@bp.route('/api/v2/discovery/profiles/<int:profile_id>/scan', methods=['POST'])
@require_auth(['admin:system'])
def scan_profile(profile_id):
    """Trigger a scan for a profile. Returns scan run ID."""
    svc = _get_service()
    profile = svc.get_profile(profile_id)
    if not profile:
        return error_response("Profile not found", 404)

    username = g.current_user.username if hasattr(g, 'current_user') else 'unknown'

    run_id = svc.start_scan(
        targets=profile['targets'],
        ports=profile['ports'],
        profile_id=profile_id,
        triggered_by='manual',
        triggered_by_user=username,
        app=current_app._get_current_object(),
        timeout=profile.get('timeout', 5),
        max_workers=profile.get('max_workers', 20),
        resolve_dns=profile.get('resolve_dns', False),
        protocol=profile.get('protocol', 'auto'),
    )
    _audit('discovery_scan_started', resource_name=profile.get('name', ''),
           resource_id=run_id, details=f"Profile scan: {profile.get('name')}, targets: {len(profile['targets'])}")
    return success_response(data={'scan_run_id': run_id}, message="Scan started")


@bp.route('/api/v2/discovery/scan', methods=['POST'])
@require_auth(['admin:system'])
def ad_hoc_scan():
    """Ad-hoc scan without a saved profile."""
    data = request.get_json()
    if not data:
        return error_response("No data provided", 400)

    targets = data.get('targets', [])
    subnet = data.get('subnet')
    ports = data.get('ports', [443])
    timeout = _safe_int(data.get('timeout', 5), 5, lo=1, hi=30)
    scan_max_workers = _safe_int(data.get('max_workers', 20), 20, lo=1, hi=50)
    resolve_dns = bool(data.get('resolve_dns', False))
    err = _protocol_error(data)
    if err:
        return error_response(err, 400)
    from services.tls_starttls import normalize_protocol
    protocol = normalize_protocol(data.get('protocol'))

    if not targets and not subnet:
        return error_response("Provide either 'targets' or 'subnet'", 400)

    ok, err = _validate_ports(ports)
    if not ok:
        return error_response(err, 400)

    if targets:
        ok, err = _validate_targets(targets, _MAX_TARGETS_ADHOC)
        if not ok:
            return error_response(err, 400)

    if subnet:
        _net, err = _validate_subnet(subnet)
        if err:
            return error_response(err, 400)

    svc = _get_service()
    username = g.current_user.username if hasattr(g, 'current_user') else 'unknown'

    if subnet:
        run_id = svc.start_subnet_scan(
            cidr=subnet, ports=ports,
            triggered_by='manual', triggered_by_user=username,
            app=current_app._get_current_object(),
            timeout=timeout, max_workers=scan_max_workers,
            resolve_dns=resolve_dns, protocol=protocol,
        )
        _audit('discovery_scan_started', resource_id=run_id,
               details=f"Ad-hoc subnet scan: {subnet}")
    else:
        run_id = svc.start_scan(
            targets=targets, ports=ports,
            triggered_by='manual', triggered_by_user=username,
            app=current_app._get_current_object(),
            timeout=timeout, max_workers=scan_max_workers,
            resolve_dns=resolve_dns, protocol=protocol,
        )
        _audit('discovery_scan_started', resource_id=run_id,
               details=f"Ad-hoc scan: {len(targets)} targets")

    return success_response(data={'scan_run_id': run_id}, message="Scan started")


# ==================== Scan History ====================

@bp.route('/api/v2/discovery/runs', methods=['GET'])
@require_auth(['read:certificates'])
def list_runs():
    """List scan run history."""
    limit = parse_request_limit(50, 200)
    offset = _safe_int(request.args.get('offset', 0), 0, lo=0)
    profile_id = request.args.get('profile_id', type=int)
    svc = _get_service()
    items, total = svc.get_runs(limit=limit, offset=offset, profile_id=profile_id)
    return success_response(data={'items': items, 'total': total})


@bp.route('/api/v2/discovery/runs/<int:run_id>', methods=['GET'])
@require_auth(['read:certificates'])
def get_run(run_id):
    """Get details of a single scan run."""
    svc = _get_service()
    run = svc.get_run(run_id)
    if not run:
        return error_response("Scan run not found", 404)
    return success_response(data=run)


def _hosts_filter():
    """The `outcome` (repeatable) and `search` of the hosts of a run, or a 400 for an unknown outcome."""
    from services.discovery.ledger import OUTCOMES
    outcomes = request.args.getlist('outcome')
    if any(outcome not in OUTCOMES for outcome in outcomes):
        return None, error_response(f"outcome must be one of: {', '.join(OUTCOMES)}", 400)
    return {'outcomes': outcomes, 'search': request.args.get('search', '').strip() or None}, None


@bp.route('/api/v2/discovery/runs/<int:run_id>/hosts', methods=['GET'])
@require_auth(['read:certificates'])
def list_run_hosts(run_id):
    """The hosts a scan handled so far with their outcome, paged, while it runs and after."""
    from models import DiscoveryHostResult as H, ScanRun
    from services.discovery.ledger import OUTCOMES
    if db.session.get(ScanRun, run_id) is None:
        return error_response("Scan run not found", 404)
    filters, err = _hosts_filter()
    if err:
        return err
    sort = parse_request_sort({'checked_at': H.id, 'target': H.target, 'outcome': rank_of(H.outcome, OUTCOMES)},
                              ('checked_at', 'asc'), tiebreak=H.id)
    page, per_page = parse_request_pagination(default_per_page=50, max_per_page=200)
    items, total = _get_service().get_run_hosts(run_id, limit=per_page, offset=(page - 1) * per_page,
                                                order_by=sort.clauses, **filters)
    return success_response(data={'items': items, 'total': total})


@bp.route('/api/v2/discovery/runs/<int:run_id>/hosts/export', methods=['GET'])
@require_auth(['read:certificates'])
def export_run_hosts(run_id):
    """The hosts of a scan as CSV or JSON, narrowed as the list."""
    import csv
    import io
    import json
    from flask import Response
    from models import ScanRun
    from utils.csv_cells import csv_row
    if db.session.get(ScanRun, run_id) is None:
        return error_response("Scan run not found", 404)
    fmt = request.args.get('format', 'csv')
    if fmt not in ('csv', 'json'):
        return error_response("format must be csv or json", 400)
    filters, err = _hosts_filter()
    if err:
        return err
    output, count = io.StringIO(), 0
    if fmt == 'csv':
        writer = csv.writer(output)
        writer.writerow(['target', 'port', 'sni_hostname', 'outcome', 'error', 'checked_at', 'certificate_id',
                         'subject', 'issuer', 'not_after', 'status', 'dns_hostname'])
    for item in _get_service().iter_run_hosts(run_id, **filters):
        if fmt == 'csv':
            cert = item['certificate'] or {}
            writer.writerow(csv_row([item[k] for k in ('target', 'port', 'sni_hostname', 'outcome', 'error',
                                                       'checked_at')]
                                    + [cert.get(k) for k in ('id', 'subject', 'issuer', 'not_after', 'status',
                                                             'dns_hostname')]))
        else:
            output.write((',\n' if count else '[\n') + json.dumps(item))
        count += 1
    if fmt == 'json':
        output.write('\n]' if count else '[]')
    _audit('discovery_export', resource_id=run_id, details=f"{fmt.upper()} export: {count} hosts of scan {run_id}")
    return Response(output.getvalue(), mimetype='application/json' if fmt == 'json' else 'text/csv',
                    headers={'Content-Disposition': f'attachment; filename=discovery_scan_{run_id}_hosts.{fmt}'})


# ==================== Results ====================

def _expiry_arg():
    """The `expiry` view of the list and the export (expired, expiring), or a 400 for another value."""
    from services.discovery.query import EXPIRY_VIEWS
    expiry = request.args.get('expiry', '').strip() or None
    if expiry and expiry not in EXPIRY_VIEWS:
        return None, error_response(f"expiry must be one of: {', '.join(EXPIRY_VIEWS)}", 400)
    return expiry, None


@bp.route('/api/v2/discovery', methods=['GET'])
@require_auth(['read:certificates'])
def list_discovered():
    """List discovered certificates, paged by ``page``/``per_page`` or ``limit``/``offset``,
    sorted by ``sort_by``/``sort_order`` (last seen first by default)."""
    from models.discovered_certificate import DiscoveredCertificate as D
    sort = parse_request_sort({
        'last_seen': D.last_seen,
        'first_seen': D.first_seen,
        'not_after': D.not_after,
        'target': D.target,
        'issuer': D.issuer,
        'subject': D.subject,
        # The worst first: a scan error, then what UCM does not manage
        'status': rank_of(D.status, ('error', 'unmanaged', 'managed')),
    }, ('last_seen', 'desc'), tiebreak=D.id)
    if 'page' in request.args or 'per_page' in request.args:
        page, limit = parse_request_pagination(default_per_page=50, max_per_page=200)
        offset = (page - 1) * limit
    else:
        limit = parse_request_limit(50, 200)
        offset = _safe_int(request.args.get('offset', 0), 0, lo=0)
    profile_id = request.args.get('profile_id', type=int)
    status_list = request.args.getlist('status')
    search = request.args.get('search', '').strip()
    expiry, err = _expiry_arg()
    if err:
        return err
    svc = _get_service()
    items, total = svc.get_all(limit=limit, offset=offset,
                               profile_id=profile_id,
                               status=status_list if status_list else None,
                               search=search or None, order_by=sort.clauses, expiry=expiry)
    return success_response(data={'items': items, 'total': total})


@bp.route('/api/v2/discovery/stats', methods=['GET'])
@require_auth(['read:certificates'])
def get_stats():
    """Get discovery statistics."""
    profile_id = request.args.get('profile_id', type=int)
    svc = _get_service()
    return success_response(data=svc.get_stats(profile_id=profile_id))


@bp.route('/api/v2/discovery/<int:disc_id>', methods=['GET'])
@require_auth(['read:certificates'])
def get_discovered(disc_id):
    """Get discovered certificate detail with parsed extensions."""
    from models.discovered_certificate import DiscoveredCertificate
    cert = db.session.get(DiscoveredCertificate, disc_id)
    if not cert:
        return error_response("Not found", 404)

    data = cert.to_dict()

    # Parse extensions and cert info from stored PEM
    if cert.pem_certificate:
        try:
            from utils.cert_extensions import parse_certificate_extensions, parse_certificate_info
            data['extensions'] = parse_certificate_extensions(cert.pem_certificate)
            cert_info = parse_certificate_info(cert.pem_certificate)
            data['key_algorithm'] = cert_info.get('key_algorithm')
            data['key_size'] = cert_info.get('key_size')
            data['curve'] = cert_info.get('curve')
            data['signature_algorithm'] = cert_info.get('signature_algorithm')
            data['fingerprint_sha1'] = cert_info.get('fingerprint_sha1')
            if not data.get('fingerprint_sha256'):
                data['fingerprint_sha256'] = cert_info.get('fingerprint_sha256')
        except Exception:
            pass
        data['inspection'] = _inspection(cert)
        if cert.status == 'managed' and not cert.ucm_certificate_id:
            data['ucm_ca_id'] = _get_service().authority_of(cert.fingerprint_sha256)

    return success_response(data=data)


def _inspection(cert):
    """The certificate found as the SSL Checker answers one, from what the scan kept; `handshake_kept`
    is False when it kept no TLS version, cipher nor chain (scanned before 3.15). None: unreadable."""
    import re
    import ssl
    from cryptography import x509
    from api.v2.tools.presented import presentation
    kept = cert.handshake_kept
    try:
        sent = [ssl.PEM_cert_to_DER_cert(pem) for pem in re.findall(
            '-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----', (kept and cert.presented_chain) or '', re.S)]
        name = cert.sni_hostname or cert.target
        info = presentation(
            x509.load_pem_x509_certificate(cert.pem_certificate.encode()), sent, name, cert.port,
            cert.protocol or 'tls', cert.tls_version if kept else None,
            {'name': cert.cipher} if kept and cert.cipher else None, name_known=not _is_address(name))
    except Exception as e:
        logger.warning(f'Discovered certificate {cert.id} could not be read: {e}')
        return None
    return {**info, 'handshake_kept': kept}


def _is_address(host):
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


@bp.route('/api/v2/discovery/<int:disc_id>', methods=['DELETE'])
@require_auth(['delete:certificates'])
def delete_discovered(disc_id):
    """Delete a single discovered certificate."""
    svc = _get_service()
    if not svc.delete(disc_id):
        return error_response("Not found", 404)
    _audit('discovery_result_deleted', resource_id=disc_id,
           details=f"Discovered certificate {disc_id} deleted")
    return no_content_response()


@bp.route('/api/v2/discovery', methods=['DELETE'])
@require_auth(['admin:system'])
def delete_all_discovered():
    """Delete all discovered certificates."""
    profile_id = request.args.get('profile_id', type=int)
    svc = _get_service()
    count = svc.delete_all(profile_id=profile_id)
    _audit('discovery_results_purged', details=f"Deleted {count} discovered certificates"
           + (f" for profile {profile_id}" if profile_id else ""))
    return success_response(data={'deleted': count}, message=f"Deleted {count} records")


# ==================== Export ====================

@bp.route('/api/v2/discovery/export', methods=['GET'])
@require_auth(['read:certificates'])
def export_discovered():
    """Export discovered certificates as CSV or JSON."""
    import csv
    import io
    from flask import Response
    from utils.csv_cells import csv_dict

    fmt = request.args.get('format', 'csv')
    profile_id = request.args.get('profile_id', type=int)
    status_list = request.args.getlist('status')
    search = request.args.get('search', '').strip()
    expiry, err = _expiry_arg()
    if err:
        return err
    svc = _get_service()
    items, total = svc.get_all(limit=10000, offset=0, profile_id=profile_id,
                               status=status_list if status_list else None,
                               search=search or None, expiry=expiry)

    if fmt == 'json':
        import json
        _audit('discovery_export', details=f"JSON export: {total} certificates")
        return Response(
            json.dumps(items, indent=2, default=str),
            mimetype='application/json',
            headers={'Content-Disposition': 'attachment; filename=discovered_certificates.json'}
        )

    # CSV export
    output = io.StringIO()
    # New columns go last: a consumer that reads by position keeps its columns
    fields = ['target', 'port', 'sni_hostname', 'dns_hostname', 'subject', 'issuer', 'serial_number',
              'not_before', 'not_after', 'fingerprint_sha256', 'status',
              'first_seen', 'last_seen', 'is_expired', 'days_until_expiry',
              'san_dns_names', 'san_ip_addresses', 'scan_error', 'protocol']
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction='ignore')
    writer.writeheader()
    for item in items:
        row = dict(item)
        # Flatten SAN lists for CSV
        row['san_dns_names'] = ', '.join(row.get('san_dns_names') or [])
        row['san_ip_addresses'] = ', '.join(row.get('san_ip_addresses') or [])
        writer.writerow(csv_dict(row))

    _audit('discovery_export', details=f"CSV export: {total} certificates")
    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename=discovered_certificates.csv'}
    )


# ==================== Bulk Operations ====================

def _dns_view(row):
    """A resolution job as the discovery routes show it: its state, progress and counters."""
    import json
    from services import jobs
    view = jobs.public_view(row)
    params = json.loads(row['params']) if row['params'] else {}
    result = view.pop('result', None) or {}
    data = result.get('data') if isinstance(result.get('data'), dict) else None
    counts = data or (json.loads(row['steps']) if row['steps'] else {})
    view.update(scope=params.get('scope'), message=result.get('message'),
                counts={k: counts.get(k, 0) for k in ('updated', 'cleared', 'failed')})
    return view


def _dns_params(data):
    """The job's parameters from the request body, or (None, the 4xx answer)."""
    from models import ScanProfile, DiscoveredCertificate
    from services.discovery import reverse_dns
    from services.jobs import discovery_dns
    profile_id, ids = data.get('profile_id'), data.get('ids')
    if profile_id is not None and ids is not None:
        return None, error_response("Give either 'profile_id' or 'ids', not both", 400)
    if profile_id is not None:
        if not isinstance(profile_id, int) or isinstance(profile_id, bool):
            return None, error_response("'profile_id' must be an integer", 400)
        if db.session.get(ScanProfile, profile_id) is None:
            return None, error_response("Profile not found", 404)
    if ids is not None:
        if (not isinstance(ids, list) or not ids or len(ids) > 10000
                or any(not isinstance(i, int) or isinstance(i, bool) for i in ids)):
            return None, error_response("'ids' must be a non-empty list of integers", 400)
        ids = sorted(set(ids))
        found = DiscoveredCertificate.query.filter(DiscoveredCertificate.id.in_(ids)).count()
        if found != len(ids):
            return None, error_response("Discovered certificate not found", 404)
    concurrency = data.get('concurrency')
    if concurrency is not None and (not isinstance(concurrency, int) or isinstance(concurrency, bool)
                                    or not 1 <= concurrency <= reverse_dns.MAX_CONCURRENCY):
        return None, error_response(
            f"'concurrency' must be an integer from 1 to {reverse_dns.MAX_CONCURRENCY}", 400)
    timeout = data.get('timeout')
    if timeout is not None and (not isinstance(timeout, (int, float)) or isinstance(timeout, bool)
                                or not reverse_dns.MIN_TIMEOUT <= timeout <= reverse_dns.MAX_TIMEOUT):
        return None, error_response(
            f"'timeout' must be from {reverse_dns.MIN_TIMEOUT} to {reverse_dns.MAX_TIMEOUT} seconds", 400)
    db.session.rollback()
    return discovery_dns.params_of(profile_id, ids, concurrency, timeout), None


@bp.route('/api/v2/discovery/bulk-resolve-dns', methods=['POST'])
@require_auth(['admin:system'])
def bulk_resolve_dns():
    """Resolve the reverse DNS names of the certificates found, as a background job: 202 with
    its state at once, 409 with the running one's state while another runs, or the 409 naming
    another kind of job (a restore) that holds the slot.

    Body (all optional): profile_id (one profile's certificates) or ids (those certificates),
    concurrency (lookups in flight, 8 by default), timeout (seconds per lookup, 2 by default).
    Without a scope: every certificate found but those in error."""
    from api.v2.system.jobs import busy_response, location, suspended_response
    from services import jobs
    from services.jobs import discovery_dns
    data, refused = optional_json_object()
    if refused:
        return refused
    params, refusal = _dns_params(data)
    if refusal is not None:
        return refusal
    try:
        job_id = jobs.start_job(discovery_dns.KIND, params=params)
    except jobs.JobsSuspended:
        return suspended_response()
    except jobs.SlotBusy as busy:
        held = busy.job
        # Another kind of job (a restore holds every slot) is named as such, never followed as this one
        if not held or held['kind'] != discovery_dns.KIND:
            return busy_response(busy)
        details = {'job': _dns_view(jobs.get_job(held['id']) or held)}
        return error_response('A reverse DNS resolution is already running: try again once it ends',
                              409, details=details)
    body, status = success_response(data={'job': _dns_view(jobs.get_job(job_id))},
                                    message='Accepted: the resolution runs in the background', status=202)
    body.headers['Location'] = location(job_id)
    return body, status


@bp.route('/api/v2/discovery/bulk-resolve-dns', methods=['GET'])
@require_auth(['admin:system'])
def bulk_resolve_dns_state():
    """The latest reverse DNS resolution, running or ended: state, progress (done of total)
    and counters (updated, cleared, failed); job null when none ever ran."""
    from services import jobs
    from services.jobs import discovery_dns
    rows = jobs.list_jobs([discovery_dns.KIND], 'active', 1) or jobs.list_jobs([discovery_dns.KIND], None, 1)
    return success_response(data={'job': _dns_view(rows[0]) if rows else None})
