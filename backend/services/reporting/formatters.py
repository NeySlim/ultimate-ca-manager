"""Data formatting helpers and report data collection for UCM PDF reports."""
import os
import logging
from datetime import timedelta
from collections import Counter, namedtuple
from types import SimpleNamespace

from sqlalchemy import String, and_, case, cast, func, literal, null, or_, select, union_all
from sqlalchemy.orm import defer

from models import db, Certificate, CA, AuditLog
from services.compliance_service import calculate_compliance_score
from services.compliance_sql import grade_of, lifetime_days
from services.dashboard_aggregates import SCORE_PARTS, score_parts, utc_day
from services.reporting.stored_facts import PemRow, columns_say, stored_key_type
from utils.cert_status import current_condition, holds_certificate
from utils.cooperative import give_turn
from utils.export_slices import one_database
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


# What a row's own columns do not say is read from its PEM, these columns only
_ODD_COLUMNS = ('crt', 'csr', 'key_algo', 'cert_type', 'valid_from', 'valid_to', 'revoked', 'san_dns', 'san_ip',
                'san_email', 'san_uri', 'san_upn')
_LISTED_COLUMNS = ('descr', 'subject_cn', 'issuer', 'key_algo', 'valid_to')
_Listed = namedtuple('_Listed', ('id', *_LISTED_COLUMNS))


# Ids of one statement: a row gives all its figures at once, so they agree whatever changes between two
SLICE = 2000


def _id_ranges():
    last = 0
    while True:
        upper = db.session.scalar(select(Certificate.id).where(Certificate.id > last)
                                  .order_by(Certificate.id).offset(SLICE - 1).limit(1))
        if upper is None:
            yield (Certificate.id > last,)
            return
        yield (Certificate.id > last, Certificate.id <= upper)
        last = upper


def _certificate_groups(now, dialect, conditions, known):
    """The groups of ``score_parts``, split by status, source, algorithm, lifetime and expiry,
    each row only its PEM can describe and each of the twenty first to expire being a group of
    its own."""
    sized = [s for s in known if columns_say(stored_key_type(s), 1, None)]
    hashed = [s for s in known if columns_say(stored_key_type(s), None, 'sha256')]
    # columns_say, in SQL
    described = and_(holds_certificate(), or_(
        and_(Certificate.key_algo.in_(sized), Certificate.key_bits.isnot(None)),
        and_(Certificate.key_algo.in_(hashed), Certificate.sig_hash.isnot(None))))
    due = (Certificate.revoked.isnot(True), Certificate.valid_to > now,
           Certificate.valid_to <= now + timedelta(days=30))
    listed = Certificate.id.in_(select(Certificate.id).where(*conditions, *due)
                                .order_by(Certificate.valid_to, Certificate.id).limit(20).correlate(None))
    odd = case((described, 0), else_=1) == 1
    extra = {'status': _status(now), 'source': func.coalesce(func.nullif(Certificate.source, ''), 'manual'),
             'spelling': Certificate.key_algo, 'days': lifetime_days(dialect),
             'due_30': case((and_(*due), 1), else_=0),
             'due_7': case((and_(*due, Certificate.valid_to <= now + timedelta(days=7)), 1), else_=0),
             'listed_id': case((listed, Certificate.id)), 'odd_id': case((odd, Certificate.id))}
    extra.update({f'listed_{name}': case((listed, getattr(Certificate, name))) for name in _LISTED_COLUMNS})
    extra.update({f'odd_{name}': case((odd, getattr(Certificate, name))) for name in _ODD_COLUMNS})
    return score_parts(db.session, now, conditions, {}, extra)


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


def _certificate_figures(now, dialect, conditions):
    """The counters, scores and expiries of the certificates in *conditions*."""
    status, algos, sources, grades = Counter(), Counter(), Counter(), Counter()
    lifetimes, first_expiring = [], []
    total = score_sum = scored = within_30 = within_7 = 0
    parts_sum = [0] * len(SCORE_PARTS)
    spellings = db.session.scalars(select(Certificate.key_algo).where(*conditions).distinct()).all()
    known = [s for s in spellings if stored_key_type(s) is not None]
    for bounds in _id_ranges():
        for parts, n, _, values in _certificate_groups(now, dialect, (*conditions, *bounds), known):
            total += n
            status[values['status']] += n
            sources[values['source']] += n
            if values['spelling']:
                algos[values['spelling'].upper()] += n
            if values['days'] is not None:
                lifetimes += [int(values['days'])] * n
            within_30 += n * values['due_30']
            within_7 += n * values['due_7']
            if values['listed_id'] is not None:
                first_expiring.append(_Listed(values['listed_id'], *[values[f'listed_{c}'] for c in _LISTED_COLUMNS]))
            if values['odd_id'] is not None:
                row = SimpleNamespace(**{c: values[f'odd_{c}'] for c in _ODD_COLUMNS})
                try:
                    breakdown = _python_score(row, now)['breakdown']
                    parts = [breakdown[name]['score'] for name, _ in SCORE_PARTS]
                except Exception:
                    logger.warning('Compliance score of certificate %s failed', values['odd_id'], exc_info=True)
                    grades['F'] += 1
                    continue
                finally:
                    give_turn()
            score = sum(parts)
            scored += n
            score_sum += score * n
            grades[grade_of(score)] += n
            for i, points in enumerate(parts):
                parts_sum[i] += points * n
        give_turn()
    lifetimes.sort()
    first_expiring.sort(key=lambda c: (c.valid_to, c.id))
    del first_expiring[20:]  # each range listed its own first twenty
    categories = {name: {'total': parts_sum[i], 'max': maximum * scored, 'count': scored}
                  for i, (name, maximum) in enumerate(SCORE_PARTS)} if scored else {}
    return {'total': total, 'score_sum': score_sum, 'status': status, 'algos': algos, 'sources': sources,
            'grades': grades, 'categories': categories, 'lifetimes': lifetimes,
            'within_30': within_30, 'within_7': within_7, 'first_expiring': first_expiring}


def _audit(now, dialect):
    """The audit figures of the last 30 days, from one statement so that they agree: the entries
    by action and day, then the users, whose number does not multiply the rows of the first."""
    recent = AuditLog.timestamp >= now - timedelta(days=30)
    day = cast(utc_day(AuditLog.timestamp), String)
    by_day = select(literal(0).label('part'), AuditLog.action.label('name'), day.label('day'),
                    func.count().label('n'), func.min(AuditLog.id).label('first_id')
                    ).where(recent).group_by(AuditLog.action, day)
    by_user = select(literal(1), AuditLog.username, cast(null(), String), func.count(), func.min(AuditLog.id)
                     ).where(recent, AuditLog.username != '').group_by(AuditLog.username)
    actions, daily, users = Counter(), Counter(), 0
    for part, name, on, n, _ in db.session.execute(union_all(by_day, by_user).order_by('first_id')).all():
        if part:
            users += 1
        else:
            actions[name] += n
            daily[on] += n
    return actions, dict(daily), users


def collect_report_data(where=(), ca_where=()):
    """``_collect`` over one database: a restore in between is no report."""
    with one_database():
        return _collect(where, ca_where)


def _collect(where, ca_where):
    """Collect and aggregate all data needed for report generation; *where* and *ca_where*
    (conditions on Certificate and on CA) keep the caller's scope (#464).

    Counted in the database: no certificate nor audit entry is loaded to be counted."""
    now = utc_now()
    dialect = db.session.get_bind().dialect.name
    conditions = (current_condition(), *where)

    figures = _certificate_figures(now, dialect, conditions)
    status_counts, total_certs, score_sum = figures['status'], figures['total'], figures['score_sum']
    expiring_30, expiring_7 = figures['within_30'], figures['within_7']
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
        'expiring_30': figures['first_expiring'],
        'expiring_30_count': expiring_30,
        'expiring_7_count': expiring_7,
        'revoked_certs': status_counts['revoked'],
        'status_counts': dict(status_counts),
        'algo_counts': dict(figures['algos']),
        'source_counts': dict(figures['sources']),
        'lifetime_days': figures['lifetimes'],
        'total_cas': len(all_cas),
        'root_cas': roots,
        'intermediate_cas': len(all_cas) - roots,
        'ca_list': all_cas,
        'avg_score': avg_score,
        'avg_grade': avg_grade,
        'grade_counts': dict(figures['grades']),
        'category_scores': figures['categories'],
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
