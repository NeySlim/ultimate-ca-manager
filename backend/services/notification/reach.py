"""Whether the alerts someone switched on reach someone: read from the settings and the send log."""
from sqlalchemy import func, select

from models import SystemConfig, db
from models.email_notification import NotificationConfig, NotificationLog, SMTPConfig
from ._constants import CERT_EXPIRING
from .expiry_rule import addresses

NO_RECIPIENT, NO_SERVER, REFUSED = 'no_recipient', 'no_server', 'refused'


def _told():
    """``(addresses the switched-on alerts write to, whether one of them has nobody to tell)``."""
    rows = {row.type: addresses(row.recipients) for row in NotificationConfig.query.filter(
        NotificationConfig.enabled.is_(True))}
    keys = {row.key: row.value for row in SystemConfig.query.filter(SystemConfig.key.in_((
        'auto_renewal_enabled', 'auto_renewal_notify_on_failure', 'auto_renewal_notify_emails')))}
    told = {address for own in rows.values() for address in own}
    expiry = rows.get(CERT_EXPIRING)
    nobody = expiry == []
    if keys.get('auto_renewal_enabled') == 'true' and keys.get('auto_renewal_notify_on_failure') != 'false':
        own = addresses(keys.get('auto_renewal_notify_emails'))
        told.update(own)
    return sorted(told), nobody


def alert_problem():
    """Why the alerts reach nobody, or not everybody: ``{reason, critical, addresses, error, at}``; None
    when they do, or when no alert is on."""
    told, nobody = _told()
    if nobody:
        return {'reason': NO_RECIPIENT, 'critical': False, 'addresses': [], 'error': None, 'at': None}
    if not told:
        return None
    smtp = SMTPConfig.query.first()
    if smtp is None or smtp.delivery_state != 'ready':
        return {'reason': NO_SERVER, 'critical': False, 'addresses': told, 'error': None, 'at': None}
    return _refused(told)


def _refused(told):
    """The addresses whose last mail failed. A failure of the whole relay ends with any later mail
    that left; the refusal of an address only with a mail that reached it."""
    from services.email_service import ADDRESS_REFUSED
    last = select(func.max(NotificationLog.id)).where(
        NotificationLog.recipient.in_(told)).group_by(NotificationLog.recipient)
    failed = [row for row in db.session.execute(select(
        NotificationLog.id, NotificationLog.recipient, NotificationLog.error_message, NotificationLog.sent_at,
        NotificationLog.status).where(NotificationLog.id.in_(last)).order_by(NotificationLog.id)).all()
        if row.status == 'failed']
    if not failed:
        return None
    left = db.session.execute(select(func.max(NotificationLog.id)).where(NotificationLog.status == 'sent')).scalar() or 0
    failed = [row for row in failed if row.id > left or (row.error_message or '').startswith(ADDRESS_REFUSED)]
    if not failed:
        return None
    return {'reason': REFUSED, 'critical': len(failed) == len(told), 'addresses': [r.recipient for r in failed],
            'error': failed[-1].error_message, 'at': failed[-1].sent_at}
