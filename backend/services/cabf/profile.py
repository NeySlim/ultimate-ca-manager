"""What the issuance trunk builds for a CA in the CA/Browser Forum mode (#483), so the gate signs it:
the reserved policy (D1), no subscriber SKI and an RSA key usage of digitalSignature (D4), a
configured duration capped under the SHOULD of BR 6.3.2 (D2)."""
from __future__ import annotations

from typing import List, Optional

from . import context, schedule
from .gate import is_gated

# BR 7.1.2.7.9: the reserved policy OID of each validation type
RESERVED_POLICY_BY_TYPE = {'dv': '2.23.140.1.2.1', 'ov': '2.23.140.1.2.2', 'iv': '2.23.140.1.2.3',
                           'ev': '2.23.140.1.1'}


def in_mode(ca_private_key) -> bool:
    return is_gated(ca_private_key)


def subscriber_policy_oids(ca_private_key, template_oids) -> List[str]:
    """The template's policy OIDs, the reserved one of the CA's validation type first when the
    template names none (D1: the template wins, OV, IV and EV never come by default but from the CA)."""
    from utils.qc_statements import RESERVED_POLICY_OIDS
    oids = list(template_oids or ())
    if not in_mode(ca_private_key) or any(o in RESERVED_POLICY_OIDS for o in oids):
        return oids
    reserved = RESERVED_POLICY_BY_TYPE[getattr(ca_private_key, 'cabf_validation_type', 'dv')]
    return [reserved] + [o for o in oids if o != '2.5.29.32.0']


def configured_duration(ca_private_key, duration: int, skew_seconds: int, notices: Optional[list]) -> int:
    """*duration* (seconds) from a template, a profile or a default, capped under the SHOULD of
    BR 6.3.2 with a notice (D2); a duration the requester asked for is left to the gate, which refuses it."""
    if not in_mode(ca_private_key) or context.validity_is_explicit():
        return duration
    from .checks import _utc_now
    now = _utc_now()
    days = schedule.max_validity_days(now) - 1
    # notBefore is backdated by the skew, and BR 6.3.2 counts both ends: the period is duration + skew + 1 s
    ceiling = days * schedule.SECONDS_PER_DAY - skew_seconds - 1
    if duration <= ceiling:
        return duration
    if notices is not None:
        notices.append(f'BR 6.3.2: validity capped to {days} days, under the maximum of '
                       f'{days + 1} days for a certificate issued on {now:%Y-%m-%d}')
    return ceiling
