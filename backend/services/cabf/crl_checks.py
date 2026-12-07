"""What a CA in the CA/Browser Forum mode checks in a CRL before its key signs it (#483, BR 7.2).

The gate hands the bytes it is asked to sign here when they are no TBSCertificate: a TBSCertList
is checked natively for what the linter cannot see (issuer bytes, the AKI against the CA's SKI,
the entry extensions BR 7.2.2 keeps out), then linted with ``lint_crl --profile BR`` under a static signature.
"""
from __future__ import annotations

from typing import List

from . import checks, lint
from .errors import Requirement

AKI = '2.5.29.35'
CRL_NUMBER = '2.5.29.20'
DELTA_CRL_INDICATOR = '2.5.29.27'
FRESHEST_CRL = '2.5.29.46'
ISSUING_DISTRIBUTION_POINT = '2.5.29.28'
REASON_CODE = '2.5.29.21'
INVALIDITY_DATE = '2.5.29.24'
CERTIFICATE_ISSUER = '2.5.29.29'
HOLD_INSTRUCTION = '2.5.29.23'

# Extensions the mode never puts in a CRL (BR 7.2.2: NOT RECOMMENDED, refused here)
_REFUSED_CRL_EXTENSIONS = {
    DELTA_CRL_INDICATOR: ('cabf.crl_delta', 'a CA in the mode publishes complete CRLs only, no delta CRL', None),
    FRESHEST_CRL: ('cabf.crl_freshest_crl', 'freshestCRL points to a delta CRL, which the mode does not publish', None),
    ISSUING_DISTRIBUTION_POINT: ('cabf.crl_issuing_distribution_point',
                                 'issuingDistributionPoint is for a partitioned CRL, which UCM does not publish', None),
}
_REFUSED_ENTRY_EXTENSIONS = {
    INVALIDITY_DATE: ('cabf.crl_invalidity_date',
                      'no invalidityDate in the mode: the date of a key compromise goes in revocationDate', None),
    CERTIFICATE_ISSUER: ('cabf.crl_indirect', 'an indirect CRL (certificateIssuer) is not allowed', None),
    HOLD_INSTRUCTION: ('cabf.certificate_hold', 'a CRL never says a certificate is suspended', {'variant': 'crl'}),
}


def _parse(data: bytes):
    """The asn1crypto TbsCertList when *data* is exactly one, else None."""
    if not data or data[0] != 0x30:
        return None
    decoder, rfc5280 = checks.der_parser()
    try:
        _, rest = decoder.decode(data, asn1Spec=rfc5280.TBSCertList())
    except Exception:  # noqa: BLE001 - an OCSP ResponseData, CMS attributes: not a CRL
        return None
    if rest:
        return None
    from asn1crypto import crl as asn1_crl
    return asn1_crl.TbsCertList.load(data)


def is_tbs_cert_list(data: bytes) -> bool:
    return _parse(data) is not None


def _extensions(container):
    return list(container) if container.native is not None else []


def _aki_violations(extension, issuer: checks.IssuerFacts) -> List[Requirement]:
    wrong = [Requirement('7.2.2', 'cabf.crl_authority_key_identifier',
                         'authorityKeyIdentifier holds keyIdentifier alone, the issuing CA\'s SKI')]
    if extension is None or issuer.ski is None:
        return wrong
    value = extension['extn_value'].parsed
    if value['key_identifier'].native != issuer.ski or value['authority_cert_issuer'].native is not None \
            or value['authority_cert_serial_number'].native is not None:
        return wrong
    return []


def crl_violations(tbs, issuer: checks.IssuerFacts):
    """(violations, notices) the linter cannot see in the TBSCertList *tbs* of the CA *issuer*."""
    out, notices = [], []
    if issuer.subject_der is not None and tbs['issuer'].dump() != issuer.subject_der:
        out.append(Requirement('7.2', 'cabf.crl_issuer_name_bytes',
                               'the CRL issuer is byte for byte the subject of the issuing CA certificate'))
    if tbs['next_update'].native is None:
        out.append(Requirement('7.2', 'cabf.crl_next_update', 'nextUpdate is present'))
    aki = None
    for extension in _extensions(tbs['crl_extensions']):
        oid = extension['extn_id'].dotted
        if oid == AKI:
            aki = extension
        elif oid in _REFUSED_CRL_EXTENSIONS:
            out.append(Requirement('7.2.2', *_REFUSED_CRL_EXTENSIONS[oid]))
        elif oid != CRL_NUMBER:
            notices.append(Requirement('7.2.2', 'cabf.crl_extension_not_recommended',
                                       f'CRL extension {oid} is NOT RECOMMENDED', {'oid': oid}))
    out += _aki_violations(aki, issuer)
    refused = {}
    for entry in tbs['revoked_certificates']:
        for extension in _extensions(entry['crl_entry_extensions']):
            oid = extension['extn_id'].dotted
            if oid == REASON_CODE:
                if extension['extn_value'].parsed.native == 'certificate_hold':
                    refused[oid] = ('cabf.certificate_hold', 'a CRL never says a certificate is suspended '
                                    '(certificateHold): the Repository MUST NOT include such entries', {'variant': 'crl'})
            elif oid in _REFUSED_ENTRY_EXTENSIONS:
                refused[oid] = _REFUSED_ENTRY_EXTENSIONS[oid]
            else:
                notices.append(Requirement('7.2.2', 'cabf.crl_entry_extension_not_recommended',
                                           f'CRL entry extension {oid} is NOT RECOMMENDED', {'oid': oid}))
    out += [Requirement('7.2.2', code, message, params) for code, message, params in refused.values()]
    return out, notices


def signed_crl_violations(crl_der: bytes, tbs_der: bytes, issuer: checks.IssuerFacts,
                          authority_only: bool = False) -> List[Requirement]:
    """What a CRL signed outside UCM breaks, checked as the gate checks one before signing it."""
    tbs = _parse(tbs_der)
    if tbs is None:
        raise ValueError('the CRL holds no TBSCertList')
    violations, _notices = crl_violations(tbs, issuer)
    errors, _lint_notices = lint.lint_crl(crl_der, authority_only, ca_compromise=issuer.root)
    return violations + errors


def inspect_signature(data: bytes, issuer: checks.IssuerFacts, signer_public_key, padding_alg, algorithm,
                      authority_only: bool = False):
    """(violations, notices) of a signature over the TBSCertList *data*; (None, None) for other bytes."""
    tbs = _parse(data)
    if tbs is None:
        return None, None
    violations, notices = crl_violations(tbs, issuer)
    der = lint.certificate_with_static_signature(data, tbs['signature'].dump(), signer_public_key)
    errors, lint_notices = lint.lint_crl(der, authority_only, ca_compromise=issuer.root)
    return (checks.signature_violations(signer_public_key, padding_alg, algorithm) + violations + errors,
            notices + lint_notices)
