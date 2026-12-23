"""What issues from a CA, listed by the preflight of its CA/Browser Forum mode (#483):
the protocols bound to it with what they would produce, and its certificates the mode would refuse."""
from __future__ import annotations

import base64
import json

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from services.preflight_core import INFO, WARNING

from . import lint, schedule

NONCONFORM_SAMPLE = 200  # certificates linted per preflight, newest first


def _finding(severity, section, code, message, params=None):
    from .errors import Requirement
    return Requirement(section, code, message, params).as_finding(severity)


def _duration(seconds, limit, what, code, params=None):
    days = seconds / schedule.SECONDS_PER_DAY
    params = {**(params or {}), 'days': f'{days:g}'}
    if seconds > (limit - 1) * schedule.SECONDS_PER_DAY:
        # variant: the interface words a capped duration apart
        return _finding(WARNING, '6.3.2', code, f'{what} issues for {days:g} days: capped at {limit - 1} days '
                                                 f'in the mode (at most {limit} days today)',
                        {**params, 'variant': 'capped', 'capped': limit - 1, 'limit': limit})
    return _finding(INFO, '6.3.2', code, f'{what} issues for {days:g} days', params)


def binding_findings(ca) -> list:
    """The protocols and settings that issue from *ca*, with what the mode does to them."""
    from models import SystemConfig
    from models.acme_models import AcmeDomain, AcmeLocalDomain
    from models.scep import ScepProfile
    from models import WindowsEnrollmentProfile
    from services.deletion_blockers import setting_names_ca
    from utils.datetime_utils import utc_now
    limit = schedule.max_validity_days(utc_now())
    settings = {row.key: row.value for row in SystemConfig.query.filter(SystemConfig.key.in_((
        'acme.issuing_ca_id', 'acme.device.issuing_ca_refid', 'est_ca_refid', 'est_labels', 'scep_ca_id', 'tsa_ca_refid',
        'mtls_trusted_ca_id'))).all()}
    out = []
    acme = setting_names_ca(settings.get('acme.issuing_ca_id'), ca) or \
        AcmeDomain.query.filter_by(issuing_ca_id=ca.id).count() or \
        AcmeLocalDomain.query.filter_by(issuing_ca_id=ca.id).count()
    if acme:
        from services.acme import profiles as acme_profiles
        out.append(_finding(INFO, '4.2.2', 'cabf.bound_acme',
                            'ACME issues from this CA: names the mode refuses are refused at newOrder'))
        for name, spec in acme_profiles.get_profiles().items():
            out.append(_duration(spec.get('validity_seconds') or spec.get('validity_days', 0) * 86400, limit,
                                 f'the ACME profile {name}', 'cabf.bound_acme_profile', {'name': name}))
    if setting_names_ca(settings.get('acme.device.issuing_ca_refid'), ca, by_number=False):
        out.append(_finding(WARNING, '7.1.2.7.10', 'cabf.bound_acme_devices',
                            'ACME device certificates come from this CA: refused in the mode, which issues '
                            'TLS server certificates only'))
    try:
        labels = json.loads(settings.get('est_labels') or '{}')
    except ValueError:
        labels = {}
    if setting_names_ca(settings.get('est_ca_refid'), ca, by_number=False) or \
            (isinstance(labels, dict) and ca.refid in labels.values()):
        from api.est_protocol import est_validity
        out.append(_finding(WARNING, '6.1.1.3', 'cabf.bound_est',
                            'EST issues from this CA: /serverkeygen is refused (the key would be the CA\'s)'))
        out.append(_duration(est_validity()[1], limit, 'EST', 'cabf.bound_est_validity'))
    scep = ScepProfile.query.filter_by(ca_refid=ca.refid).count() or setting_names_ca(settings.get('scep_ca_id'), ca)
    if scep:
        out.append(_finding(INFO, '7.1.2', 'cabf.bound_scep',
                            'SCEP issues from this CA: only TLS server certificates are signed'))
    with_ra = ScepProfile.query.filter_by(ca_refid=ca.refid, ra_enabled=True).count()
    if with_ra:
        out.append(_finding(WARNING, '7.1.2', 'cabf.bound_scep_ra',
                            f'{with_ra} SCEP profile(s) of this CA use an RA certificate, which the mode does not '
                            'issue: turn their RA off, or they stop serving when it must be renewed',
                            {'count': with_ra}))
    windows = WindowsEnrollmentProfile.query.filter_by(issuing_ca_refid=ca.refid).count()
    if windows:
        out.append(_finding(WARNING, '7.1.2.11.5', 'cabf.bound_wstep',
                            f'{windows} Windows enrollment profile(s) issue from this CA: refused in the mode, '
                            'their Microsoft template extension is outside the subscriber profile',
                            {'count': windows}))
    for key, what in (('tsa_ca_refid', 'the timestamping (TSA) signer'),
                      ('mtls_trusted_ca_id', 'mTLS client certificates')):
        if setting_names_ca(settings.get(key), ca, by_number=key != 'tsa_ca_refid'):
            out.append(_finding(WARNING, '7.1.2', f'cabf.bound_{key.split("_")[0]}',
                                f'{what} come from this CA: refused in the mode, use a non-TLS subordinate CA '
                                '(BR 7.1.2.3)'))
    return out


def issued_before_activation(ca, limit: int = NONCONFORM_SAMPLE) -> dict:
    """The CA's active certificates the mode would refuse, counted by the linter: it
    changes nothing issued; ``checked`` is the sample, newest first, ``truncated`` when larger."""
    from models import Certificate
    from utils.datetime_utils import utc_now
    query = Certificate.query.filter(
        Certificate.caref == ca.refid, Certificate.crt.isnot(None), Certificate.crt != '',
        Certificate.revoked.isnot(True), Certificate.valid_to > utc_now())
    if ca.cabf_enabled_at is not None:
        query = query.filter(Certificate.valid_from < ca.cabf_enabled_at)
    total = query.count()
    nonconform, checked = [], 0
    for row in query.order_by(Certificate.id.desc()).limit(limit):
        try:
            der = x509.load_pem_x509_certificate(base64.b64decode(row.crt)).public_bytes(serialization.Encoding.DER)
        except Exception:  # noqa: BLE001 - unreadable: counted as not conform
            nonconform.append(row.id)
            checked += 1
            continue
        checked += 1
        errors, _notices = lint.lint(der)
        if errors:
            nonconform.append(row.id)
    return {'active': total, 'checked': checked, 'nonconform': len(nonconform),
            'nonconform_ids': nonconform[:50], 'truncated': total > checked}
