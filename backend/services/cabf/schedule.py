"""Maximum validity of a subscriber certificate by issuance date (BR 6.3.2)."""
from __future__ import annotations

from datetime import datetime, timedelta

SECONDS_PER_DAY = 86400

# (issued on or after, maximum days); the last row before the issuance date applies
_SCHEDULE = (
    (datetime(1970, 1, 1), 398),
    (datetime(2026, 3, 15), 200),
    (datetime(2027, 3, 15), 100),
    (datetime(2029, 3, 15), 47),
)


def max_validity_days(issued_at: datetime) -> int:
    """Days a subscriber certificate issued at *issued_at* (naive UTC) may last."""
    days = _SCHEDULE[0][1]
    for start, limit in _SCHEDULE:
        if issued_at >= start:
            days = limit
    return days


def validity_seconds(not_before: datetime, not_after: datetime) -> int:
    """The validity period as BR 6.3.2 counts it: both ends included."""
    return int((not_after - not_before) / timedelta(seconds=1)) + 1


def validity_excess(not_before: datetime, not_after: datetime, issued_at: datetime):
    """None when the period fits the maximum in force at *issued_at*, else that maximum in days."""
    limit = max_validity_days(issued_at)
    return limit if validity_seconds(not_before, not_after) > limit * SECONDS_PER_DAY else None
