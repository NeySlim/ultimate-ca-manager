"""X.509 "without expiry" (#497): notAfter 99991231235959Z, RFC 5280 §4.1.2.5.

Asked for explicitly (``no_expiry: true``) or by a template, never clamped: under an issuing CA
that has an end, in CA/Browser Forum mode, or beyond a policy's validity cap, it is refused.
"""
from __future__ import annotations

from typing import Optional, Tuple

from utils.validity import NO_EXPIRY_NOT_AFTER, NO_EXPIRY_TEXT, is_no_expiry, seconds_before_no_expiry

__all__ = ['NO_EXPIRY_NOT_AFTER', 'NO_EXPIRY_TEXT', 'requested', 'issuer_refusal', 'cabf_ca_refusal',
           'policy_refusal',
           'PROTOCOL_BINDING_REFUSAL', 'protocol_template_refusal', 'binding_refusal', 'NoExpiryTemplate']

# A protocol profile issues for a duration: a template without expiry cannot back one
PROTOCOL_BINDING_REFUSAL = ("Template '{name}' issues certificates without expiry: "
                            "it cannot be bound to a protocol profile")


class NoExpiryTemplate(ValueError):
    """A protocol issuance reached a template without expiry; the client reads public_message,
    the log names the template."""
    public_message = ('The certificate template of this enrollment issues certificates without expiry, '
                      'which an enrollment protocol cannot issue')


def _given(value) -> bool:
    return value is not None and value != ''


def requested(data, *duration_fields: str) -> Tuple[bool, Optional[str]]:
    """``(no_expiry, error)`` of a request body: a JSON boolean, alone (no duration beside it)."""
    data = data if isinstance(data, dict) else {}
    raw = data.get('no_expiry')
    if raw is None:
        return False, None
    if not isinstance(raw, bool):
        return False, 'no_expiry must be true or false'
    fields = duration_fields or ('validity_days', 'validity_seconds')
    if raw and any(_given(data.get(f)) for f in fields):
        return False, f"no_expiry cannot be combined with {' or '.join(fields)}"
    return raw, None


def cabf_ca_refusal(root: bool) -> str:
    """A CA in CA/Browser Forum mode cannot be without expiry: BR 7.1.2.1.1 caps a root at 9132 days,
    BR 7.1.2.10.1 leaves a subordinate's notAfter unspecified (the mode refuses it all the same)."""
    return ('A CA in CA/Browser Forum mode cannot be without expiry'
            + (' (BR 7.1.2.1.1: a root CA certificate lasts at most 9132 days)' if root else ''))


def issuer_refusal(not_after, ca=None, what: str = 'issuing CA') -> Optional[str]:
    """Why no certificate without expiry can be signed by a CA ending at *not_after*, else None."""
    if ca is not None and getattr(ca, 'cabf_mode', False) is True:
        if what == 'parent CA':
            return 'A CA without expiry cannot be issued under a CA in CA/Browser Forum mode'
        return ('A certificate without expiry cannot be issued under a CA in CA/Browser Forum mode '
                '(BR 6.3.2 sets a maximum validity)')
    if not is_no_expiry(not_after):
        from utils.datetime_utils import utc_isoformat, to_naive_utc
        subject = 'a CA' if what == 'parent CA' else 'a certificate'
        article = 'an' if what[0] in 'aeiou' else 'a'
        return (f'the {what} expires on {utc_isoformat(to_naive_utc(not_after))}: '
                f'{subject} without expiry needs {article} {what} without expiry')
    return None


def policy_refusal(capped_by) -> Optional[str]:
    """The refusal when policy *capped_by* caps the validity: the policy wins, no clamp."""
    if not capped_by:
        return None
    return f'Policy "{capped_by}" caps the validity: a certificate without expiry is refused'


def policy_probe_seconds() -> int:
    """The longest finite duration from now, handed to the policy caps to see whether one applies."""
    return seconds_before_no_expiry() - 1


def protocol_template_refusal(template) -> Optional[str]:
    if template is not None and getattr(template, 'no_expiry', False):
        return PROTOCOL_BINDING_REFUSAL.format(name=getattr(template, 'name', template))
    return None


def binding_refusal(template_ids) -> Optional[str]:
    """Why one of *template_ids* cannot back a protocol profile, else None."""
    ids = [int(t) for t in (template_ids or ()) if isinstance(t, int) or (isinstance(t, str) and t.isdigit())]
    if not ids:
        return None
    from models.certificate_template import CertificateTemplate
    row = CertificateTemplate.query.filter(CertificateTemplate.id.in_(ids),
                                           CertificateTemplate.no_expiry.is_(True)).first()
    return protocol_template_refusal(row)


def bound_protocol_profiles(template_id) -> list:
    """The protocol profiles (ACME, SCEP, Windows) bound to *template_id*, as names to show."""
    names = []
    from services.acme.profiles import profiles_bound_to_template
    names += [f'ACME profile {n}' for n in profiles_bound_to_template(template_id)]
    from models.scep import ScepProfile
    names += [f'SCEP profile {p.name}' for p in ScepProfile.query.filter_by(template_id=template_id).all()]
    from models.windows_profile import WindowsEnrollmentProfile, WindowsProfileTemplate
    names += [f'Windows profile {p.name}' for p in WindowsEnrollmentProfile.query.join(
        WindowsProfileTemplate, WindowsProfileTemplate.profile_id == WindowsEnrollmentProfile.id).filter(
        WindowsProfileTemplate.template_id == template_id).all()]
    return names


def protocol_seconds(template):
    """A protocol's duration from *template* (utils.validity.stored_validity), or
    :class:`NoExpiryTemplate` for a template without expiry an older binding still reaches."""
    refusal = protocol_template_refusal(template)
    if refusal:
        raise NoExpiryTemplate(refusal)
    from utils.validity import stored_validity
    return stored_validity(template)
