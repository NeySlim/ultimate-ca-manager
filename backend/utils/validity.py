"""One ceiling for certificate validity, and one idea of what a day count is.

``3650`` was written out eleven times across the issuance paths, each with its
own comment and none with a source. The number itself never diverged — what
diverged is the rule around it. The same request body reached three answers:

    {"validity_days": true}

``int(True)`` is ``1``, so ``POST /api/v2/certificates`` issued a certificate
valid until tomorrow and ``POST /api/v2/csrs`` accepted the CSR, while the mTLS
enrolment door refused with a 400 — it was the only one that had thought about
booleans.

So this module holds two things: the bound, and the shape. Range *reporting*
stays with each caller, because the doors word their refusals differently and
those messages are part of their contract.

Not in here, deliberately: audit-log retention, notification alert days, report
windows and backup retention also cap at 3650 days. They are different
quantities that happen to share a number, and folding them together would mean
one of them could never move on its own.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Optional

MIN_VALIDITY_DAYS = 1
# No ceiling of policy here (#497): a duration only has to end strictly before the
# no-expiry instant of RFC 5280 §4.1.2.5, which is reserved for "no expiration".
NO_EXPIRY_NOT_AFTER = datetime(9999, 12, 31, 23, 59, 59)  # naive UTC, project convention
NO_EXPIRY_TEXT = '9999-12-31T23:59:59Z'

_INTEGER_TEXT_RE = re.compile(r'^[+-]?\d+$')


def coerce_validity_days(value) -> Optional[int]:
    """The integer number of days *value* denotes, or None.

    Shape only: a value out of range comes back as the integer it is, and the
    caller decides what to say about it.

    Refused: ``True``/``False`` (a JSON boolean is not a day count, however
    happily ``int()`` turns it into one), a fractional float, and any string
    that is not a plain integer. Accepted: an int, an integral float such as
    ``30.0``, and a decimal string such as ``"30"`` or ``"-5"`` — the negative
    reaches the caller's range check, which is where it was always reported.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        text = value.strip()
        return int(text) if _INTEGER_TEXT_RE.match(text) else None
    return None


SECONDS_PER_DAY = 86400
# A certificate shorter than a day is given in seconds (#477)
MIN_VALIDITY_SECONDS = 60


def _naive_utc(moment: Optional[datetime]) -> datetime:
    if moment is None:
        return datetime.now(timezone.utc).replace(tzinfo=None)
    if moment.tzinfo is not None:
        return moment.astimezone(timezone.utc).replace(tzinfo=None)
    return moment


def is_no_expiry(moment: Optional[datetime]) -> bool:
    """Whether *moment* (naive UTC or aware) is the no-expiry instant, or past it."""
    return moment is not None and _naive_utc(moment) >= NO_EXPIRY_NOT_AFTER


def seconds_before_no_expiry(start: Optional[datetime] = None) -> int:
    """Whole seconds from *start* (now) to the no-expiry instant: a finite duration is shorter."""
    left = NO_EXPIRY_NOT_AFTER - _naive_utc(start)
    return left.days * SECONDS_PER_DAY + left.seconds


def validity_seconds_in_range(value: int, start: Optional[datetime] = None,
                              minimum: int = MIN_VALIDITY_SECONDS) -> bool:
    """Whether an already-coerced number of seconds lasts *minimum* and ends before 9999-12-31T23:59:59Z.
    Compared as integers, so no size of input reaches date arithmetic."""
    return minimum <= value < seconds_before_no_expiry(start)


def validity_days_in_range(value: int, start: Optional[datetime] = None) -> bool:
    """Whether an already-coerced day count is within the issuance bounds."""
    return value >= MIN_VALIDITY_DAYS and validity_seconds_in_range(value * SECONDS_PER_DAY, start)


def days_rule(minimum: int = MIN_VALIDITY_DAYS) -> str:
    return f'at least {minimum} and end before {NO_EXPIRY_TEXT}'


def seconds_rule(minimum: int = MIN_VALIDITY_SECONDS) -> str:
    return f'at least {minimum} and end before {NO_EXPIRY_TEXT}'


class ValidityOutOfRange(ValueError):
    """A duration that would reach the no-expiry instant."""


def end_after(start: datetime, seconds: int) -> datetime:
    """``start + seconds``, refused with :class:`ValidityOutOfRange` instead of an
    OverflowError or the no-expiry instant itself."""
    if seconds >= seconds_before_no_expiry(start):
        raise ValidityOutOfRange(f'The validity must end before {NO_EXPIRY_TEXT}')
    return start + timedelta(seconds=int(seconds))
# CA/Browser Forum BR 1.6.1 "Short-lived Subscriber Certificate", issued from 2026-03-15
SHORT_LIVED_MAX_SECONDS = 7 * SECONDS_PER_DAY
# Floor of Windows enrolment (XCEP, WSTEP): Windows holds a certificate with less than an hour
# left as expired, so a shorter one is never renewed (measured, #477)
WINDOWS_MIN_VALIDITY_SECONDS = 3600


def coerce_validity_seconds(value) -> Optional[int]:
    """The integer number of seconds *value* denotes, or None: the shape rule of the days."""
    return coerce_validity_days(value)


def days_view(seconds: int) -> int:
    """The day count a duration is stored and shown as beside its seconds: ceil, at least 1."""
    return max(1, -(-int(seconds) // SECONDS_PER_DAY))


def _given(value) -> bool:
    return value is not None and value != ''


def requested_seconds(data, days, default_seconds=None):
    """``(seconds, None)`` or ``(None, message)`` for a request body *data* whose day count
    the door already read and checked as *days* (its own default when the body has none).

    ``validity_seconds`` given: that exact duration, which must agree with a ``validity_days``
    given beside it (``days == ceil(seconds / 86400)``). Else the days, else *default_seconds*
    (a template's stored duration) when the body names neither."""
    data = data if isinstance(data, dict) else {}
    raw = data.get('validity_seconds')
    if not _given(raw):
        if not _given(data.get('validity_days')) and default_seconds:
            return int(default_seconds), None
        return (None if days is None else int(days) * SECONDS_PER_DAY), None
    seconds = coerce_validity_seconds(raw)
    if seconds is None:
        return None, f'validity_seconds must be an integer ({seconds_rule()})'
    if not validity_seconds_in_range(seconds):
        return None, f'validity_seconds must be {seconds_rule()}'
    if _given(data.get('validity_days')) and days != days_view(seconds):
        return None, 'validity_days and validity_seconds disagree'
    return seconds, None


def stored_validity(source) -> Optional[int]:
    """The duration in seconds a template, a profile or a JSON object stores: its
    ``validity_seconds`` when set, else ``validity_days`` days; None when it holds neither."""
    get = source.get if isinstance(source, dict) else (lambda k: getattr(source, k, None))
    seconds = get('validity_seconds')
    if seconds:
        return int(seconds)
    days = get('validity_days')
    return int(days) * SECONDS_PER_DAY if days else None


def stored_pair(seconds: int):
    """``(validity_days, validity_seconds)`` to store for a duration: NULL seconds for whole days."""
    seconds = int(seconds)
    if seconds % SECONDS_PER_DAY == 0:
        return seconds // SECONDS_PER_DAY, None
    return days_view(seconds), seconds


_UNITS = ((SECONDS_PER_DAY, 'day'), (3600, 'hour'), (60, 'minute'), (1, 'second'))


def format_duration(seconds: int) -> str:
    """``"2 day(s)"``, ``"12 hour(s)"``, ``"1 day(s) 6 hour(s)"``: the units that are not zero."""
    left, parts = max(0, int(seconds)), []
    for size, name in _UNITS:
        count, left = divmod(left, size)
        if count:
            parts.append(f'{count} {name}(s)')
    return ' '.join(parts) or '0 second(s)'


__all__ = [
    'MIN_VALIDITY_DAYS',
    'NO_EXPIRY_NOT_AFTER',
    'NO_EXPIRY_TEXT',
    'SECONDS_PER_DAY',
    'MIN_VALIDITY_SECONDS',
    'ValidityOutOfRange',
    'days_rule',
    'end_after',
    'is_no_expiry',
    'seconds_before_no_expiry',
    'seconds_rule',
    'SHORT_LIVED_MAX_SECONDS',
    'WINDOWS_MIN_VALIDITY_SECONDS',
    'coerce_validity_days',
    'validity_days_in_range',
    'coerce_validity_seconds',
    'validity_seconds_in_range',
    'days_view',
    'requested_seconds',
    'stored_validity',
    'stored_pair',
    'format_duration',
]

# Two defaults, named apart because they answer different questions: a
# template carries the published CA/B maximum, a certificate created without
# one gets a year. Exporting a template without `validity_days` and importing
# it back used to change it from one to the other.
DEFAULT_TEMPLATE_VALIDITY_DAYS = 397
DEFAULT_CERTIFICATE_VALIDITY_DAYS = 365
