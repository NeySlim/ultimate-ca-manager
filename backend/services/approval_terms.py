"""What the certificate of an approval will be besides its names, by the very rules its issuance applies."""
import base64
import logging

from cryptography import x509

from utils.validity import DEFAULT_CERTIFICATE_VALIDITY_DAYS, MAX_VALIDITY_DAYS

logger = logging.getLogger(__name__)

_SUBJECT_FIELDS = (('country', 'C'), ('state', 'ST'), ('locality', 'L'), ('email', 'emailAddress'))
_SHOWN_APART = (x509.NameOID.COMMON_NAME, x509.NameOID.ORGANIZATION_NAME, x509.NameOID.ORGANIZATIONAL_UNIT_NAME)


def form_key(data, template) -> str:
    """The key generated for a request of the issue form (a KEY_TYPES id). Raises ValueError for one UCM has not."""
    from utils.key_type import fill_key_params_from_template, issue_key_size, parse_issue_key_type
    kind, size = data.get('key_type') or data.get('keyType'), data.get('key_size') or data.get('keySize')
    if template is not None:
        kind, size = fill_key_params_from_template(kind, size, template.key_type)
    kind = kind or 'RSA'
    return parse_issue_key_type(kind, issue_key_size(kind, size, '2048'), curve=data.get('curve'))


def form_validity(data, template, policy) -> tuple:
    """``(days asked, days kept)`` of a request of the issue form: the template's without one, the default for
    one that is no duration, bounded by *policy*, the one that holds the request."""
    asked = int(data.get('validity_days') or (template.validity_days if template is not None else None)
                or DEFAULT_CERTIFICATE_VALIDITY_DAYS)
    if asked <= 0:
        asked = DEFAULT_CERTIFICATE_VALIDITY_DAYS
    longest = MAX_VALIDITY_DAYS
    try:
        if policy is not None and policy.is_active:
            capped = (policy.get_rules() or {}).get('max_validity_days')
            if isinstance(capped, int) and capped > 0:
                longest = min(longest, capped)
    except Exception as e:  # noqa: BLE001 - every policy in scope is applied after this one
        logger.warning('Validity cap of the approval policy not read: %s', e)
    return asked, min(asked, longest)


def _capped(days, data, template, cns, dns):
    """*days* as the issuance will cap them, by every policy in scope of a waiting request."""
    from models import CA
    from services.policy_service import PolicyEvaluationService
    from utils.row_id import row_of
    ca = row_of(CA, data.get('ca_id')) or CA.query.filter_by(refid=str(data.get('ca_id'))).first()
    if ca is None:
        return days
    policies = PolicyEvaluationService.applicable_policies(
        ca.id, template.id if template is not None else None, cns, dns)
    return PolicyEvaluationService.enforce_rules(policies, validity_days=days, notify=False)[1]


def _extensions(template, requested) -> list:
    from utils.custom_extensions import issuance_custom_extensions
    try:
        return issuance_custom_extensions(template, requested)
    except ValueError:  # its issuance is refused for it: what was asked is still told
        return [e for e in requested if isinstance(e, dict)] if isinstance(requested, list) else []


def _of_form(data, template, policy, pending) -> dict:
    from services.template_service import _normalize_key_type_label
    from utils.san_parse import _coerce_san_list
    try:
        key = form_key(data, template)
        key = _normalize_key_type_label(key) or key
    except ValueError:  # its issuance is refused for it: as written
        key = ' '.join(str(v) for v in (data.get('key_type') or data.get('keyType'), data.get('key_size')
                                        or data.get('keySize'), data.get('curve')) if v)
    try:
        days = form_validity(data, template, policy)[1]
        if pending:
            days = _capped(days, data, template, data.get('cn'), _coerce_san_list(data.get('san_dns')))
    except Exception as e:  # noqa: BLE001 - its issuance is refused for it: as written
        logger.warning('Validity of an approval request not computed: %s', e)
        days = data.get('validity_days')
    return {
        'validity_days': days, 'key_type': key,
        'organization': [data['organization']] if data.get('organization') else [],
        'organizational_unit': [data['organizational_unit']] if data.get('organizational_unit') else [],
        'subject_attributes': [f"{name}={data[field].upper() if name == 'C' else data[field]}"
                               for field, name in _SUBJECT_FIELDS if data.get(field)],
        'custom_extensions': _extensions(template, data.get('custom_extensions')),
        'ocsp_must_staple': bool(data.get('ocsp_must_staple')),
    }


def _of_csr(data, template, pending) -> dict:
    """A CSR gives its key, its subject and its TLS features; one signed as a CA, its unknown extensions too."""
    from models import Certificate
    from services.policy_service import key_label_for_public_key
    from utils.cert_extensions import SHOWN_EXTENSION_OIDS
    from utils.csr_extensions import csr_extensions
    from utils.custom_extensions import describe_other_extensions
    from utils.dn_parse import common_names
    from utils.row_id import row_of
    is_ca = data.get('cert_type') == 'intermediate_ca'
    extensions = _extensions(None if is_ca else template, data.get('custom_extensions'))
    terms = {'validity_days': data.get('validity_days') or DEFAULT_CERTIFICATE_VALIDITY_DAYS,
             'custom_extensions': extensions}
    row = row_of(Certificate, data.get('csr_id'))
    if row is None or not row.csr:
        return terms
    csr = x509.load_pem_x509_csr(base64.b64decode(row.csr))
    asked = csr_extensions(csr)
    if pending:
        dns = [n for e in asked if isinstance(e.value, x509.SubjectAlternativeName)
               for n in e.value.get_values_for_type(x509.DNSName)]
        terms['validity_days'] = _capped(int(terms['validity_days']), data, template, common_names(csr.subject),
                                         [*dns, *((data.get('extra_san') or {}).get('san_dns') or ())])
    features = [f for e in asked if isinstance(e.value, x509.TLSFeature) for f in e.value]
    if is_ca:
        known = {*SHOWN_EXTENSION_OIDS, x509.TLSFeature.oid, *(e['oid'] for e in extensions if 'oid' in e)}
        extensions += [{'oid': e['oid'], 'critical': e['critical'], 'value': e['value_hex']}
                       for e in describe_other_extensions(asked, known)]

    def values(oid):
        return [str(a.value) for a in csr.subject.get_attributes_for_oid(oid)]
    return {
        **terms, 'key_type': key_label_for_public_key(csr.public_key()),
        'organization': values(x509.NameOID.ORGANIZATION_NAME),
        'organizational_unit': values(x509.NameOID.ORGANIZATIONAL_UNIT_NAME),
        'subject_attributes': [f'{_attribute_name(a.oid)}={a.value}' for a in csr.subject if a.oid not in _SHOWN_APART],
        'ocsp_must_staple': bool(row.ocsp_must_staple) or x509.TLSFeatureType.status_request in features,
    }


def _attribute_name(oid) -> str:
    if oid == x509.NameOID.EMAIL_ADDRESS:
        return 'emailAddress'
    return x509.NameAttribute(oid, 'XX').rfc4514_attribute_name if oid._name != 'Unknown OID' else oid.dotted_string


def of_request(request_type, data, policy=None, pending=True) -> dict:
    """The terms of a stored request of the issue form or of a CSR to sign; none for the other types."""
    from models.certificate_template import CertificateTemplate
    from utils.row_id import row_of
    if request_type not in ('certificate', 'csr'):
        return {}
    template = row_of(CertificateTemplate, data.get('template_id'))
    terms = _of_form(data, template, policy, pending) if request_type == 'certificate' else _of_csr(data, template, pending)
    return {**terms, 'template_id': data.get('template_id') or None,
            'template_name': template.name if template is not None else None}
