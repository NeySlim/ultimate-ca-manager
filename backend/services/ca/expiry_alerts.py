"""When the end of a CA is told, by e-mail and by webhook: at the thresholds of the ca_expiring row.

A revoked CA is left out: its end changes nothing any more. A trust anchor without a key and an
offline CA are told like the others: what they signed stops being trusted with them.
"""
from datetime import timedelta

from sqlalchemy import or_

from models import CA
from models.email_notification import NotificationConfig, NotificationLog
from utils.days_remaining import days_remaining

KIND = 'ca_expiring'


def alert_days() -> list:
    """The thresholds in days, largest first; [] when the CA alerts are off."""
    row = NotificationConfig.query.filter_by(type=KIND).first()
    if row is None:
        return list(NotificationConfig.CA_ALERT_DAYS)
    return row.get_alert_days() if row.enabled else []


def _held(*conditions):
    return CA.query.filter(CA.crt.isnot(None), CA.crt != '', or_(CA.revoked.is_(False), CA.revoked.is_(None)),
                           *conditions).order_by(CA.valid_to, CA.id)


def _own_days(ca, days) -> list:
    """The thresholds shorter than the lifetime of *ca*: a 90-day CA is not told on its first day."""
    if ca.valid_from is None:
        return list(days)
    return [d for d in days if d < (ca.valid_to - ca.valid_from).days]


def due(recipients, now) -> list:
    """``{ca, days_remaining, threshold_days, recipients}`` of each CA whose tightest passed threshold
    is still owed to an address, the first to end first."""
    days, items = alert_days(), []
    if not days or not recipients:
        return []
    for ca in _held(CA.valid_to > now, CA.valid_to <= now + timedelta(days=max(days))):
        left = days_remaining(ca.valid_to, now)
        passed = [d for d in _own_days(ca, days) if left <= d]
        if not passed:
            continue
        threshold = min(passed)
        # No earlier than the threshold itself: a renewal may keep the first day of the CA
        since = ca.valid_to - timedelta(days=threshold + 1)
        owed = NotificationLog.owed_for_threshold(KIND, 'ca', ca.refid, threshold, recipients, since=since)
        if owed:
            items.append({'ca': ca, 'days_remaining': left, 'threshold_days': threshold, 'recipients': owed})
    return items


def by_address(items) -> list:
    """``(addresses, items)``: one message per address whatever it is owed, shared by those owed the same."""
    owed = {}
    for item in items:
        for address in item['recipients']:
            owed.setdefault(address, []).append(item)
    messages = {}
    for address, its in owed.items():
        messages.setdefault(tuple(item['ca'].id for item in its), ([], its))[0].append(address)
    return list(messages.values())


def crossed(after, now) -> list:
    """``(ca, threshold)`` of each CA that passed a threshold in (after, now], or came in past one;
    the tightest only. The webhooks have their own subscription: with the alerts off, the default days."""
    days, found = alert_days() or list(NotificationConfig.CA_ALERT_DAYS), []
    for ca in _held(CA.valid_to > now, CA.valid_to <= now + timedelta(days=max(days))):
        passed = [d for d in _own_days(ca, days) if ca.valid_to - timedelta(days=d) <= now]
        if passed:
            instant = ca.valid_to - timedelta(days=min(passed))
            if after < max(instant, ca.created_at or instant) <= now:
                found.append((ca, min(passed)))
    return found


def ended(after, now):
    """The CAs whose end falls in (after, now]."""
    return _held(CA.valid_to > after, CA.valid_to <= now)
