"""Data formatting helpers and report data collection for UCM PDF reports."""
import os
import logging
from datetime import timedelta
from collections import Counter

from sqlalchemy import case, distinct, func, or_, select
from sqlalchemy.orm import defer

from models import db, Certificate, CA, AuditLog
from services.compliance_service import calculate_compliance_score
from services.compliance_sql import grade_of, lifetime_days
from services.dashboard_aggregates import SCORE_PARTS, score_parts, utc_day
from services.reporting.stored_facts import PemRow, stored_key_type
from utils.cert_status import awaits_certificate, current_condition, holds_certificate
from utils.cooperative import give_turn
from utils.datetime_utils import utc_isoformat, utc_now
from utils.days_remaining import days_remaining

logger = logging.getLogger(__name__)

# UCM brand colors (RGB tuples)
C = {
    'primary': (59, 130, 246),
    'primary_dark': (37, 99, 235),
    'success': (34, 197, 94),
    'warning': (234, 179, 8),
    'danger': (239, 68, 68),
    'dark': (15, 23, 42),
    'slate700': (51, 65, 85),
    'slate600': (71, 85, 105),
    'slate500': (100, 116, 139),
    'slate400': (148, 163, 184),
    'slate200': (226, 232, 240),
    'slate100': (241, 245, 249),
    'white': (255, 255, 255),
    'grade_a': (34, 197, 94),
    'grade_b': (59, 130, 246),
    'grade_c': (234, 179, 8),
    'grade_d': (249, 115, 22),
    'grade_f': (239, 68, 68),
    'accent_teal': (20, 184, 166),
}


def score_to_grade(score):
    """Convert a numeric compliance score to a letter grade."""
    if score >= 95:
        return 'A+'
    if score >= 85:
        return 'A'
    if score >= 70:
        return 'B'
    if score >= 55:
        return 'C'
    if score >= 40:
        return 'D'
    return 'F'


def _status(now):
    """'revoked', 'expired', 'expiring' (less than 31 days left) or 'valid' (no date included)."""
    return case((Certificate.revoked.is_(True), 'revoked'), (Certificate.valid_to < now, 'expired'),
                (Certificate.valid_to < now + timedelta(days=31), 'expiring'), else_='valid')


def _inventory(now, dialect, conditions):
    """Counters by status, algorithm, source and lifetime, groups taken in order of first id."""
    columns = (_status(now).label('status'),
               func.coalesce(func.nullif(Certificate.source, ''), 'manual').label('source'),
               Certificate.key_algo.label('key_algo'), lifetime_days(dialect).label('days'))
    rows = select(*columns, Certificate.id.label('id')).where(*conditions).subquery()
    keys = (rows.c.status, rows.c.source, rows.c.key_algo, rows.c.days)
    status, algos, sources, lifetimes, spellings = Counter(), Counter(), Counter(), [], set()
    for row in db.session.execute(select(*keys, func.count()).group_by(*keys)
                                  .order_by(func.min(rows.c.id))).all():
        state, source, key_algo, days, n = row
        status[state] += n
        sources[source] += n
        spellings.add(key_algo)
        if key_algo:
            algos[key_algo.upper()] += n
        if days is not None:
            lifetimes += [int(days)] * n
    lifetimes.sort()
    return status, algos, sources, lifetimes, spellings


def _expiring(now, conditions):
    """``(how many expire within 30 days, within 7 days, the first twenty of the 30)``."""
    due = (*conditions, Certificate.revoked.isnot(True), Certificate.valid_to > now,
           Certificate.valid_to <= now + timedelta(days=30))
    within_30, within_7 = db.session.execute(select(
        func.count(), func.count(case((Certificate.valid_to <= now + timedelta(days=7), 1)))
    ).where(*due)).one()
    first = db.session.execute(select(
        Certificate.id, Certificate.descr, Certificate.subject_cn, Certificate.issuer, Certificate.key_algo,
        Certificate.valid_to).where(*due).order_by(Certificate.valid_to, Certificate.id).limit(20)).all()
    return within_30, within_7, first


def _python_score(row, now):
    """calculate_compliance_score for a row only its PEM can describe."""
    cert = PemRow(row)
    facts = cert.key_facts
    status = 'revoked' if cert.revoked else 'expired' if cert.valid_to and cert.valid_to < now else 'valid'
    return calculate_compliance_score({
        'key_type': facts['key_type'], 'key_algorithm': facts['key_algorithm'], 'key_size': facts['key_size'],
        'key_algo': cert.key_algo, 'signature_algorithm': cert.signature_algorithm, 'status': status,
        'days_remaining': days_remaining(cert.valid_to, now), 'cert_type': cert.cert_type,
        'valid_from': utc_isoformat(cert.valid_from), 'valid_to': utc_isoformat(cert.valid_to),
        'san_dns': cert.san_dns, 'san_ip': cert.san_ip, 'san_email': cert.san_email,
        'san_combined': ', '.join(cert.san_entries)})


def _scores(now, conditions, spellings):
    """``(certificates, sum of scores, per-grade counts, per-category totals)``: counted in SQL,
    except the rows whose columns do not describe them (a request without certificate, a key they
    do not spell, an unreadable certificate), scored in Python a slice at a time."""
    odd = [s for s in spellings if s is not None and stored_key_type(s) is None]
    described = (holds_certificate(), Certificate.key_algo.isnot(None), Certificate.key_algo.notin_(odd))
    total = score_sum = scored = 0
    grades, parts_sum = Counter(), [0] * len(SCORE_PARTS)

    def add(parts, n):
        nonlocal total, score_sum, scored
        score = sum(parts)
        total += n
        scored += n
        score_sum += score * n
        grades[grade_of(score)] += n
        for i, points in enumerate(parts):
            parts_sum[i] += points * n

    for parts, n, _ in score_parts(db.session, now, (*conditions, *described), {}):
        add(parts, n)
    give_turn()

    rest = or_(awaits_certificate(), Certificate.key_algo.is_(None), Certificate.key_algo.in_(odd))
    ids = db.session.scalars(select(Certificate.id).where(*conditions, rest).order_by(Certificate.id)).all()
    columns = [getattr(Certificate, name) for name in (
        'id', 'crt', 'csr', 'key_algo', 'cert_type', 'valid_from', 'valid_to', 'revoked', 'san_dns', 'san_ip',
        'san_email', 'san_uri', 'san_upn')]
    for start in range(0, len(ids), 200):
        for row in db.session.execute(select(*columns).where(Certificate.id.in_(ids[start:start + 200]))).all():
            try:
                result = _python_score(row, now)
                add([result['breakdown'][name]['score'] for name, _ in SCORE_PARTS], 1)
            except Exception:
                logger.warning('Compliance score of certificate %s failed', row.id, exc_info=True)
                total += 1
                grades['F'] += 1
            give_turn()

    categories = {name: {'total': parts_sum[i], 'max': maximum * scored, 'count': scored}
                  for i, (name, maximum) in enumerate(SCORE_PARTS)} if scored else {}
    return total, score_sum, grades, categories


def _audit(now, dialect):
    """The audit figures of the last 30 days."""
    recent = AuditLog.timestamp >= now - timedelta(days=30)
    actions = Counter({action: n for action, n in db.session.execute(
        select(AuditLog.action, func.count()).where(recent).group_by(AuditLog.action)
        .order_by(func.min(AuditLog.id))).all()})
    give_turn()
    day = utc_day(AuditLog.timestamp)
    daily = {str(d): n for d, n in db.session.execute(select(day, func.count()).where(recent).group_by(day)).all()}
    give_turn()
    users = db.session.execute(select(func.count(distinct(func.nullif(AuditLog.username, '')))).where(recent)).scalar()
    return actions, daily, users


def collect_report_data(where=(), ca_where=()):
    """Collect and aggregate all data needed for report generation; *where* and *ca_where*
    (conditions on Certificate and on CA) keep the caller's scope (#464).

    Counted in the database: no certificate nor audit entry is loaded to be counted."""
    now = utc_now()
    dialect = db.session.get_bind().dialect.name
    conditions = (current_condition(), *where)

    status_counts, algo_counts, source_counts, lifetimes, spellings = _inventory(now, dialect, conditions)
    give_turn()
    expiring_30, expiring_7, first_expiring = _expiring(now, conditions)
    give_turn()
    total_certs, score_sum, grade_counts, category_scores = _scores(now, conditions, spellings)
    give_turn()

    # CAs: a handful of rows, their private keys left unread
    all_cas = CA.query.options(defer(CA.prv, raiseload=True)).filter(*ca_where).all()
    roots = 0
    for ca in all_cas:
        roots += ca.is_root
        give_turn()

    avg_score = round(score_sum / total_certs) if total_certs else 0
    avg_grade = score_to_grade(avg_score)
    action_counts, daily_activity, unique_users = _audit(now, dialect)
    failed_logins = action_counts['login_failed']
    give_turn()

    # Discovery scan info
    last_scan = None
    try:
        from models import DiscoveryHistory
        scan = DiscoveryHistory.query.order_by(DiscoveryHistory.id.desc()).first()
        if scan:
            last_scan = {
                'date': scan.started_at if hasattr(scan, 'started_at') else None,
                'hosts': getattr(scan, 'hosts_scanned', None),
                'certs_found': getattr(scan, 'certificates_found', None),
            }
    except Exception:
        pass

    # Risk assessment
    risk_score = 0
    risk_items = []
    if expiring_7 > 0:
        risk_score += 30
        risk_items.append(('CRITICAL', '%d cert(s) expire within 7 days' % expiring_7))
    if expiring_30 > 3:
        risk_score += 15
        risk_items.append(('HIGH', '%d cert(s) expire within 30 days' % expiring_30))
    elif expiring_30 > 0:
        risk_score += 5
        risk_items.append(('MEDIUM', '%d cert(s) expire within 30 days' % expiring_30))
    if status_counts['expired'] > 0:
        risk_score += 20
        risk_items.append(('HIGH', '%d expired cert(s) still in inventory' % status_counts['expired']))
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

    if risk_score >= 40:
        risk_level = 'HIGH'
    elif risk_score >= 15:
        risk_level = 'MEDIUM'
    else:
        risk_level = 'LOW'

    # Version
    version = 'N/A'
    try:
        for p in ['/opt/ucm/VERSION',
                  os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'VERSION')]:
            if os.path.exists(p):
                with open(p, 'r') as f:
                    version = f.read().strip()
                break
    except Exception:
        pass

    return {
        'generated_at': now,
        'version': version,
        'total_certs': total_certs,
        'active_certs': status_counts['valid'],
        'expired_certs': status_counts['expired'],
        'expiring_30': first_expiring,
        'expiring_30_count': expiring_30,
        'expiring_7_count': expiring_7,
        'revoked_certs': status_counts['revoked'],
        'status_counts': dict(status_counts),
        'algo_counts': dict(algo_counts),
        'source_counts': dict(source_counts),
        'lifetime_days': lifetimes,
        'total_cas': len(all_cas),
        'root_cas': roots,
        'intermediate_cas': len(all_cas) - roots,
        'ca_list': all_cas,
        'avg_score': avg_score,
        'avg_grade': avg_grade,
        'grade_counts': dict(grade_counts),
        'category_scores': category_scores,
        'action_counts': dict(action_counts),
        'daily_activity': daily_activity,
        'failed_logins': failed_logins,
        'unique_users': unique_users,
        'total_audit_events': sum(action_counts.values()),
        'risk_level': risk_level,
        'risk_score': risk_score,
        'risk_items': risk_items,
        'last_scan': last_scan,
    }
