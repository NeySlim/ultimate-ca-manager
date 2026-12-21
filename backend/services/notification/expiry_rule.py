"""Certificate expiry alerts switched on need at least one recipient."""
import json

RECIPIENTS_REQUIRED = ('Certificate expiry alerts need at least one recipient: '
                       'add an address or turn the alerts off.')


def addresses(recipients) -> list:
    """The addresses of a stored or sent list, blank entries counted for nothing."""
    if isinstance(recipients, str):
        try:
            recipients = json.loads(recipients or '[]')
        except ValueError:
            return []
    if not isinstance(recipients, list):
        return []
    return [r.strip() for r in recipients if isinstance(r, str) and r.strip()]


def default_enabled() -> bool:
    """The `enabled` a cert_expiring row gets when a save creates it (model default)."""
    from models.email_notification import NotificationConfig
    return bool(NotificationConfig.__table__.c.enabled.default.arg)


def recipients_refusal(was_enabled: bool, was_recipients, enabled=None, recipients=None, new=False):
    """(message, details) when a save that CHANGES `enabled` or the addresses leaves the alerts on with none.

    A save that sends the stored values back unchanged passes, so a row already stored that way
    does not block the other settings (the screen sends the whole object). A save that
    creates the row (`new`) is itself the transition: it starts from the model default.
    """
    before = addresses(was_recipients)
    after = before if recipients is None else addresses(recipients)
    will_enable = was_enabled if enabled is None else bool(enabled)
    changes = new or (enabled is not None and bool(enabled) != bool(was_enabled)) or after != before
    if changes and will_enable and not after:
        return RECIPIENTS_REQUIRED, {'reason': 'recipients_required', 'field': 'recipients'}
    return None
