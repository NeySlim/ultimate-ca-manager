"""Prefill from a file (#474): one certificate, never stored, read in the shape of a stored one's detail.

POST /api/v2/certificates/prefill answers what GET /api/v2/certificates/<id> answers once the same
certificate is imported, POST /api/v2/cas/prefill what GET /api/v2/cas/<id> answers: the issue and
creation forms map both with the same code. The issuing CA (``caref``) or the parent (``parent_id``)
is named only when the file's AKI is the SKI of a CA the caller may use; the fields that describe a
stored row (chain, revocation, counts) are null. Nothing reaches the network or the database.
"""
import base64
import json
import re

from cryptography import x509
from flask import Blueprint, request

from auth import ca_scope
from auth.unified import require_auth
from models import CA, Certificate
from utils.response import error_response, success_response

bp = Blueprint('prefill_v2', __name__)

# The limit of the decode tools: plenty for one certificate
MAX_PREFILL_BYTES = 256 * 1024
PEM_BEGIN = '-----BEGIN CERTIFICATE-----'
PEM_END = '-----END CERTIFICATE-----'
# One character class, one quantifier: linear, never backtracked
BASE64_BODY = re.compile(r'[A-Za-z0-9+/=\s]*')
NOT_ONE_CERTIFICATE = 'Send one PEM CERTIFICATE block, and nothing else'


def is_one_certificate(pem):
    """Whether *pem* is exactly one CERTIFICATE block, blank lines around it allowed."""
    text = pem.strip()
    if len(text) <= len(PEM_BEGIN) + len(PEM_END) or not text.startswith(PEM_BEGIN) or not text.endswith(PEM_END):
        return False
    body = text[len(PEM_BEGIN):-len(PEM_END)]
    return bool(body.strip()) and BASE64_BODY.fullmatch(body) is not None


class _Refused(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.response = error_response(message, status)


def _read_certificate():
    """The x509 certificate of the request's ``pem``, or _Refused."""
    if (request.content_length or 0) > 2 * MAX_PREFILL_BYTES:
        raise _Refused(f'Input too large (max {MAX_PREFILL_BYTES // 1024} KB)', 413)
    body = request.get_json(silent=True)
    pem = body.get('pem') if isinstance(body, dict) else None
    if not isinstance(pem, str) or not pem.strip():
        raise _Refused('pem is required: one PEM certificate')
    if len(pem.encode('utf-8')) > MAX_PREFILL_BYTES:
        raise _Refused(f'Input too large (max {MAX_PREFILL_BYTES // 1024} KB)', 413)
    if not is_one_certificate(pem):
        raise _Refused(NOT_ONE_CERTIFICATE)
    try:
        cert = x509.load_pem_x509_certificate(pem.encode('ascii'))
    except ValueError:
        raise _Refused('The file holds no readable certificate') from None
    from utils.certificate_readability import UnreadableCertificate, require_readable_extensions
    try:
        require_readable_extensions(cert)
    except UnreadableCertificate:
        raise _Refused('The certificate cannot be read: one of its extensions is repeated or malformed') from None
    return cert


def _usable_issuer(cert, perm):
    """The managed CA whose SKI is *cert*'s AKI and which *perm*'s scope covers, else None."""
    from utils.cert_issuer import authority_key_identifier_hex, cas_by_ski, is_self_signed
    aki = authority_key_identifier_hex(cert)
    if aki is None or is_self_signed(cert):
        return None
    scope = ca_scope.scope_of(perm)
    return next((ca for ca in cas_by_ski(aki) if ca_scope.covers(scope, ca.id)), None)


def _with_column_defaults(row):
    """*row* (never added to the session) with the scalar defaults an INSERT would give it."""
    for column in row.__table__.columns:
        default = column.default
        key = row.__mapper__.get_property_by_column(column).key
        if getattr(row, key) is None and default is not None and default.is_scalar:
            setattr(row, key, default.arg)
    return row


def _unsaved_row(model, cert, caref, **extra):
    """An unsaved *model* row holding *cert* as an import would store it."""
    from services.import_service import extract_cert_info, serialize_cert_to_pem
    info = extract_cert_info(cert)
    first_san = (info.get('san_dns') or [None])[0]
    return _with_column_defaults(model(
        descr=info['cn'] or first_san or '',
        crt=base64.b64encode(serialize_cert_to_pem(cert)).decode('ascii'),
        caref=caref, subject=info['subject'], issuer=info['issuer'], ski=info.get('ski'),
        serial_number=str(info['serial_number']),
        # Naive UTC, as a stored row reads them back
        valid_from=info['valid_from'].replace(tzinfo=None), valid_to=info['valid_to'].replace(tzinfo=None),
        **extra))


@bp.route('/api/v2/certificates/prefill', methods=['POST'])
@require_auth(['write:certificates'], ca_scoped=True)
def prefill_certificate():
    """The detail of one PEM certificate (body ``{"pem": ...}``) for the issue form; nothing is stored."""
    try:
        cert = _read_certificate()
    except _Refused as refused:
        return refused.response
    from services.import_service import extract_cert_info
    from services.compliance_service import calculate_compliance_score
    from api.v2.certificates.cert_get import RECORD_FIELDS, certificate_content
    issuer = _usable_issuer(cert, 'write:certificates')
    info = extract_cert_info(cert)
    sans = {f'san_{kind}': json.dumps(info[f'san_{kind}']) if info.get(f'san_{kind}') else None
            for kind in ('dns', 'ip', 'email', 'uri')}
    row = _unsaved_row(Certificate, cert, issuer.refid if issuer else None, aki=info.get('aki'),
                       source='import', **sans)
    data = row.to_dict()
    data.update(certificate_content(cert))
    data.update(dict.fromkeys(RECORD_FIELDS))
    data['compliance'] = calculate_compliance_score(data)
    return success_response(data=data)


# What a CA's detail says of its row, its parent's records or its chain: a file has none
_CA_RECORD = {
    'parent_candidate': None, 'revoked': False, 'revoked_at': None, 'revoke_reason': None,
    'revocation_publication': None,
    'invalidity_at': None, 'revoked_in_chain': False, 'on_hold_in_chain': False, 'certs': 0,
    'previous_certificates': [],
    'cross_certificate_count': 0, 'cross_certificate_served': False,
}


@bp.route('/api/v2/cas/prefill', methods=['POST'])
@require_auth(['write:cas'], ca_scoped=True)
def prefill_ca():
    """The detail of one PEM CA certificate (body ``{"pem": ...}``) for the creation form; nothing is stored."""
    try:
        cert = _read_certificate()
    except _Refused as refused:
        return refused.response
    from api.v2.cas.crud import ca_certificate_fields
    from utils.datetime_utils import utc_now
    # The parent is named to whoever reads it in the picker: read:cas, the picker's own list
    parent = _usable_issuer(cert, 'read:cas')
    row = _unsaved_row(CA, cert, parent.refid if parent else None, serial=0, imported_from='manual')
    # Prefetched: no parent proposal over every CA, no counts of a row that does not exist
    data = row.to_dict(file_only=True, prefetched={
        'parent_ids': {parent.refid: parent.id} if parent else {},
        'cross_totals': {}, 'cross_served': set(), 'cert_counts': {}})
    data.update(_CA_RECORD, previous_certificates=[])
    data['status'] = 'Expired' if row.valid_to is not None and row.valid_to < utc_now() else 'Active'
    data.update(ca_certificate_fields(row, 'Not Generated', 'N/A'))
    return success_response(data=data)
