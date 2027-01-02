"""The report code as it was before it stopped loading whole tables: the oracle of
tests/test_report_same_results.py. Copied, not maintained."""
import csv
import io
import json
from collections import Counter
from datetime import datetime, timedelta

from sqlalchemy import func

from models import CA, AuditLog, Certificate, db
from services.compliance_service import calculate_compliance_score
from utils.cert_status import current_condition
from utils.csv_cells import csv_dict
from utils.days_remaining import days_remaining
from utils.validity import is_no_expiry

utc_now = None  # frozen by the test


def cert_status(cert, now):
    if cert.revoked:
        return 'revoked'
    if cert.valid_to:
        if cert.valid_to < now:
            return 'expired'
        if (cert.valid_to - now).days <= 30:
            return 'expiring'
    return 'valid'


def score_to_grade(score):
    for threshold, grade in ((95, 'A+'), (85, 'A'), (70, 'B'), (55, 'C'), (40, 'D')):
        if score >= threshold:
            return grade
    return 'F'


def collect_report_data(where=(), ca_where=()):
    now = utc_now()
    all_certs = Certificate.query.filter(current_condition(), *where).all()
    active, expired, expiring_30, expiring_7, revoked = [], [], [], [], []
    status_counts, algo_counts, source_counts, grade_counts = Counter(), Counter(), Counter(), Counter()
    lifetime_days, compliance_scores, compliance_breakdowns = [], [], []
    for cert in all_certs:
        status = cert_status(cert, now)
        status_counts[status] += 1
        if cert.key_algo:
            algo_counts[cert.key_algo.upper()] += 1
        source_counts[cert.source or 'manual'] += 1
        if cert.valid_from and cert.valid_to:
            lt = (cert.valid_to - cert.valid_from).days
            if lt > 0:
                lifetime_days.append(lt)
        if status == 'valid':
            active.append(cert)
        elif status == 'expired':
            expired.append(cert)
        elif status == 'revoked':
            revoked.append(cert)
        if cert.valid_to and not cert.revoked:
            days_left = days_remaining(cert.valid_to, now)
            if days_left is not None and 0 < days_left <= 30:
                expiring_30.append(cert)
            if days_left is not None and 0 < days_left <= 7:
                expiring_7.append(cert)
        try:
            cd = cert.to_dict() if hasattr(cert, 'to_dict') else cert
            sd = calculate_compliance_score(cd)
            compliance_scores.append(sd['score'])
            compliance_breakdowns.append(sd.get('breakdown', {}))
            grade_counts[sd['grade']] += 1
        except Exception:
            grade_counts['F'] += 1
            compliance_scores.append(0)
    all_cas = CA.query.filter(*ca_where).all()
    root_cas = [ca for ca in all_cas if ca.is_root]
    intermediate_cas = [ca for ca in all_cas if not ca.is_root]
    category_scores = {}
    for bd in compliance_breakdowns:
        for cat, info in bd.items():
            if isinstance(info, dict) and 'score' in info and 'max' in info:
                entry = category_scores.setdefault(cat, {'total': 0, 'max': 0, 'count': 0})
                entry['total'] += info['score']
                entry['max'] += info['max']
                entry['count'] += 1
    avg_score = round(sum(compliance_scores) / len(compliance_scores)) if compliance_scores else 0
    avg_grade = score_to_grade(avg_score)
    thirty_days_ago = now - timedelta(days=30)
    recent_logs = AuditLog.query.filter(AuditLog.timestamp >= thirty_days_ago).all()
    action_counts, daily_activity, failed_logins, unique_users = Counter(), Counter(), 0, set()
    for log in recent_logs:
        action_counts[log.action] += 1
        if log.timestamp:
            daily_activity[log.timestamp.strftime('%Y-%m-%d')] += 1
        if log.action == 'login_failed':
            failed_logins += 1
        if log.username:
            unique_users.add(log.username)
    last_scan = None
    try:
        from models import DiscoveryHistory
        scan = DiscoveryHistory.query.order_by(DiscoveryHistory.id.desc()).first()
        if scan:
            last_scan = {'date': scan.started_at if hasattr(scan, 'started_at') else None,
                         'hosts': getattr(scan, 'hosts_scanned', None),
                         'certs_found': getattr(scan, 'certificates_found', None)}
    except Exception:
        pass
    risk_score, risk_items = 0, []
    if len(expiring_7) > 0:
        risk_score += 30
        risk_items.append(('CRITICAL', '%d cert(s) expire within 7 days' % len(expiring_7)))
    if len(expiring_30) > 3:
        risk_score += 15
        risk_items.append(('HIGH', '%d cert(s) expire within 30 days' % len(expiring_30)))
    elif len(expiring_30) > 0:
        risk_score += 5
        risk_items.append(('MEDIUM', '%d cert(s) expire within 30 days' % len(expiring_30)))
    if len(expired) > 0:
        risk_score += 20
        risk_items.append(('HIGH', '%d expired cert(s) still in inventory' % len(expired)))
    if avg_score < 50:
        risk_score += 25
        risk_items.append(('HIGH', 'Low compliance score (%d/100)' % avg_score))
    elif avg_score < 70:
        risk_score += 10
        risk_items.append(('MEDIUM', 'Moderate compliance (%d/100)' % avg_score))
    if failed_logins > 20:
        risk_score += 15
        risk_items.append(('HIGH', '%d failed logins in 30 days' % failed_logins))
    elif failed_logins > 5:
        risk_score += 5
        risk_items.append(('LOW', '%d failed logins in 30 days' % failed_logins))
    risk_level = 'HIGH' if risk_score >= 40 else 'MEDIUM' if risk_score >= 15 else 'LOW'
    return {
        'generated_at': now, 'total_certs': len(all_certs), 'active_certs': len(active),
        'expired_certs': len(expired), 'expiring_30': expiring_30, 'expiring_7': expiring_7,
        'revoked_certs': len(revoked), 'status_counts': dict(status_counts), 'algo_counts': dict(algo_counts),
        'source_counts': dict(source_counts), 'lifetime_days': lifetime_days, 'total_cas': len(all_cas),
        'root_cas': len(root_cas), 'intermediate_cas': len(intermediate_cas), 'ca_list': all_cas,
        'avg_score': avg_score, 'avg_grade': avg_grade, 'grade_counts': dict(grade_counts),
        'category_scores': category_scores, 'action_counts': dict(action_counts),
        'daily_activity': dict(daily_activity), 'failed_logins': failed_logins,
        'unique_users': len(unique_users), 'total_audit_events': len(recent_logs), 'all_certs': all_certs,
        'risk_level': risk_level, 'risk_score': risk_score, 'risk_items': risk_items, 'last_scan': last_scan,
    }


def _status(cert):
    if cert.revoked:
        return 'revoked'
    if cert.valid_to:
        now = utc_now()
        if cert.valid_to < now:
            return 'expired'
        if cert.valid_to < now + timedelta(days=30):
            return 'expiring'
    return 'valid'


def _inventory(params, where, ca_where):
    items, stats = [], {'total': 0, 'valid': 0, 'expired': 0, 'revoked': 0, 'expiring': 0}
    for cert in Certificate.query.filter(current_condition(), *where).all():
        status = _status(cert)
        stats['total'] += 1
        stats[status] += 1
        items.append({'id': cert.id, 'common_name': cert.common_name, 'serial_number': cert.serial_number,
                      'status': status, 'issuer': cert.issuer, 'valid_from': cert.valid_from,
                      'valid_to': cert.valid_to, 'key_type': cert.key_type, 'source': cert.source,
                      'created_at': cert.created_at})
    return {'items': items, 'columns': ['id', 'common_name', 'serial_number', 'status', 'issuer',
                                        'valid_from', 'valid_to', 'key_type', 'source'], 'summary': stats}


def _expiring(params, where, ca_where):
    days = params.get('days', 30)
    now = utc_now()
    certs = Certificate.query.filter(
        Certificate.valid_to != None, Certificate.valid_to <= now + timedelta(days=days),  # noqa: E711
        Certificate.valid_to > now, Certificate.revoked == False,  # noqa: E712
        current_condition(), *where).order_by(Certificate.valid_to).all()
    items = [{'id': c.id, 'common_name': c.common_name, 'serial_number': c.serial_number, 'issuer': c.issuer,
              'valid_to': c.valid_to, 'days_remaining': days_remaining(c.valid_to, now), 'source': c.source}
             for c in certs]
    return {'items': items, 'columns': ['id', 'common_name', 'serial_number', 'issuer', 'valid_to',
                                        'days_remaining', 'source'],
            'summary': {'total_expiring': len(items), 'threshold_days': days}}


def _revoked(params, where, ca_where):
    days = min(max(int(params.get('days', 30)), 1), 3650)
    query = Certificate.query.filter(
        Certificate.revoked == True, Certificate.revoked_at != None,  # noqa: E711,E712
        Certificate.revoked_at >= utc_now() - timedelta(days=days), *where)
    reason = params.get('reason')
    if reason:
        query = query.filter(Certificate.revoke_reason == str(reason)[:100])
    items, by_reason = [], {}
    for cert in query.order_by(Certificate.revoked_at.desc()).all():
        cert_reason = cert.revoke_reason or 'unspecified'
        by_reason[cert_reason] = by_reason.get(cert_reason, 0) + 1
        items.append({'id': cert.id, 'common_name': cert.common_name, 'serial_number': cert.serial_number,
                      'issuer': cert.issuer, 'revoked_at': cert.revoked_at, 'revoke_reason': cert_reason,
                      'valid_to': cert.valid_to, 'source': cert.source})
    return {'items': items, 'columns': ['id', 'common_name', 'serial_number', 'issuer', 'revoked_at',
                                        'revoke_reason', 'valid_to', 'source'],
            'summary': {'total_revoked': len(items), 'period_days': days, 'by_reason': by_reason}}


def _hierarchy(params, where, ca_where):
    cas = CA.query.filter(*ca_where).all()
    items, stats = [], {'total': 0, 'root': 0, 'intermediate': 0}
    counts = dict(db.session.query(Certificate.caref, func.count(Certificate.id))
                  .filter(current_condition(), *where).group_by(Certificate.caref).all())
    for ca in cas:
        stats['total'] += 1
        stats['root' if ca.is_root else 'intermediate'] += 1
        items.append({'id': ca.id, 'refid': ca.refid, 'common_name': ca.common_name, 'parent_refid': ca.caref,
                      'is_root': ca.is_root, 'valid_from': ca.valid_from, 'valid_to': ca.valid_to,
                      'key_type': ca.key_type, 'issued_certificates': counts.get(ca.refid, 0),
                      'cdp_url': ca.get_primary_cdp_url(), 'cdp_urls': ca.get_cdp_urls(),
                      'ocsp_urls': ca.get_ocsp_urls(), 'cps_uri': ca.cps_uri if ca.cps_enabled else None})
    return {'items': items, 'columns': ['id', 'refid', 'common_name', 'parent_refid', 'is_root', 'valid_from',
                                        'valid_to', 'key_type', 'issued_certificates'], 'summary': stats}


def _audit(params, where, ca_where):
    from services.report_service import ReportService
    return ReportService._generate_audit_summary(params)


def _compliance(params, where, ca_where):
    now = utc_now()
    total_active = Certificate.query.filter(
        Certificate.revoked == False, Certificate.valid_to > now, current_condition(), *where).count()  # noqa: E712
    expired_cas = CA.query.filter(CA.valid_to < now, *ca_where).count()
    expiring_soon = Certificate.query.filter(
        Certificate.valid_to != None, Certificate.valid_to <= now + timedelta(days=30),  # noqa: E711
        Certificate.valid_to > now, Certificate.revoked == False, current_condition(), *where).count()  # noqa: E712
    items = [
        {'check': 'Active Certificates', 'status': 'pass', 'count': total_active, 'severity': 'none'},
        {'check': 'Expired CAs', 'status': 'pass' if expired_cas == 0 else 'fail', 'count': expired_cas,
         'severity': 'high' if expired_cas > 0 else 'none'},
        {'check': 'Certificates Expiring <30 Days', 'status': 'warning' if expiring_soon > 0 else 'pass',
         'count': expiring_soon, 'severity': 'medium' if expiring_soon > 0 else 'none'},
    ]
    failed = sum(1 for i in items if i['status'] == 'fail')
    warnings = sum(1 for i in items if i['status'] == 'warning')
    overall = 'critical' if failed else 'warning' if warnings else 'healthy'
    return {'items': items, 'columns': ['check', 'status', 'count', 'severity'],
            'summary': {'overall_score': overall, 'total_checks': len(items),
                        'passed': len(items) - failed - warnings, 'warnings': warnings, 'failed': failed}}


def _to_csv(items, columns):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=columns, extrasaction='ignore')
    writer.writeheader()
    for item in items:
        flat = {}
        for col in columns:
            val = item.get(col, '')
            if isinstance(val, (dict, list)):
                val = json.dumps(val)
            elif isinstance(val, datetime) and is_no_expiry(val):
                val = 'No expiry'
            flat[col] = val
        writer.writerow(csv_dict(flat))
    return output.getvalue()


GENERATORS = {'certificate_inventory': _inventory, 'expiring_certificates': _expiring,
              'revoked_certificates': _revoked, 'ca_hierarchy': _hierarchy, 'audit_summary': _audit,
              'compliance_status': _compliance}


def content(report_type, params, where=(), ca_where=()):
    """``(content, summary)`` of one report in ``params['format']``."""
    data = GENERATORS[report_type](params, where, ca_where)
    if params['format'] == 'csv':
        return _to_csv(data['items'], data['columns']), data['summary']
    return json.dumps(data, indent=2, default=str), data['summary']
