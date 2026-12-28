"""
Certificate expiry helpers: expiring-certificate listing (dashboard) and the
daily certificate.expiring / certificate.expired webhook pass.

E-mail alerts themselves are sent by services.notification (the scheduled
``cert_expiry_alerts`` task), which reads the cert_expiring row saved from
Settings > Email; the former in-memory ``ExpiryAlertSettings`` was never read
by the scheduler (#324) and has been removed.
"""
import logging
from datetime import timedelta
from typing import Dict, Any, List
from models import db, Certificate
from utils.cert_status import tracked_condition
from utils.datetime_utils import utc_now, utc_isoformat
from utils.days_remaining import days_remaining as compute_days_remaining

logger = logging.getLogger(__name__)


def previous_version_facts(cert) -> Dict[str, Any]:
    """What an alert about an earlier version says: of which certificate, and replaced when."""
    if cert.version_of_id is None:
        return {}
    current = db.session.get(Certificate, cert.version_of_id)
    return {'previous_version_of': {'id': cert.version_of_id, 'name': current.descr if current else None},
            'replaced_at': utc_isoformat(cert.replaced_at)}


def get_expiring_certificates(days: int = 30, include_revoked: bool = False,
                              now=None) -> List[Dict[str, Any]]:
    """
    Get certificates expiring within specified days
    
    Args:
        days: Number of days to look ahead
        include_revoked: Include revoked certificates
        now: Reference instant (default: this host's clock)
        
    Returns:
        List of certificate info dicts
    """
    now = now or utc_now()
    cutoff = now + timedelta(days=days)
    
    query = Certificate.query.filter(
        Certificate.valid_to <= cutoff,
        Certificate.valid_to > now,
        tracked_condition(),
        # EST key generators and SCEP RAs renew by themselves
        Certificate.source.is_distinct_from('est_key_generator'),
        Certificate.source.is_distinct_from('scep_ra'),
    )
    
    if not include_revoked:
        query = query.filter(
            db.or_(Certificate.revoked == False, Certificate.revoked == None)
        )
    
    certs = query.order_by(Certificate.valid_to.asc()).all()
    
    result = []
    for cert in certs:
        days_until = compute_days_remaining(cert.valid_to, now)
        result.append({
            'id': cert.id,
            'serial_number': cert.serial_number,
            'common_name': cert.descr,  # descr is used as common name
            'subject': cert.subject,
            'valid_to': utc_isoformat(cert.valid_to),
            'days_until_expiry': days_until,
            'issuer_ca_id': cert.caref,
            'revoked': cert.revoked or False,
            **previous_version_facts(cert),
        })
    
    return result


def count_expired_between(after, until) -> int:
    """Unrevoked certificates, CAs and cross-certificates whose expiry falls in (after, until].

    Same rows as the 'expired' announcements: a cross-certificate counts only with its CA, as in expiring_alerts.
    """
    from models import CA
    from services.ca import expiry_alerts as ca_alerts
    from models.ca_cross_certificate import CACrossCertificate
    certs = Certificate.query.filter(
        Certificate.valid_to <= until, Certificate.valid_to > after,
        Certificate.revoked.isnot(True), tracked_condition()).count()
    cross = CACrossCertificate.query.join(CA, CA.id == CACrossCertificate.ca_id).filter(
        CACrossCertificate.valid_to <= until, CACrossCertificate.valid_to > after,
        CACrossCertificate.revoked.is_(False)).count()
    return certs + cross + ca_alerts.ended(after, until).count()


def _emit_ca_webhooks(crossed_after, expired_after, now):
    """ca.expiring once per threshold crossed since the last pass, whatever its time; ca.expired once."""
    from services.ca import expiry_alerts as ca_alerts
    from services.webhook_service import emit_ca_expired, emit_ca_expiring
    # Read whole before the first event: a subscriber commits
    soon = [(ca.to_dict(), compute_days_remaining(ca.valid_to, now), threshold)
            for ca, threshold in ca_alerts.crossed(crossed_after, now)]
    gone = [ca.to_dict() for ca in ca_alerts.ended(expired_after, now)]
    for ca, days_left, threshold in soon:
        emit_ca_expiring(ca, days_left=days_left, threshold_days=threshold)
    for ca in gone:
        emit_ca_expired(ca)


def _emit_expiry_webhooks(expiring=True, expired_after=None, crossed_after=None, now=None):
    """Fire certificate.expiring / certificate.expired and ca.expiring / ca.expired webhooks.

    Independent of SMTP config (webhooks must work even when email is off).
    'expiring' is a recurring reminder for the active window; 'expired' covers
    certificates whose expiry falls in (expired_after, now], the last 24h by default;
    the CA thresholds are those crossed in (crossed_after, now], the same day by default.
    Returns False when the pass failed: its window is not covered and the mark must stay.
    """
    try:
        from services.webhook_service import emit_cert_expiring, emit_cert_expired
        from models import Certificate

        now = now or utc_now()
        expired_after = expired_after or now - timedelta(days=1)
        if expiring:
            for cert in get_expiring_certificates(days=30, include_revoked=False, now=now):
                d = cert.get('days_until_expiry', 0)
                if d > 0:
                    emit_cert_expiring(cert, days_left=d, ca_refid=cert.get('issuer_ca_id'))

        just_expired = Certificate.query.filter(
            Certificate.valid_to <= now,
            Certificate.valid_to > expired_after,
            Certificate.revoked.isnot(True),
            tracked_condition(),
        ).all()
        for cert in just_expired:
            emit_cert_expired({**cert.to_dict(), **previous_version_facts(cert)}, ca_refid=cert.caref)

        from services.ca.cross_certs import expiring_alerts
        soon, gone = expiring_alerts(days=30, now=now, expired_after=expired_after)
        if expiring:
            for ca_refid, payload in soon:
                emit_cert_expiring(payload, days_left=payload['days_until_expiry'], ca_refid=ca_refid)
        for ca_refid, payload in gone:
            emit_cert_expired(payload, ca_refid=ca_refid)
        _emit_ca_webhooks(crossed_after or now - timedelta(days=1), expired_after, now)
    except Exception as e:
        logger.error(f"Expiry webhook pass failed: {e}")
        return False
    return True
