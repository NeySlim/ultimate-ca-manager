"""The names an approval request is about, as its approvers read them.

UCM writes them when it queues the request, from what will be issued, renewed or revoked,
as ``TYPE:value`` entries (the CNs first, then the SANs of every type), with those the policy
covers by its name pattern. Nothing the requester wrote beside its names is ever shown as one.
"""
import base64
import logging
import re

from cryptography import x509

from utils.cert_extensions import san_texts
from utils.dn_parse import common_names, stored_dn_attributes

logger = logging.getLogger(__name__)

# What the issue form stores of an operator's body: all its approval replays, nothing else
CERTIFICATE_FIELDS = (
    'cn', 'organization', 'organizational_unit', 'country', 'state', 'locality', 'email',
    'san_dns', 'san_ip', 'san_email', 'san_uri', 'san_upn', 'ca_id', 'ca_refid', 'template_id', 'cert_type',
    'validity_days', 'validity_seconds', 'no_expiry', 'key_type', 'keyType', 'key_size', 'keySize', 'curve',
    'key_usage', 'extra_ekus', 'custom_extensions', 'ocsp_must_staple', 'description', 'override_unique_subject')
_SAN_FIELDS = (('san_dns', 'DNS'), ('san_ip', 'IP'), ('san_email', 'Email'), ('san_uri', 'URI'), ('san_upn', 'UPN'))


# Printable for Python, blank for a reader: the Hangul fillers, the empty Braille cell, what Unicode ignores
HIDDEN = re.compile('[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]')


def written(value) -> str:
    """*value* on one line, a character that shows nothing (a line end, a text direction, a blank letter) made visible."""
    return HIDDEN.sub('\ufffd', ''.join(c if c.isprintable() else '\ufffd' for c in str(value)))


def _entries(cns, sans=()) -> list:
    return list(dict.fromkeys(written(e) for e in [*(f'CN:{n}' for n in cns if n), *sans]))


def names_of(subject, sans=()) -> list:
    """The entries of an x509 *subject*, its e-mail addresses included, and of general names."""
    from utils.request_names import subject_email_names
    return _entries(common_names(subject), san_texts([*(sans or ()), *subject_email_names(subject)]))


def sans_of(obj) -> list:
    """The general names of a certificate or a CSR."""
    from utils.csr_extensions import csr_extensions
    try:
        extensions = csr_extensions(obj) if isinstance(obj, x509.CertificateSigningRequest) else obj.extensions
        return list(extensions.get_extension_for_class(x509.SubjectAlternativeName).value)
    except x509.ExtensionNotFound:
        return []


def object_names(obj) -> list:
    """The entries of a certificate or a CSR."""
    return names_of(obj.subject, sans_of(obj))


def csr_names(csr_pem, cns, dns) -> list:
    """The entries of a protocol's CSR (PEM); of the names its policies were read for when it does not parse."""
    try:
        return stored_names(base64.b64encode(csr_pem.encode()))
    except ValueError:
        return _entries(cns, [f'DNS:{n}' for n in dns])


def stored_names(pem_b64) -> list:
    """The entries of a stored certificate or request (base64 PEM); its CNs alone when its names do not read."""
    if not pem_b64:
        return []
    raw = base64.b64decode(pem_b64)
    try:
        obj = x509.load_pem_x509_certificate(raw)
    except ValueError:
        obj = x509.load_pem_x509_csr(raw)
    return _names_read(obj)


def _names_read(obj) -> list:
    try:
        return object_names(obj)
    except Exception as e:  # noqa: BLE001 - an extension that cannot be read hides no CN
        logger.warning('Names of a request not read whole: %s', e)
        return _entries(common_names(obj.subject))


def request_names(csr_b64) -> list:
    """The entries of a request stored as base64 (DER or PEM); none when it does not parse."""
    try:
        raw = base64.b64decode(csr_b64 or '')
        return _names_read(x509.load_pem_x509_csr(raw) if raw.startswith(b'-----') else x509.load_der_x509_csr(raw))
    except ValueError:
        return []


def posed_entries(described) -> list:
    """The entries of the names UCM sets on a device's certificate (``PosedNames.described``)."""
    return _entries((), [re.sub('^CN=', 'CN:', re.sub('^email:', 'Email:', n)) for n in described])


def ca_names(ca) -> list:
    """The entries of a CA: the names it is stored under, and those of its certificate."""
    names = _entries(stored_dn_attributes(ca.subject, ('cn', '2.5.4.3')) or [ca.common_name])
    try:
        return list(dict.fromkeys(names + stored_names(ca.crt)))
    except ValueError:  # a certificate that does not parse
        return names


def form_names(data: dict) -> list:
    """The entries of a request of the issue form, from the very fields its approval issues, those its
    CN brings (a host name is also a DNS name) included."""
    from utils.san_parse import auto_san_buckets_from_cn, gives_sans
    sans = [f'{kind}:{v}' for field, kind in _SAN_FIELDS for v in _texts(data.get(field))]
    email = data.get('email')
    if isinstance(data.get('cn'), str) and data['cn']:
        brought = auto_san_buckets_from_cn(data['cn'], data.get('cert_type', 'server'), sans_given=gives_sans(data))
        sans += [f'{kind}:{v}' for field, kind in _SAN_FIELDS for v in _allowed(data.get('template_id'), brought).get(field) or ()]
    if isinstance(email, str) and email and f'Email:{email}' not in sans:
        sans.append(f'Email:{email}')
    return _entries([data['cn']] if isinstance(data.get('cn'), str) else [], sans)


def _allowed(template_id, buckets) -> dict:
    """*buckets* without the types the template of the request refuses, as the issuance drops them."""
    from models import CertificateTemplate
    from services.template_service import allowed_implicit_buckets
    from utils.row_id import row_of
    return allowed_implicit_buckets(row_of(CertificateTemplate, template_id), buckets)


def _texts(value) -> list:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def organization_of(subject) -> dict:
    """The organisations and units of an x509 *subject*, as ``request_summary`` shows them."""
    return {field: [str(a.value) for a in subject.get_attributes_for_oid(oid)]
            for field, oid in (('organization', x509.NameOID.ORGANIZATION_NAME),
                               ('organizational_unit', x509.NameOID.ORGANIZATIONAL_UNIT_NAME))}


def requested_key(data):
    """The key a request of the issue form names (``EC-P384``), as written when it is not one UCM knows; else None."""
    from services.template_service import _normalize_key_type_label
    from utils.key_type import parse_issue_key_type
    kind, size = data.get('key_type') or data.get('keyType'), data.get('key_size') or data.get('keySize')
    if not (kind or size or data.get('curve')):
        return None
    try:
        return _normalize_key_type_label(parse_issue_key_type(kind, size, curve=data.get('curve')))
    except ValueError:
        return ' '.join(str(v) for v in (kind, size, data.get('curve')) if v)


def others_of(names) -> list:
    """The entries of *names* that no DNS pattern can cover: every SAN but the DNS names."""
    return [n for n in names if not n.startswith(('CN:', 'DNS:'))]


def _plain(entry) -> str:
    return entry.lower().rstrip('.') if entry.startswith('DNS:') else entry


def same_names(names) -> set:
    """The entries of *names* to compare, DNS names without case nor root dot (RFC 4343); a CN that is one
    of them follows it."""
    dns = {_plain(n)[4:] for n in names if n.startswith('DNS:')}
    return {f'CN:{_plain("DNS:" + n[3:])[4:]}' if n.startswith('CN:') and _plain('DNS:' + n[3:])[4:] in dns else _plain(n)
            for n in names}


def _attributes(subject) -> set:
    """The attributes of an x509 *subject* that ``names_of`` does not write, whatever their order and string type."""
    from utils.san_parse import is_valid_san_email

    def told(a):  # an address off the mailbox syntax is none of the names
        return a.oid == x509.NameOID.COMMON_NAME or (
            a.oid == x509.NameOID.EMAIL_ADDRESS and isinstance(a.value, str) and is_valid_san_email(a.value.strip()))
    return {(a.oid, a.value) for a in subject if not told(a)}


def no_new_name(names, subject, certificate) -> bool:
    """Whether *certificate* has every entry of *names*, of any type, and every attribute of the *subject* asked for."""
    held = same_names(object_names(certificate))
    # A character that shows nothing is written as another: such a name is never told to be the same
    return (bool(names) and same_names(names) <= held and not any('\ufffd' in n for n in names)
            and subject is not None and _attributes(subject) <= _attributes(certificate.subject))


def names_covered(policy, names) -> list:
    """Those of *names* the name pattern of *policy* covers; none for a policy without a pattern, or whose rules do not read."""
    from services.policy_service import PolicyEvaluationService
    try:
        pattern = PolicyEvaluationService.dns_pattern_of(policy)
        return [n for n in names if pattern and n.startswith(('CN:', 'DNS:'))
                and PolicyEvaluationService._dns_pattern_covers(pattern, n.partition(':')[2])]
    except Exception as e:  # noqa: BLE001 - it only tells the approvers why; the policy was judged before
        logger.warning('Rules of policy %s not read: %s', policy.id, e)
        return []


def label(cn, names, covered=(), default=None):
    """The request in a few words: its name, one that brought the policy, and how many more (``+N``)."""
    values = list(dict.fromkeys(n.partition(':')[2] for n in names))
    shown = [written(cn)] if isinstance(cn, str) and cn else values[:1]
    brought = [n.partition(':')[2] for n in covered]
    if brought and not {v.casefold() for v in brought} & {v.casefold() for v in shown}:
        shown.append(brought[0])
    more = len({v.casefold() for v in values} - {v.casefold() for v in shown})
    return (', '.join(shown) + (f' +{more}' if more else '')) or default


def shown_fields(request_type, data) -> dict:
    """What may be read of a stored request: of one of the issue form, only what its approval issues.
    Until 3.12 the whole body of the operator was kept, with whatever it claimed."""
    if not isinstance(data, dict):
        return {}
    return {k: data[k] for k in CERTIFICATE_FIELDS if k in data} if request_type == 'certificate' else data


def of_request(request_type, data) -> tuple:
    """``(names, those that brought the policy, label)`` of a stored request."""
    data = data if isinstance(data, dict) else {}
    if request_type == 'certificate':
        names = form_names(data)
    else:
        names = _texts(data.get('names')) or _names_before_3_13(request_type, data)
    known = set(names)
    covered = [n for n in _texts(data.get('trigger_names')) if n in known]
    return names, covered, label(data.get('cn'), names, covered)


def _names_before_3_13(request_type, data) -> list:
    """The names of a request queued without them, read from what its approval acts on; the one it was
    queued with once that is gone. Raises when it is there and does not read."""
    from models import CA, Certificate
    from utils.row_id import row_of
    if data.get('posed_names'):
        return posed_entries(_texts(data['posed_names']))
    if data.get('csr'):
        return object_names(x509.load_pem_x509_csr(data['csr'].encode()))
    if request_type == 'csr':
        row = row_of(Certificate, data.get('csr_id'))
        if row is not None and row.csr:
            return list(dict.fromkeys(stored_names(row.csr) + form_names(data.get('extra_san') or {})))
    if request_type in ('renewal', 'revocation'):
        row = row_of(Certificate, data.get('certificate_id'))
        if row is not None and row.crt:
            return stored_names(row.crt)
    if request_type == 'ca_revocation':
        ca = row_of(CA, data.get('target_ca_id'))
        if ca is not None:
            return ca_names(ca)
    return _entries([data['cn']] if isinstance(data.get('cn'), str) else [])


def told_names(request_type, data) -> tuple:
    """``(names, label)`` of a request ``of_request`` cannot read whole: what it holds as names, and no more."""
    data = shown_fields(request_type, data)
    cn = data.get('cn') if isinstance(data.get('cn'), str) else None
    names = _entries([cn], [f'{kind}:{v}' for field, kind in _SAN_FIELDS for v in _texts(data.get(field))]
                     if request_type == 'certificate' else ())
    names = names if request_type == 'certificate' else [written(n) for n in _texts(data.get('names'))] or names
    return names, label(cn, names)


# --- the operator's body

_TEXT_FIELDS = ('cn', 'organization', 'organizational_unit', 'country', 'state', 'locality', 'email', 'cert_type',
                'key_type', 'keyType', 'curve', 'description')
_NUMBER_FIELDS = ('template_id', 'key_size', 'keySize')


def comment_error(data):
    """The refusal of an ``approval_comment`` that is not a text, or None."""
    comment = data.get('approval_comment') if isinstance(data, dict) else None
    return None if comment is None or isinstance(comment, str) else 'approval_comment must be a text'


def signing_error(data):
    """The refusal of a body that signs CSRs a field of which has not its type, or None."""
    if not isinstance(data, dict):
        return 'JSON body must be an object'
    if data.get('cert_type') is not None and not isinstance(data['cert_type'], str):
        return 'cert_type must be a text'
    template_id = data.get('template_id')
    if isinstance(template_id, bool) or not isinstance(template_id, (int, str, type(None))):
        return 'template_id must be a number'
    return comment_error(data)


def form_error(data):
    """The refusal of a body of the issue form a field of which has not its type, or None."""
    if not isinstance(data, dict):
        return 'JSON body must be an object'
    for field in _TEXT_FIELDS:
        if data.get(field) is not None and not isinstance(data[field], str):
            return f"{'key type' if field == 'key_type' else field} must be a text"
    for field in _NUMBER_FIELDS:
        if data.get(field) is not None and (
                isinstance(data[field], bool) or not isinstance(data[field], (int, str))):
            return f'{field} must be a number'
    for field, _kind in _SAN_FIELDS:
        value = data.get(field)
        if value is not None and not isinstance(value, str) and (
                not isinstance(value, list) or not all(isinstance(v, str) for v in value)):
            return f'{field} must be a list of names'
    return comment_error(data)
