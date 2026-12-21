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


def recipients_refusal(was_enabled: bool, was_recipients, enabled=None, recipients=None):
    """(message, details) when a save that names `enabled` or `recipients` leaves the alerts on with no address.

    None for a save that names neither: a row already stored that way passes.
    """
    if enabled is None and recipients is None:
        return None
    will_enable = was_enabled if enabled is None else bool(enabled)
    after = addresses(was_recipients if recipients is None else recipients)
    if will_enable and not after:
        return RECIPIENTS_REQUIRED, {'reason': 'recipients_required', 'field': 'recipients'}
    return None
