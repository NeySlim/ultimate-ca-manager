"""The validity an ACME order asks for (RFC 8555 §7.4 notBefore / notAfter).

The server issues exactly the requested dates or refuses: it "MUST NOT issue a
certificate with contents other than those requested". The profile's validity
is the longest window granted; the issuing CA's own window bounds it too.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

from utils.datetime_utils import CERT_NOT_BEFORE_SKEW, utc_now
from utils.validity import (MIN_VALIDITY_SECONDS, NO_EXPIRY_TEXT, SECONDS_PER_DAY, bounded_end, format_duration,
                            is_no_expiry)


class RequestedValidityError(ValueError):
    """The requested window cannot be issued as asked."""


def parse_order_time(value, field: str) -> Optional[datetime]:
    """An RFC 3339 date-time as naive UTC; None when absent."""
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise RequestedValidityError(f'{field} must be an RFC 3339 date-time')
    text = value[:-1] + '+00:00' if value[-1] in 'Zz' else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise RequestedValidityError(f'{field} must be an RFC 3339 date-time') from None
    if parsed.tzinfo is not None:
        try:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        except OverflowError:  # past year 9999 in UTC: beyond the no-expiry instant
            raise RequestedValidityError(f'{field} must be earlier than {NO_EXPIRY_TEXT}') from None
    return parsed


def _duration_words(seconds: int) -> str:
    """"90 days" when whole, else its units: the profile ceiling as a refusal says it."""
    if seconds % SECONDS_PER_DAY == 0:
        return f'{seconds // SECONDS_PER_DAY} days'
    return format_duration(seconds)


def window_error(not_before: Optional[datetime], not_after: Optional[datetime],
                 validity_seconds: int, *, now: Optional[datetime] = None,
                 ca_window: Optional[tuple] = None, at_order: bool = False) -> Optional[str]:
    """Why the window cannot be issued, or None. *validity_seconds* is the profile's
    duration (#477). ``at_order`` adds the newOrder-only check of a notBefore earlier
    than UCM's own backdating. The profile's duration gets the same skew UCM's own
    certificates carry, for a client clock slightly ahead."""
    now = now or utc_now()
    if not_before and not_after and not_before >= not_after:
        return 'notBefore must be earlier than notAfter'
    if not_after and not_after <= now:
        return 'notAfter is in the past'
    # 9999-12-31T23:59:59Z means "no expiry", which a protocol never issues (#497)
    if not_after and is_no_expiry(not_after):
        return f'notAfter must be earlier than {NO_EXPIRY_TEXT}'
    if at_order and not_before and not_before < now - CERT_NOT_BEFORE_SKEW:
        return 'notBefore is in the past'
    # The time left to use, as granted at finalize: never under the minimum validity
    if not_after and (not_after - max(not_before or now, now)).total_seconds() < MIN_VALIDITY_SECONDS:
        return (f'The requested validity is shorter than the {MIN_VALIDITY_SECONDS} seconds '
                f'a certificate must stay valid')
    if not_after and not_after - CERT_NOT_BEFORE_SKEW > bounded_end(not_before or now, validity_seconds):
        return f'The requested validity exceeds the {_duration_words(validity_seconds)} this profile allows'
    if ca_window:
        ca_not_before, ca_not_after = ca_window
        if not_after and not_after > ca_not_after:
            return 'notAfter is later than the issuing CA certificate expires'
        if not_before and not_before < ca_not_before:
            return 'notBefore is earlier than the issuing CA certificate is valid'
    return None
