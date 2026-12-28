"""Who is told by e-mail, from the stored settings."""
from models.email_notification import NotificationConfig
from ._constants import CERT_EXPIRING
from .expiry_rule import addresses


def alert_recipients(kind) -> list:
    """The addresses of an alert *kind*: its own when its row (PATCH /settings/notifications) names
    some, else those of the expiry alerts while these are on; none when its row is off."""
    rows = {row.type: row for row in NotificationConfig.query.filter(
        NotificationConfig.type.in_((kind, CERT_EXPIRING)))}
    own, expiry = rows.get(kind), rows.get(CERT_EXPIRING)
    if own is not None and not own.enabled:
        return []
    return (addresses(own.recipients) if own is not None else []) or (
        addresses(expiry.recipients) if expiry is not None and expiry.enabled else [])
