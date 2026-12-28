"""What the issuance trunk builds for a CA in the CA/Browser Forum mode (#483), so the gate signs it:
the reserved policy (BR 7.1.2.7.9), no subscriber SKI and an RSA key usage of digitalSignature
(BR 7.1.2.7.6, 7.1.2.7.11), a configured duration capped under the SHOULD of BR 6.3.2."""
from __future__ import annotations

from typing import List, Optional

from . import context, schedule
from .gate import is_gated

# BR 7.1.2.7.9: the reserved policy OID of each validation type
RESERVED_POLICY_BY_TYPE = {'dv': '2.23.140.1.2.1', 'ov': '2.23.140.1.2.2', 'iv': '2.23.140.1.2.3',
                           'ev': '2.23.140.1.1'}


def in_mode(ca_private_key) -> bool:
    return is_gated(ca_private_key)


def subscriber_policy_oids(validation_type, template_oids) -> List[str]:
    """The template's policy OIDs, the reserved one of the CA's validation type first when the
    template names none (the template wins; OV, IV and EV only when the operator set them on the CA)."""
    from utils.qc_statements import RESERVED_POLICY_OIDS
    oids = list(template_oids or ())
    if any(o in RESERVED_POLICY_OIDS for o in oids):
        return oids
    reserved = RESERVED_POLICY_BY_TYPE.get(validation_type or 'dv', RESERVED_POLICY_BY_TYPE['dv'])
    return [reserved] + [o for o in oids if o != '2.5.29.32.0']


def configured_duration(ca_private_key, duration: int, skew_seconds: int, notices: Optional[list]) -> int:
    """*duration* (seconds) from a template, a profile or a default, capped under the SHOULD of
    BR 6.3.2 with a notice; a duration the requester asked for is left to the gate, which refuses it."""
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


def configured_validity_refusal(cas, seconds, what: str) -> Optional[str]:
    """Why a configuration of *seconds* cannot be saved for any of *cas* in the mode (BR 6.3.2:
    beyond the maximum in force, refused; up to it, capped at issuance), else None."""
    in_mode_cas = [ca for ca in cas if ca is not None and getattr(ca, 'cabf_mode', False) is True]
    if not in_mode_cas or seconds is None:
        return None
    from .checks import _utc_now
    now = _utc_now()
    limit = schedule.max_validity_days(now)
    if int(seconds) <= limit * schedule.SECONDS_PER_DAY:
        return None
    return (f'BR 6.3.2: {what} lasts {int(seconds) / schedule.SECONDS_PER_DAY:g} days, beyond the {limit} days a '
            f'certificate issued on {now:%Y-%m-%d} may last under {in_mode_cas[0].descr}, which is in '
            'CA/Browser Forum mode')


def _default_acme_ca() -> str:
    """The stored default ACME CA, as text: a writer in the same session may have put a number."""
    from models import SystemConfig
    row = SystemConfig.query.filter_by(key='acme.issuing_ca_id').first()
    return str(row.value or '').strip() if row else ''


def acme_issuing_cas() -> list:
    """The CAs ACME issues from: the default one and those of the ACME domains."""
    from models import CA
    from models.acme_models import AcmeDomain, AcmeLocalDomain
    from services.settings_registry import stored_id
    out = []
    value = _default_acme_ca()
    if value:
        out.append(CA.query.filter_by(refid=value).first() or (
            CA.query.get(stored_id(value)) if stored_id(value) else None))
    ids = {d.issuing_ca_id for d in AcmeDomain.query.all() if d.issuing_ca_id}
    ids |= {d.issuing_ca_id for d in AcmeLocalDomain.query.all() if d.issuing_ca_id}
    out += [CA.query.get(i) for i in sorted(ids)]
    return [ca for ca in out if ca is not None]


def acme_cas_that_may_sign() -> list:
    """``acme_issuing_cas``, and every CA in the mode while no default is chosen: ACME then
    signs with the first CA able to."""
    from models import CA
    out = acme_issuing_cas()
    if not _default_acme_ca():
        out += [ca for ca in CA.query.filter_by(cabf_mode=True).all() if ca not in out]
    return out
