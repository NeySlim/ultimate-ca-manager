"""
CSR Management Routes v2.0
/api/csrs/* - Certificate Signing Request CRUD
"""

import re
import json
import logging
import datetime
import base64
import uuid
from flask import Blueprint, request, jsonify, g, Response
from sqlalchemy import func, or_
from auth.ca_scope import (ALL, NOT_IN_SCOPE, OutOfScope, ca_filter, ca_for, certificate_for,
                           covers_certificate, hide_unreadable_related, readable_request, scope_of,
                           with_readable_related)
from auth.unified import has_permission, require_auth
from services.approval_gate import NamesApprovalConflict, PairApprovalConflict, new_request_conflict
from services.approval_names import names_of, organization_of, others_of, signing_error, stored_names
from services.cert.unique_subject import OVERRIDE_FIELD, SubjectTaken, override_requested, taken_response
from utils.response import success_response, error_response, created_response, no_content_response
from utils.row_id import row_of
from utils import notices as notices_mod
from utils.export_password import validate_export_password
from utils.export_options import FORMAT, PASSWORD, read_export_options
from utils.pagination import parse_request_pagination, parse_request_sort
from utils.dn_parse import common_names, most_specific_common_name
from utils.dn_validation import validate_dn_field
from utils.san_parse import is_valid_san_email
from utils.san_search import san_search_terms
from utils.request_names import RequestRejected
from utils.file_validation import validate_upload, CERT_EXTENSIONS
from utils.kept_keys import refuse_kept_key
from utils.sanitize import content_disposition
from models import db, Certificate, CA
from models.ca_parent_lock import ParentGone
from utils.ca_serial_counter import IssuerGone
from services.ca.ca_signing import IssuerWithdrawn
from services.cert.mixins.csr import CSRGone
from services.cabf.context import requested_validity
from services.cert_service import CertificateService
from services.cert.mixins.csr import RelatedSignerError
from services.deletion_blockers import parse_bulk_ids
from services.policy_service import PolicyViolation
from utils.csr_extensions import csr_extensions, requested_extensions
from utils.custom_extensions import TemplateConfigError
from fips_mode import FipsRestricted
from utils import key_algorithms
from utils.csr_diagnostics import weak_csr_hash_error
from services import compromised_keys
from services.compromised_keys import CompromisedKey
from utils.key_type import unsignable_csr_key
from utils.san_parse import (general_names_from_buckets, parse_extra_san_payload,
                             san_buckets_from_general_names)
from services.audit_service import AuditService
from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from security.encryption import encrypt_private_key
from utils.signing_ca import chain_refusal
from utils.validity import (MIN_VALIDITY_SECONDS, days_rule, ValidityOutOfRange,
                            SECONDS_PER_DAY, coerce_validity_days, days_view, format_duration,
                            requested_seconds, validity_days_in_range)
from utils.datetime_utils import utc_now
from utils.db_transaction import safe_commit
from utils.sqlite_wait import BUSY_MESSAGE, is_locked, locked_refusal
from utils.cert_status import (
    awaits_certificate, pending_requests, signed_requests)
from services.import_service import KeyPasswordError, load_import_private_key
from utils.key_codec import MalformedKey, private_key_to_pem
from utils.algorithm_refusal import UnsupportedForKeyAlgorithm
from utils.certificate_readability import MAX_CERTIFICATE_BYTES, TOO_LARGE
from utils.signature_check import csr_signature_valid

bp = Blueprint('csrs_v2', __name__)
logger = logging.getLogger(__name__)


def _username():
    return getattr(getattr(g, 'current_user', None), 'username', None)


def _pending(query=None):
    """Pending requests the caller may read: all of them, or for a limited holder its own."""
    return pending_requests(query, scope=scope_of('read:csrs'), owner=_username())


def _signing_ca(ca):
    """The CA a signature uses, reached by both rights the signing routes ask (404 or 403 else).
    Once write:certificates reaches it the CA is known to the caller: write:csrs refuses with 403."""
    ca = ca_for(ca, 'write:certificates')
    try:
        return ca_for(ca, 'write:csrs')
    except OutOfScope:
        raise OutOfScope(403, NOT_IN_SCOPE) from None


def _ca_by_id_or_refid(ca_id):
    """A CA by numeric id or refid; a string is never compared against the
    integer column (PostgreSQL refuses it where SQLite finds nothing)."""
    if ca_id is None or ca_id == '':
        return None
    if isinstance(ca_id, int) or str(ca_id).isdecimal():
        return row_of(CA, ca_id)
    return CA.query.filter_by(refid=str(ca_id)).first()

# Backend cert_type values that produce a CA record with signing authority.
# Signing one of these is a CA-management action and requires 'write:cas'.
_CA_CERT_TYPES = frozenset({'intermediate_ca'})

# Longest search term the CSR lists accept; anything longer is cut, so a
# client cannot make every row run against an arbitrarily long LIKE pattern
_MAX_SEARCH_LEN = 200


def _request_search_term():
    """The ``search`` query argument, trimmed and bounded."""
    return (request.args.get('search', '') or '').strip()[:_MAX_SEARCH_LEN]


def _apply_request_search(query, search, include_signer=False):
    """Filter a CSR listing by a free-text term (LIKE wildcards escaped).

    Matches the subject, alternative names, description and requester -- same
    contract as the certificates list, so paginated consumers can search server-side (#294).
    With ``include_signer`` it also matches the signing CA's name, which the
    history table shows as "Signed By".
    """
    if not search:
        return query
    safe_search = search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    pattern = f'%{safe_search}%'
    conditions = [
        Certificate.subject.ilike(pattern, escape='\\'),
        Certificate.descr.ilike(pattern, escape='\\'),
        Certificate.created_by.ilike(pattern, escape='\\'),
        *san_search_terms(search),
    ]
    if include_signer:
        signer_refids = db.session.query(CA.refid).filter(CA.descr.ilike(pattern, escape='\\'))
        conditions.append(Certificate.caref.in_(signer_refids))
        # Also the issuer DN, which is what a row shows once its CA is gone
        conditions.append(Certificate.issuer.ilike(pattern, escape='\\'))
    return query.filter(or_(*conditions))


# Table column key -> column the CSR lists may sort on. Only these: the
# client's value never names a column directly
_SORT_COLUMNS = {
    # A generated request stores no subject_cn, an imported one only with a CN
    'cn': func.coalesce(Certificate.subject_cn, Certificate.descr),
    'created_at': Certificate.created_at,
    'id': Certificate.id,
    'key_type': Certificate.key_algo,
    'requester': Certificate.created_by,
    'signed_at': Certificate.valid_from,
    'valid_to': Certificate.valid_to,
}


def _apply_request_sort(query):
    """Order a CSR listing by ``sort_by``/``sort_order``, newest first by default;
    the id ends the order so a row never appears on two pages."""
    sort = parse_request_sort(_SORT_COLUMNS, ('created_at', 'desc'), tiebreak=Certificate.id)
    return query.order_by(*sort.clauses)


@bp.route('/api/v2/csrs', methods=['GET'])
@require_auth(['read:csrs'], ca_scoped=True)
def list_csrs():
    """List all pending CSRs (Certificates with no crt)"""
    page, per_page = parse_request_pagination(default_per_page=20)
    search = _request_search_term()

    # Requests still awaiting their certificate. The exact complement of the
    # certificates list, so a record shows up in one or the other, never in
    # both and never in neither
    query = _apply_request_sort(_apply_request_search(_pending(), search))

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    
    data = []
    for cert in pagination.items:
        # Convert DB model to frontend friendly format
        item = cert.to_dict()
        item['status'] = 'Pending'
        item['cn'] = cert.common_name
        item['department'] = cert.organizational_unit
        item['sans'] = cert.san_dns_list
        item['key_type'] = cert.key_type
        item['requester'] = cert.created_by
        data.append(item)
    hide_unreadable_related(pagination.items, data)

    return success_response(
        data=data,
        meta={
            'total': pagination.total,
            'page': page,
            'per_page': per_page,
            'pages': pagination.pages
        }
    )
def _csr_identity(cert):
    """``(common_names, dns_names, key_label)`` a policy scopes a stored request by, or raises ValueError."""
    from cryptography import x509 as _x509
    from cryptography.x509.oid import ExtensionOID as _ExtOID
    csr_obj = _x509.load_pem_x509_csr(base64.b64decode(cert.csr))
    unsignable = unsignable_csr_key(csr_obj)
    if unsignable:
        raise ValueError(unsignable)
    try:
        csr_dns = list(requested_extensions(csr_obj).get_extension_for_oid(
            _ExtOID.SUBJECT_ALTERNATIVE_NAME).value.get_values_for_type(_x509.DNSName))
    except _x509.ExtensionNotFound:
        csr_dns = []
    from services.policy_service import key_label_for_public_key
    return common_names(csr_obj.subject), csr_dns, key_label_for_public_key(csr_obj.public_key())


def _san_type_refusal(cert, template_id, extra_san=None):
    """Refusal when the request's or the added names hold a SAN type the template refuses."""
    from models.certificate_template import CertificateTemplate
    from services.template_service import allowed_san_types, san_type_of, san_type_refusal, SAN_TYPE_BUCKETS
    template = db.session.get(CertificateTemplate, template_id) if template_id else None
    allowed = allowed_san_types(template) if template is not None else None
    if allowed is None:
        return None
    from cryptography import x509 as _x509
    raw = cert.csr if cert.csr.startswith('-----BEGIN') else base64.b64decode(cert.csr).decode()
    try:
        names = list(requested_extensions(_x509.load_pem_x509_csr(raw.encode())).get_extension_for_class(
            _x509.SubjectAlternativeName).value)
    except _x509.ExtensionNotFound:
        names = []
    except RequestRejected as e:
        return str(e)
    types = [san_type_of(n) for n in names]
    types += [t for t, key in SAN_TYPE_BUCKETS.items() if (extra_san or {}).get(key)]
    return san_type_refusal(allowed, types, template.name)


def _policy_rule_refusal(ca, cert, template_id, validity_seconds, extra_dns=(), whole_days=False):
    """Issuance policy rules (#335) applied to a stored request. Shared by the
    unit and bulk Sign CSR routes.

    Returns ``(refusal, validity_seconds, notices)``: the validity capped by the
    applicable policies, in seconds (#477), and notices naming the policy that
    shortened it and the advisories that apply, so a signature honoured on other
    terms than the ones asked for says so."""
    try:
        from services.policy_service import PolicyEvaluationService
        csr_cns, csr_dns, key_label = _csr_identity(cert)
        csr_dns = csr_dns + [d for d in extra_dns if d not in csr_dns]
        requested = validity_seconds
        policies = PolicyEvaluationService.applicable_policies(ca.id, template_id, csr_cns, csr_dns)
        advisories = []
        # A CA is judged in days: a cap under one day is refused, never applied
        unit = {'validity_days': validity_seconds // SECONDS_PER_DAY} if whole_days else {
            'validity_seconds': validity_seconds}
        violations, granted, capped_by = PolicyEvaluationService.enforce_rules(
            policies, key_type=key_label, dns_name_count=len(set(csr_dns)),
            signer=ca, notices=advisories,
            context={'operation': 'csr', 'subject': csr_cns[0] if csr_cns else None, 'ca_id': ca.id}, **unit)
        validity_seconds = granted * SECONDS_PER_DAY if whole_days else granted
    except (ValueError, TypeError) as e:
        return f'Invalid CSR: {e}', validity_seconds, None
    if violations:
        return 'Policy violation: ' + '; '.join(violations), validity_seconds, None
    notice = None
    if capped_by and validity_seconds < requested:
        notice = notices_mod.duration_shortened(
            requested, validity_seconds,
            notices_mod.policy_duration_reason(capped_by, validity_seconds))
    return None, validity_seconds, notices_mod.collect(notice, advisories)


def _no_expiry_refusal(ca, granted, probe, signs_ca=False):
    """Why *ca* cannot sign without expiry, or the policy that capped *probe* to *granted* (#497);
    a sub-CA is refused as one, BR 6.3.2 covering subscriber certificates only."""
    from utils import no_expiry as no_expiry_mod
    ca_cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
    what = 'parent CA' if signs_ca else 'issuing CA'
    return (no_expiry_mod.issuer_refusal(ca_cert.not_valid_after_utc, ca, what)
            or ('A policy caps the validity: a certificate without expiry is refused' if granted < probe else None))


def _no_expiry_probe(whole_days):
    from utils import no_expiry as no_expiry_mod
    probe = no_expiry_mod.policy_probe_seconds()
    return probe - probe % SECONDS_PER_DAY if whole_days else probe


def _validity_request_data(seconds):
    """The duration an approval stores: the days, and the exact seconds when not whole days."""
    data = {'validity_days': days_view(seconds)}
    if seconds % SECONDS_PER_DAY:
        data['validity_seconds'] = seconds
    return data


def _validity_words(seconds):
    return f'{seconds // SECONDS_PER_DAY} days' if seconds % SECONDS_PER_DAY == 0 else format_duration(seconds)


def _ca_clamped_validity(ca, validity_seconds):
    """``(seconds, notice, refusal)`` with the validity within the issuing CA's own: whole days
    stay whole days as they always did; an exact duration (#477) is clamped to the second."""
    ca_cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
    ca_exp = ca_cert.not_valid_after_utc.replace(tzinfo=None)
    left = ca_exp - utc_now()
    if validity_seconds % SECONDS_PER_DAY == 0:
        if left.days < 1:
            return validity_seconds, None, 'CA is expired'
        granted = min(validity_seconds, left.days * SECONDS_PER_DAY)
    else:
        left_seconds = int(left.total_seconds())
        if left_seconds < MIN_VALIDITY_SECONDS:
            return validity_seconds, None, (f'The issuing CA certificate expires in {max(0, left_seconds)} '
                                            f'second(s): a certificate must stay valid at least '
                                            f'{MIN_VALIDITY_SECONDS} seconds')
        granted = min(validity_seconds, left_seconds)
    notice = (notices_mod.duration_shortened(validity_seconds, granted, notices_mod.issuer_expiry_reason(ca_exp))
              if granted < validity_seconds else None)
    return granted, notice, None


def _malformed_request_refusal(cert, cert_type, template_id=None):
    """The trunk's refusal of the request's subject and names, given before an
    approval is queued for a signing that would fail."""
    try:
        _names_of(x509.load_pem_x509_csr(base64.b64decode(cert.csr)), cert_type, template_id)
    except (RequestRejected, PolicyViolation) as e:
        return str(e)
    return None


def _names_of(csr_obj, cert_type, template_id=None, extra_san=None):
    """SAN entries the Sign CSR route's signature gives *csr_obj*, by the signature's own rule;
    raises its refusal (RequestRejected, PolicyViolation)."""
    from models.certificate_template import CertificateTemplate
    from services.trust_store.csr_operations_mixin import certificate_names
    template = db.session.get(CertificateTemplate, template_id) if template_id else None
    return certificate_names(csr_obj, cert_type, san_template=template,
                             extra_san=general_names_from_buckets(extra_san) if extra_san else None).sans


# The Sign CSR form's certificate types, as the signature names them
_SIGN_CERT_TYPES = {
    'server': 'server_cert',
    'client': 'client_cert',
    'combined': 'combined_cert',
    'code_signing': 'code_signing',
    'email': 'email_cert',
    'intermediate_ca': 'intermediate_ca',
}


def _ca_signing_refusal(backend_cert_type, extra_san):
    """``(message, status)`` refusing a signature as a CA certificate with added names, or
    without write:cas: minting a CA is a CA-management action (same right as POST /cas)."""
    if backend_cert_type not in _CA_CERT_TYPES:
        return None
    if extra_san:
        return 'Names cannot be added when signing a CA certificate', 400
    if not has_permission('write:cas', getattr(g, 'permissions', []) or []):
        return 'Signing a CSR as an intermediate CA requires the write:cas permission', 403
    return None


def _names_shown(cert, cert_type, template_id, extra_san):
    """The names the signature would give, for the approver; those of the CSR when it would refuse them."""
    try:
        csr_obj = x509.load_pem_x509_csr(base64.b64decode(cert.csr))
        return names_of(csr_obj.subject, _names_of(csr_obj, cert_type, template_id, extra_san))
    except (RequestRejected, PolicyViolation, ValueError, TypeError):
        return stored_names(cert.csr) + names_of(x509.Name([]), general_names_from_buckets(extra_san or {}))


def _refuse_compromised_key(cert):
    """CompromisedKey when the key of the stored request was revoked as compromised."""
    compromised_keys.refuse_compromised_csr(x509.load_pem_x509_csr(base64.b64decode(cert.csr)))


def _approval_for_csr(user, ca, cert, data, validity_seconds, cert_type, extra_ekus, validity_notice=None,
                      extra_san=None, custom_extensions=None, override=False, no_expiry=False):
    """Queue the signing for approval when a policy requires it: ``(policy,
    approval)`` or ``(None, None)``. Raises on evaluation error."""
    from services.approval_gate import queue_if_approval_required
    csr_cns, csr_dns, _key = _csr_identity(cert)
    subject = x509.load_pem_x509_csr(base64.b64decode(cert.csr)).subject
    extra_dns = (extra_san or {}).get('san_dns') or []
    csr_dns = csr_dns + [d for d in extra_dns if d not in csr_dns]
    names = _names_shown(cert, cert_type, data.get('template_id'), extra_san)
    return queue_if_approval_required(
        user, ca_id=ca.id, template_id=data.get('template_id'), cn=csr_cns, san_list=csr_dns,
        others=others_of(names), request_type='csr',
        request_data={
            'csr_id': cert.id, 'ca_id': ca.id, 'ca_refid': ca.refid, 'cn': csr_cns[0] if csr_cns else None,
            'names': names, 'cert_type': cert_type,
            **_validity_request_data(validity_seconds), 'extra_ekus': extra_ekus,
            'template_id': data.get('template_id'), **organization_of(subject),
            # Names added to the request's own (#389), signed as approved
            'extra_san': extra_san,
            'custom_extensions': custom_extensions or [],
            # The duration was already capped by policy: the approver is told
            'validity_notice': validity_notice or None,
            # A typed duration is refused beyond the CA/Browser Forum maximum on replay, as directly
            'validity_explicit': 'validity_days' in data or 'validity_seconds' in data,
            # The requester's override of a taken unique subject, shown to the approver
            OVERRIDE_FIELD: override,
            **({'no_expiry': True} if no_expiry else {}),
        },
        comment=data.get('approval_comment'),
    )




@bp.route('/api/v2/csrs/history', methods=['GET'])
@require_auth(['read:csrs'], ca_scoped=True)
def list_csrs_history():
    """List all signed CSRs (Certificates that had a CSR and now have crt)"""
    
    page, per_page = parse_request_pagination(default_per_page=20)
    search = _request_search_term()

    # Requests that have received their certificate
    scope = scope_of('read:csrs')
    query = _apply_request_sort(
        _apply_request_search(signed_requests(scope=scope), search, include_signer=True))
    
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    
    # Build CA lookup for names: a limited holder sees the name of a CA it may read
    cas_query = CA.query if scope is ALL else CA.query.filter(CA.id.in_(sorted(scope)), ca_filter('read:cas'))
    cas = {ca.refid: ca for ca in cas_query.all()}
    
    data = []
    for cert in pagination.items:
        item = cert.to_dict()
        item['status'] = 'Signed'
        item['cn'] = cert.common_name
        item['department'] = cert.organizational_unit
        item['sans'] = cert.san_dns_list
        item['key_type'] = cert.key_type
        item['requester'] = cert.created_by
        
        # Add CA info
        if cert.caref and cert.caref in cas:
            ca = cas[cert.caref]
            item['signed_by'] = ca.descr
            item['signed_by_id'] = ca.id
        else:
            item['signed_by'] = cert.issuer_name or 'Unknown CA'
            
        item['signed_at'] = cert.valid_from
        data.append(item)
    hide_unreadable_related(pagination.items, data)
    
    return success_response(
        data=data,
        meta={
            'total': pagination.total,
            'page': page,
            'per_page': per_page,
            'pages': pagination.pages
        }
    )

@bp.route('/api/v2/csrs/<int:csr_id>', methods=['GET'])
@require_auth(['read:csrs'], ca_scoped=True)
def get_csr(csr_id):
    """Get CSR details"""
    cert = readable_request(csr_id)
    if not cert.csr:
        return error_response('CSR not found', 404)
    
    data = cert.to_dict(include_private=False)
    hide_unreadable_related([cert], [data])
    # Decode CSR PEM for display
    if cert.csr:
        try:
            data['csr_pem'] = base64.b64decode(cert.csr).decode('utf-8')
        except Exception:
            data['csr_pem'] = cert.csr
    data['other_extensions'] = _csr_other_extensions(cert.csr)
    
    return success_response(data=data)


def _csr_other_extensions(stored):
    """The extensions of a request outside those the certificate details show in a section."""
    from utils.cert_extensions import SHOWN_EXTENSION_OIDS
    from utils.custom_extensions import describe_other_extensions
    try:
        pem = stored.encode() if stored.startswith('-----BEGIN') else base64.b64decode(stored)
        return describe_other_extensions(csr_extensions(x509.load_pem_x509_csr(pem)), SHOWN_EXTENSION_OIDS)
    except (ValueError, TypeError, x509.DuplicateExtension):
        return []

@bp.route('/api/v2/csrs', methods=['POST'])
@require_auth(['write:csrs'], ca_scoped=True)
def create_csr():
    """Create a new CSR"""
    data = request.json
    if not data or not data.get('cn'):
        return error_response('Common Name (cn) is required', 400)
    
    try:
        # Map frontend data to service arguments
        country = (data.get('country') or '').upper() or None
        dn = {'CN': data['cn']}
        if data.get('department'):
            dn['OU'] = data['department']
        if data.get('organization'):
            dn['O'] = data['organization']
        if country:
            dn['C'] = country
        for key, field in (('state', 'ST'), ('locality', 'L')):
            if data.get(key):
                dn[field] = data[key]
        # emailAddress is an IA5String (RFC 2985 5.2.1): an ASCII address or nothing
        email = data.get('email')
        if email not in (None, ''):
            if not isinstance(email, str):
                return error_response('email must be a string', 400)
            email = email.strip()
            if email and not is_valid_san_email(email):
                return error_response(f'Invalid email address: {email}', 400)
            if email:
                dn['email'] = email
        
        # Validate DN fields
        for field, value in dn.items():
            is_valid, error = validate_dn_field(field, value)
            if not is_valid:
                return error_response(error, 400)
            
        # Parse key type (Frontend: "RSA <bits>", "EC P-256", etc.)
        from utils.key_type import parse_csr_key_type
        from utils.issuance_defaults import default_issue_key_type
        try:
            key_type = parse_csr_key_type(
                data.get('key_type') or key_algorithms.get(default_issue_key_type()).display)
        except FipsRestricted:
            raise
        except ValueError as exc:
            return error_response(str(exc), 400)

        # RFC 9763: the id of a certificate A whose stored key signs a relatedCertRequest
        related_to = data.get('related_to')
        if related_to is not None and (isinstance(related_to, bool) or not isinstance(related_to, int)
                                       or related_to < 1):
            return error_response('related_to must be a certificate id', 400)
        # Signing with A's stored key is a use of that key: gated like its export
        if related_to is not None and not scope_of('read:private_keys'):
            return error_response(
                "Signing with the related certificate's private key requires the "
                'read:private_keys permission', 403)
        # A readable (else not found, as an absent id) and, keys held on some CAs, its key in reach
        if related_to is not None and (scope_of('read:private_keys') is not ALL
                                       or scope_of('read:certificates') is not ALL):
            related = certificate_for(related_to, 'read:certificates')
            if not covers_certificate(related, 'read:private_keys'):
                return error_response(NOT_IN_SCOPE, 403)
        # A kept key (an RA's) signs nothing outside its own use, relatedCertRequest included
        if related_to is not None:
            from utils.kept_keys import RELATED, kept_message
            kept = kept_message(db.session.get(Certificate, related_to), RELATED)
            if kept:
                return error_response(kept, 403)

        # Parse SANs - frontend sends ["DNS:example.com", "IP:1.2.3.4", ...]
        from utils.san_parse import parse_csr_san_entries
        san_buckets, san_error = parse_csr_san_entries(data.get('sans', []))
        if san_error:
            return error_response(san_error, 400)

        # The record keeps this description once signed and the certificates
        # list shows it as the certificate's name, so it is the CN, not a
        # "CSR for <CN>" wording that outlives the request (#342)
        cert = CertificateService.generate_csr(
            descr=data['cn'],
            dn=dn,
            key_type=key_type,
            san_dns=san_buckets['san_dns'] or None,
            san_ip=san_buckets['san_ip'] or None,
            san_email=san_buckets['san_email'] or None,
            san_uri=san_buckets['san_uri'] or None,
            san_upn=san_buckets['san_upn'] or None,
            username=getattr(g, 'current_user', None) and g.current_user.username or 'system',
            related_to=related_to,
        )
        
        AuditService.log_action(
            action='csr_create',
            resource_type='csr',
            resource_id=str(cert.id),
            resource_name=data['cn'],
            details=f'Created CSR for: {data["cn"]}',
            success=True
        )
        
        cert_dict = cert.to_dict()
        from services.webhook_service import emit_csr_submitted
        emit_csr_submitted(cert_dict, actor=g.current_user.username)

        return created_response(
            data=cert_dict,
            message='CSR created successfully'
        )
    except (FipsRestricted, OutOfScope):
        raise
    except RelatedSignerError as e:
        return error_response(str(e), 400)
    except Exception as e:
        logger.error(f"Failed to create CSR: {e}")
        return error_response('Failed to create CSR', 500)


@bp.route('/api/v2/csrs/upload', methods=['POST'])
@require_auth(['write:csrs'], ca_scoped=True)
def upload_csr():
    """
    Upload CSR from JSON body with PEM content
    
    JSON body:
        pem: PEM-encoded CSR content
        name: Optional display name
    """
    
    data = request.get_json(silent=True)
    if not data or not data.get('pem'):
        return error_response('PEM content required', 400)

    pem_raw = data['pem']
    if isinstance(pem_raw, str):
        if len(pem_raw) > 65536:
            return error_response('CSR PEM too large (max 64KB)', 413)
        csr_pem = pem_raw.encode('utf-8')
    else:
        csr_pem = pem_raw
    name = data.get('name', '')

    try:
        # Parse CSR
        try:
            csr = x509.load_pem_x509_csr(csr_pem, default_backend())
        except (ValueError, TypeError) as e:
            return error_response(f'Invalid CSR PEM: {e}', 400)

        unsignable = unsignable_csr_key(csr)
        if unsignable:
            return error_response(unsignable, 400)
        # RFC 2986 §2.2: verify CSR signature
        if not csr_signature_valid(csr):
            return error_response(weak_csr_hash_error(csr) or 'CSR has invalid signature', 400)
        
        # Extract subject info
        subject = csr.subject
        cn = None
        org = None
        ou = None
        
        for attr in subject:
            if attr.oid == x509.oid.NameOID.COMMON_NAME:
                cn = attr.value
            elif attr.oid == x509.oid.NameOID.ORGANIZATION_NAME:
                org = attr.value
            elif attr.oid == x509.oid.NameOID.ORGANIZATIONAL_UNIT_NAME:
                ou = attr.value
        
        # Build subject string
        subject_parts = []
        if cn:
            subject_parts.append(f"CN={cn}")
        if org:
            subject_parts.append(f"O={org}")
        if ou:
            subject_parts.append(f"OU={ou}")
        subject_str = ", ".join(subject_parts) if subject_parts else "Unknown"
        
        # Extract SANs from CSR; a request no CA could sign is refused here
        san_dns, san_ip, san_email, san_uri = [], [], [], []
        try:
            requested = requested_extensions(csr)
        except RequestRejected as e:
            return error_response(str(e), 400)
        try:
            san_ext = requested.get_extension_for_oid(x509.oid.ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
            for name_entry in san_ext.value:
                if isinstance(name_entry, x509.DNSName):
                    san_dns.append(name_entry.value)
                elif isinstance(name_entry, x509.IPAddress):
                    san_ip.append(str(name_entry.value))
                elif isinstance(name_entry, x509.RFC822Name):
                    san_email.append(name_entry.value)
                elif isinstance(name_entry, x509.UniformResourceIdentifier):
                    san_uri.append(name_entry.value)
        except x509.ExtensionNotFound:
            pass
        
        # Create Certificate record with CSR (pending)
        new_cert = Certificate(
            refid=str(uuid.uuid4()),
            descr=name or cn or 'Uploaded CSR',
            subject=subject_str,
            subject_cn=cn,
            csr=base64.b64encode(csr_pem).decode('utf-8'),
            crt=None,
            prv=None,
            san_dns=json.dumps(san_dns) if san_dns else None,
            san_ip=json.dumps(san_ip) if san_ip else None,
            san_email=json.dumps(san_email) if san_email else None,
            san_uri=json.dumps(san_uri) if san_uri else None,
            source='upload',
            created_by=g.current_user.username
        )
        
        db.session.add(new_cert)
        ok, err = safe_commit(logger, "Failed to upload CSR")
        if not ok:
            return err

        # Audit log
        AuditService.log_action(
            action='csr_uploaded',
            resource_type='csr',
            resource_id=new_cert.id,
            resource_name=cn,
            details=f'CSR uploaded: {subject_str}'
        )

        # Return CSR-friendly format
        result = new_cert.to_dict()
        from services.webhook_service import emit_csr_submitted
        emit_csr_submitted(dict(result), actor=g.current_user.username)
        result['status'] = 'Pending'
        result['cn'] = cn
        result['department'] = ou

        return created_response(
            data=result,
            message='CSR uploaded successfully'
        )
    except Exception as e:
        logger.error(f"Failed to upload CSR: {e}")
        return error_response('Failed to upload CSR', 500)


@bp.route('/api/v2/csrs/import', methods=['POST'])
@require_auth(['write:csrs'], ca_scoped=True)
def import_csr():
    """
    Import CSR from file OR pasted PEM content
    
    Form data:
        file: CSR file (optional if pem_content provided)
        pem_content: Pasted PEM content (optional if file provided)
        name: Optional display name
    """
    
    # Get CSR data from file or pasted content
    csr_pem = None
    
    if 'file' in request.files and request.files['file'].filename:
        file = request.files['file']
        try:
            csr_pem, _ = validate_upload(file, CERT_EXTENSIONS)
        except ValueError as e:
            logger.warning(f"CSR upload validation error: {e}")
            return error_response('Invalid file upload', 400)
    elif request.form.get('pem_content'):
        csr_pem = request.form.get('pem_content').encode('utf-8')
    else:
        return error_response('No file or PEM content provided', 400)
    
    name = request.form.get('name', '')
    
    try:
        # Parse CSR
        try:
            csr = x509.load_pem_x509_csr(csr_pem, default_backend())
        except (ValueError, TypeError) as e:
            return error_response(f'Invalid CSR PEM: {e}', 400)
        if len(csr.tbs_certrequest_bytes) > MAX_CERTIFICATE_BYTES:
            return error_response(f'The CSR cannot be imported: {TOO_LARGE}', 413)

        unsignable = unsignable_csr_key(csr)
        if unsignable:
            return error_response(unsignable, 400)
        # RFC 2986 §2.2: verify CSR signature
        if not csr_signature_valid(csr):
            return error_response(weak_csr_hash_error(csr) or 'CSR has invalid signature', 400)
        
        # Extract subject info
        subject = csr.subject
        cn = None
        org = None
        ou = None
        
        for attr in subject:
            if attr.oid == x509.oid.NameOID.COMMON_NAME:
                cn = attr.value
            elif attr.oid == x509.oid.NameOID.ORGANIZATION_NAME:
                org = attr.value
            elif attr.oid == x509.oid.NameOID.ORGANIZATIONAL_UNIT_NAME:
                ou = attr.value
        
        # Build subject string
        subject_str = subject.rfc4514_string()
        
        # Extract SANs if present
        san_dns = []
        san_ip = []
        san_email = []
        san_uri = []
        try:
            requested = requested_extensions(csr)
        except RequestRejected as e:
            return error_response(str(e), 400)
        try:
            san_ext = requested.get_extension_for_oid(x509.oid.ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
            for name_entry in san_ext.value:
                if isinstance(name_entry, x509.DNSName):
                    san_dns.append(name_entry.value)
                elif isinstance(name_entry, x509.IPAddress):
                    san_ip.append(str(name_entry.value))
                elif isinstance(name_entry, x509.RFC822Name):
                    san_email.append(name_entry.value)
                elif isinstance(name_entry, x509.UniformResourceIdentifier):
                    san_uri.append(name_entry.value)
        except x509.ExtensionNotFound:
            pass
        
        # Create Certificate record with CSR
        refid = str(uuid.uuid4())
        cert = Certificate(
            refid=refid,
            descr=name or cn or 'Imported CSR',
            csr=base64.b64encode(csr_pem).decode('utf-8'),
            crt=None,  # Not signed yet
            subject=subject_str,
            subject_cn=cn,
            san_dns=json.dumps(san_dns) if san_dns else None,
            san_ip=json.dumps(san_ip) if san_ip else None,
            san_email=json.dumps(san_email) if san_email else None,
            san_uri=json.dumps(san_uri) if san_uri else None,
            created_by=g.current_user.username,
            created_at=utc_now()
        )
        
        db.session.add(cert)
        ok, err = safe_commit(logger, "Import failed")
        if not ok:
            return err

        # Audit log
        AuditService.log_action(
            action='csr_imported',
            resource_type='csr',
            resource_id=cert.id,
            resource_name=cert.descr,
            details=f'Imported CSR: {cert.descr}',
            success=True
        )

        cert_dict = cert.to_dict()
        from services.webhook_service import emit_csr_submitted
        emit_csr_submitted(cert_dict, actor=g.current_user.username)

        return created_response(
            data=cert_dict,
            message=f'CSR "{cert.descr}" imported successfully'
        )

    except Exception as e:
        logger.error(f"CSR Import Error: {e}", exc_info=True)
        return error_response('Import failed', 500)

@bp.route('/api/v2/csrs/<int:csr_id>/resubmit', methods=['POST'])
@require_auth(['write:csrs', 'read:certificates'], ca_scoped=True)
def resubmit_csr(csr_id):
    """Put a signed request back in the pending list to be signed again (#389).

    A device that keeps its key, such as a smart card, often cannot produce
    the request twice. The new row carries the same request, and the key when
    the server holds it; the certificate already issued is left untouched.
    """
    # Readable both as a request and as a certificate, and within the caller's write:csrs
    signed = readable_request(csr_id, 'write:csrs', not_found='Signed request not found')
    certificate_for(csr_id, 'read:certificates', not_found='Signed request not found')
    if not signed.csr or not signed.crt:
        return error_response('Signed request not found', 404)
    # The copied key becomes the caller's own pending one: an account limited to some CAs never
    # moves a key that read:private_keys does not give it on the signing CA; a global write:csrs
    # holder without read:private_keys keeps resubmitting with the key (#389)
    keys = scope_of('read:private_keys')
    limited = bool(keys) or scope_of('write:csrs') is not ALL
    if signed.prv and keys is not ALL and limited and not covers_certificate(signed, 'read:private_keys'):
        return error_response(NOT_IN_SCOPE, 403)

    # The copy would be a pending request, whose key is exported like any other
    kept = refuse_kept_key(signed) if signed.prv else None
    if kept:
        return kept

    # Already waiting to be signed again: answer with that row
    waiting = _pending().filter(Certificate.csr == signed.csr).first()
    if waiting is not None:
        return success_response(data=waiting.to_dict(), message='Request already pending')

    try:
        csr = x509.load_pem_x509_csr(base64.b64decode(signed.csr), default_backend())
        try:
            names = csr_extensions(csr).get_extension_for_oid(
                x509.oid.ExtensionOID.SUBJECT_ALTERNATIVE_NAME).value
        except x509.ExtensionNotFound:
            names = []
    except (ValueError, TypeError) as e:
        logger.warning(f"Stored request {csr_id} cannot be read: {e}")
        return error_response('The stored request cannot be read', 400)

    buckets = san_buckets_from_general_names(names)
    row = Certificate(
        refid=str(uuid.uuid4()),
        descr=signed.descr,
        csr=signed.csr,
        crt=None,
        prv=signed.prv,
        subject=csr.subject.rfc4514_string(),
        subject_cn=most_specific_common_name(csr.subject),
        **{key: json.dumps(values) if values else None for key, values in buckets.items()},
        # Signed here by an operator, whatever protocol issued the original:
        # an inherited 'acme' would hide it from expiry alerts and renewals
        source='manual' if signed.prv else 'upload',
        created_by=getattr(g.current_user, 'username', 'system'),
    )
    db.session.add(row)
    ok, err = safe_commit(logger, "Failed to resubmit request")
    if not ok:
        return err

    AuditService.log_action(
        action='csr_resubmitted',
        resource_type='csr',
        resource_id=row.id,
        resource_name=row.descr,
        details=f'Request of certificate {signed.id} pending again as request {row.id}',
        success=True,
    )
    from services.webhook_service import emit_csr_submitted
    emit_csr_submitted(row.to_dict(), actor=g.current_user.username)
    return created_response(data=row.to_dict(), message='Request pending again')


EXPORT_OPTIONS = {'format': FORMAT, 'password': PASSWORD}


@bp.route('/api/v2/csrs/<int:csr_id>/export', methods=['GET', 'POST'])
@require_auth(['read:csrs'], ca_scoped=True)
def export_csr(csr_id):
    """
    Export the CSR as a PEM file, or its private key with format=key.

    The key of a CSR generated here was reachable only on disk: the
    certificate export refuses a record with no certificate yet, which is
    exactly the state of a CSR awaiting an external CA (#341). The key
    export is gated like the certificate one (read:private_keys); an
    optional password (POST JSON only, never the query string) returns the
    key as encrypted PKCS#8.
    """
    
    cert = readable_request(csr_id)
    if not cert.csr:
        return error_response('CSR not found', 404)

    # A GET may fetch the key in clear, with no password anywhere in the request
    opts, refused = read_export_options(EXPORT_OPTIONS, ('csr', 'key'), 'CSR')
    if refused:
        return refused
    export_format = opts.get('format', 'csr')
    password = opts.get('password') or None
    # A HEAD would decrypt and audit a key it never sends
    if export_format == 'key' and request.method not in ('GET', 'POST'):
        return error_response('A key export is a GET or a POST', 400)

    if export_format == 'key':
        if not scope_of('read:private_keys'):
            return error_response(
                'Private key export requires the read:private_keys permission', 403
            )
        # Held on some CAs: the signing CA's for a signed request, the author's own pending one
        if scope_of('read:private_keys') is not ALL:
            readable_request(csr_id, 'read:private_keys')
        kept = refuse_kept_key(cert)
        if kept:
            return kept
        # An empty password means an unencrypted key; any other must follow the shared rule
        pw_err = validate_export_password(password, allow_empty=True)
        if pw_err:
            return error_response(pw_err, 400)
        if not cert.prv:
            return error_response('CSR has no private key', 400)
        try:
            from utils.key_codec import load_pem_bytes
            key_pem = load_pem_bytes(cert.prv, context=f"CSR {cert.id}")
            if password:
                private_key = serialization.load_pem_private_key(key_pem, password=None, backend=default_backend())
                key_pem = private_key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.PKCS8,
                    encryption_algorithm=serialization.BestAvailableEncryption(str(password).encode('utf-8')),
                )
        except Exception as e:
            logger.error(f"CSR key export failed: {e}")
            return error_response('Export failed', 500)
        AuditService.log_action(
            action='csr_key_exported',
            resource_type='csr',
            resource_id=str(cert.id),
            resource_name=cert.descr or f'CSR #{cert.id}',
            details=f'Private key exported ({"password-protected" if password else "unencrypted"})',
            success=True
        )
        return Response(
            key_pem,
            mimetype='application/x-pem-file',
            headers={'Content-Disposition': content_disposition(cert.descr or cert.refid, '.key', fallback=cert.refid)}
        )
    
    try:
        csr_pem = base64.b64decode(cert.csr)
        return Response(
            csr_pem,
            mimetype='application/x-pem-file',
            headers={'Content-Disposition': content_disposition(cert.descr or cert.refid, '.csr', fallback=cert.refid)}
        )
    except Exception as e:
        logger.error(f"CSR export failed: {e}")
        return error_response('Export failed', 500)

def _reaches(csr_id, perm):
    """Whether ``perm`` reaches the request ``csr_id`` (404 for one the caller cannot read)."""
    readable_request(csr_id, perm)
    return True


def _is_a_request(csr_id):
    """Whether this id names a signing request rather than a certificate.

    A request and a certificate are the same table and the same counter: a
    request is a row that holds no certificate yet. The routes below delete
    by id, so without this they reached an issued certificate as readily as a
    request, and they carry `delete:csrs`, which the `operator` role holds
    while it does not hold `delete:certificates`. The refusal the certificate
    route gives that role was handed to it here instead, and a valid
    certificate left the instance without the revocation list ever hearing
    about it.

    "Holds no certificate" is `awaits_certificate`, the condition this module
    already publishes and this file already imports: absent and empty both
    mean none, and writing that test again here is how the two readings drift
    apart.

    Deliberately stricter than the certificate route, which allows deleting a
    certificate once it is revoked or expired: a row holding a certificate is
    not this route's business at all, whatever its state.
    """
    return db.session.query(
        Certificate.query.filter(
            Certificate.id == csr_id, awaits_certificate()).exists()
    ).scalar()

@bp.route('/api/v2/csrs/<int:csr_id>', methods=['DELETE'])
@require_auth(['delete:csrs'], ca_scoped=True)
def delete_csr(csr_id):
    """Delete a CSR"""
    if not _is_a_request(csr_id) or not _reaches(csr_id, 'delete:csrs'):
        # Not a request: either nothing holds this id, or it holds a
        # certificate, which is deleted through its own route and its own
        # permission, behind the check that it be revoked first.
        return error_response("CSR not found", 404)
    try:
        if CertificateService.delete_certificate(csr_id, username=getattr(g.current_user, 'username', 'system')):
            AuditService.log_action(
                action='csr_delete',
                resource_type='csr',
                resource_id=str(csr_id),
                resource_name=f'CSR {csr_id}',
                details=f'Deleted CSR {csr_id}',
                success=True
            )
            return no_content_response()
        else:
            return error_response("CSR not found", 404)
    except Exception as e:
        logger.error(f"Failed to delete CSR: {e}")
        return error_response('Failed to delete CSR', 500)


@bp.route('/api/v2/csrs/<int:csr_id>/key', methods=['POST'])
@require_auth(['write:csrs'], ca_scoped=True)
def upload_csr_private_key(csr_id):
    """
    Upload/attach a private key to an existing CSR
    
    Request body:
    - key: Private key in PEM format (raw or base64 encoded)
    - passphrase: Optional passphrase if key is encrypted
    """
    
    csr = readable_request(csr_id, 'write:csrs')
    
    # Verify it's a CSR (has csr but no crt)
    if not csr.csr or csr.crt:
        return error_response('Not a pending CSR', 400)
    
    if csr.has_private_key:
        return error_response('CSR already has a private key', 400)
    
    data = request.json
    if not data or not data.get('key'):
        return error_response('Private key is required', 400)
    
    key_data = data['key'].strip()
    passphrase = data.get('passphrase')
    
    try:
        # Decode key if base64 encoded
        if not key_data.startswith('-----BEGIN'):
            try:
                key_data = base64.b64decode(key_data).decode('utf-8')
            except Exception:
                return error_response('Invalid key format - must be PEM or base64-encoded PEM', 400)
        
        # Validate key format
        if 'PRIVATE KEY' not in key_data:
            return error_response('Invalid private key format', 400)
        
        # Try to load the key to validate it
        key_bytes = key_data.encode('utf-8')
        password = passphrase.encode('utf-8') if passphrase else None
        
        try:
            private_key = load_import_private_key(key_bytes, password)
        except UnsupportedForKeyAlgorithm:
            raise
        except (MalformedKey, KeyPasswordError) as e:
            return error_response(str(e), 400)
        except Exception as e:
            logger.error(f"Invalid private key for CSR: {e}")
            return error_response('Invalid private key format', 400)

        # Verify key matches CSR public key (RFC 2986 §4.1)
        try:
            csr_pem_bytes = base64.b64decode(csr.csr)
            csr_obj = x509.load_pem_x509_csr(csr_pem_bytes, default_backend())
            csr_pub = csr_obj.public_key().public_bytes(
                encoding=serialization.Encoding.DER,
                format=serialization.PublicFormat.SubjectPublicKeyInfo
            )
            key_pub = private_key.public_key().public_bytes(
                encoding=serialization.Encoding.DER,
                format=serialization.PublicFormat.SubjectPublicKeyInfo
            )
            if csr_pub != key_pub:
                return error_response('Private key does not match CSR public key', 400)
        except ValueError as e:
            return error_response(f'Could not verify key against CSR: {e}', 400)
        
        # Store key (decrypt if needed, re-encode without password)
        unencrypted_key = private_key_to_pem(private_key)
        
        # Encrypt with our key encryption if configured
        key_encoded = base64.b64encode(unencrypted_key).decode('utf-8')
        csr.prv = encrypt_private_key(key_encoded)

        ok, err = safe_commit(logger, "Failed to upload private key")
        if not ok:
            return err

        # Audit log
        username = g.current_user.username if hasattr(g, 'current_user') else 'system'
        AuditService.log_action(
            action='csr_key_uploaded',
            resource_type='csr',
            resource_id=csr_id,
            resource_name=csr.descr or f'CSR #{csr_id}',
            details=f'Private key uploaded by {username}',
            success=True
        )

        return success_response(
            data=with_readable_related(csr, csr.to_dict()),
            message='Private key uploaded successfully'
        )

    except UnsupportedForKeyAlgorithm:
        raise  # the app handler answers 400 with the algorithm problem type
    except Exception as e:
        logger.error(f"Failed to upload private key: {e}")
        return error_response('Failed to upload private key', 500)


@bp.route('/api/v2/csrs/preview-sans', methods=['POST'])
@require_auth(['write:csrs', 'write:certificates'], ca_scoped=True)
def preview_csr_sans():
    """
    The Subject Alternative Names a certificate signed from a CSR will carry, as the Sign CSR route
    would sign it (nothing is stored)

    JSON body: pem, and the Sign CSR route's cert_type, template_id, san_dns, san_ip, san_email, san_uri
    Returns: {sans: ["DNS:www.example.com", ...]}
    """
    from utils.cert_extensions import san_texts
    data = request.get_json(silent=True) or {}
    pem = data.get('pem')
    if not isinstance(pem, str) or not pem.strip():
        return error_response('pem is required', 400)
    if len(pem) > 65536:  # the upload's own bound
        return error_response('CSR PEM too large (max 64KB)', 413)
    extra_san, san_err = parse_extra_san_payload(data)
    if san_err:
        return error_response(san_err, 400)
    extra_san = extra_san if any(extra_san.values()) else None
    backend_cert_type = _SIGN_CERT_TYPES.get(data.get('cert_type', 'server'), 'server_cert')
    ca_refusal = _ca_signing_refusal(backend_cert_type, extra_san)
    if ca_refusal:
        return error_response(*ca_refusal)
    from services.template_service import requested_template
    _template, refused = requested_template(data)
    if refused:
        return error_response(refused, 400)
    try:
        csr_obj = x509.load_pem_x509_csr(pem.strip().encode())
    except (ValueError, TypeError) as e:
        return error_response(f'Invalid CSR: {e}', 400)
    try:
        sans = _names_of(csr_obj, backend_cert_type, data.get('template_id'), extra_san)
    except (RequestRejected, PolicyViolation) as e:
        return error_response(str(e), 400)
    except (ValueError, TypeError) as e:
        return error_response(f'Invalid CSR: {e}', 400)
    return success_response(data={'sans': san_texts(sans)})


@bp.route('/api/v2/csrs/<int:csr_id>/sign', methods=['POST'])
@require_auth(['write:csrs', 'write:certificates'], ca_scoped=True)
def sign_csr(csr_id):
    """
    Sign a CSR with a CA to issue a certificate
    
    JSON body:
        ca_id: ID of the CA to sign with
        validity_days: Number of days the certificate should be valid (default: 365)
        validity_seconds: the exact duration instead (at least 60, ending before
            9999-12-31T23:59:59Z), which must agree with
            validity_days when both are given
        cert_type: server, client, combined, code_signing, email or intermediate_ca
        extra_ekus: EKU names or OIDs added to the type's own
        san_dns, san_ip, san_email, san_uri: names added to the request's own
        custom_extensions: [{oid, critical, value (hex)}] added verbatim (#437)
        override_unique_subject: true attests that the certificate is for the same entity as the one
            that already carries the subject under a CA enforcing a unique subject (audited)
    """
    
    cert = readable_request(csr_id, 'write:csrs')
    
    if not cert.csr:
        return error_response('No CSR data found', 400)
    
    if cert.crt:
        return error_response('CSR already signed', 400)
    
    data = request.get_json(silent=True) or {}
    refused = signing_error(data)
    if refused:
        return error_response(refused, 400)
    override = override_requested(data)
    ca_id = data.get('ca_id')
    from utils import no_expiry as no_expiry_mod
    no_expiry, no_expiry_err = no_expiry_mod.requested(data)
    if no_expiry_err:
        return error_response(no_expiry_err, 400)
    validity_days = coerce_validity_days(data.get('validity_days', 365))
    if validity_days is None:
        return error_response('validity_days must be an integer', 400)
    if not validity_days_in_range(validity_days):
        return error_response(f'validity_days must be {days_rule()}', 400)
    validity_seconds, validity_err = requested_seconds(data, validity_days)
    if validity_err:
        return error_response(validity_err, 400)
    cert_type = data.get('cert_type', 'server')
    extra_ekus = data.get('extra_ekus')

    # Validate extra_ekus early to surface a clean 400
    if extra_ekus is not None:
        from utils.eku_validation import normalize_extra_ekus
        _normalized, _err = normalize_extra_ekus(extra_ekus)
        if _err:
            return error_response(f'Invalid extra_ekus: {_err}', 400)
        extra_ekus = _normalized

    # Names added to the request's own: a CSR generated on a device often
    # carries none, an S/MIME one needs its email address (#389)
    extra_san, san_err = parse_extra_san_payload(data)
    if san_err:
        return error_response(san_err, 400)
    extra_san = extra_san if any(extra_san.values()) else None

    from utils.custom_extensions import validate_custom_extensions
    custom_extensions, ext_err = validate_custom_extensions(data.get('custom_extensions'))
    if ext_err:
        return error_response(ext_err, 400)

    backend_cert_type = _SIGN_CERT_TYPES.get(cert_type, 'server_cert')
    ca_refusal = _ca_signing_refusal(backend_cert_type, extra_san)
    if ca_refusal:
        return error_response(*ca_refusal)
    # A CA is issued in whole days
    signs_ca = backend_cert_type in _CA_CERT_TYPES
    if no_expiry:  # the policies see the longest finite duration: a cap refuses it
        validity_seconds = _no_expiry_probe(signs_ca)
    elif signs_ca and validity_seconds % SECONDS_PER_DAY:
        return error_response('An intermediate CA is issued for a whole number of days: '
                              'validity_seconds must be a multiple of 86400', 400)

    if not ca_id:
        return error_response('CA ID required', 400)
    
    # Get the CA from CA table (not Certificate table), within the caller's scope
    ca = _signing_ca(_ca_by_id_or_refid(ca_id))
    
    if not ca.crt or not ca.has_private_key:
        return error_response('CA is not valid for signing', 400)

    # Check offline status
    if ca.offline:
        return error_response(
            f"CA is offline: {ca.offline_reason or 'no reason provided'}",
            400
        )
    refusal = chain_refusal(ca, 'CA is revoked and can no longer sign')
    if refusal:
        return error_response(refusal, 400)

    from services.template_service import requested_template
    _template, refused = requested_template(data)
    if refused:
        return error_response(refused, 400)
    try:
        san_refusal = _san_type_refusal(cert, data.get('template_id'), extra_san)
    except (ValueError, TypeError) as e:
        return error_response(f'Invalid CSR: {e}', 400)
    if san_refusal:
        return error_response(san_refusal, 400)
    try:
        malformed = _malformed_request_refusal(cert, backend_cert_type, data.get('template_id'))
    except (ValueError, TypeError) as e:
        return error_response(f'Invalid CSR: {e}', 400)
    if malformed:
        return error_response(malformed, 400)

    probe = validity_seconds
    refusal, validity_seconds, validity_notice = _policy_rule_refusal(
        ca, cert, data.get('template_id'), validity_seconds,
        extra_dns=(extra_san or {}).get('san_dns') or (), whole_days=signs_ca)
    if refusal:
        return error_response(refusal, 400)
    if no_expiry:
        refusal = _no_expiry_refusal(ca, validity_seconds, probe, signs_ca)
        if refusal:
            return error_response(refusal, 400)
    _refuse_compromised_key(cert)  # never queued for an approver either
    # An issuance policy that requires approval binds this path as it binds
    # the issue form (administrators bypass). Fail closed on any error.
    try:
        policy, approval = _approval_for_csr(
            g.current_user, ca, cert, data, validity_seconds, backend_cert_type, extra_ekus,
            validity_notice=validity_notice, extra_san=extra_san, custom_extensions=custom_extensions,
            override=override, no_expiry=no_expiry)
    except PairApprovalConflict as e:
        return new_request_conflict(e)
    except Exception as e:
        refused = locked_refusal(e)
        if refused is not None:
            logger.warning(f"CSR {csr_id} not signed: the database is busy with another write")
            return refused
        logger.error(f"Policy evaluation failed for CSR {csr_id}; refusing to sign: {e}", exc_info=True)
        return error_response('Policy evaluation failed; the request was not signed', 500)
    if approval is not None:
        from services.approval_gate import approval_payload
        return success_response(data=approval_payload(policy, approval),
                                message='CSR signing submitted for approval',
                                meta=notices_mod.meta_with_notices(notices_mod.collect(validity_notice)))

    # Clamp validity to CA expiration (a certificate without expiry is never clamped)
    ca_clamp_notice = None
    try:
        if not no_expiry:
            validity_seconds, ca_clamp_notice, expired = _ca_clamped_validity(ca, validity_seconds)
            if expired:
                return error_response(expired, 400)
    except Exception as e:
        logger.warning(f"Could not clamp validity to CA expiration: {e}")

    try:
        # Sign the CSR - use CA refid
        sign_notices = []
        # A duration the operator typed is refused beyond the CA/Browser Forum maximum, not capped
        with requested_validity('validity_days' in data or 'validity_seconds' in data):
            signed_result = CertificateService.sign_csr(
                cert_id=csr_id,
                caref=ca.refid,
                validity_days=days_view(validity_seconds),
                validity_seconds=validity_seconds,
                not_after=no_expiry_mod.NO_EXPIRY_NOT_AFTER if no_expiry else None,
                no_expiry=no_expiry,
                cert_type=backend_cert_type,
                extra_ekus=extra_ekus,
                # An operator explicitly signing a CSR may issue delegated
                # OCSP/timestamping certs (the documented responder workflow);
                # protocol enrollees (ACME/EST) never get these EKUs
                allow_sensitive_ekus=True,
                username=getattr(g.current_user, 'username', 'system'),
                extra_san=general_names_from_buckets(extra_san) if extra_san else None,
                policy_template_id=data.get('template_id'),
                notices=sign_notices,
                custom_extensions=custom_extensions,
                override_unique_subject=override,
                source='csr',
            )
        
        # Determine if result is a CA or Certificate
        is_ca_result = isinstance(signed_result, CA)
        
        # Audit log
        AuditService.log_action(
            action='csr_signed',
            resource_type='ca' if is_ca_result else 'certificate',
            resource_id=signed_result.id,
            resource_name=signed_result.descr if is_ca_result else cert.subject,
            details=f'CSR signed as {"Intermediate CA" if is_ca_result else "certificate"} by CA {ca.descr} (id={ca_id}), validity={"without expiry" if no_expiry else _validity_words(validity_seconds)}'
                    + (f', names added: {", ".join(v for vs in extra_san.values() for v in vs)}' if extra_san else '')
        )
        
        msg = 'CSR signed as Intermediate CA' if is_ca_result else 'CSR signed successfully'
        if is_ca_result and not signed_result.has_private_key:
            # The request came from elsewhere: the key stayed there (#348)
            msg += '; the CA holds no private key (certificate only), import its key to let it sign'
        return success_response(
            data=with_readable_related(signed_result, signed_result.to_dict()),
            message=msg,
            meta=notices_mod.meta_with_notices(
                notices_mod.collect(validity_notice, ca_clamp_notice, sign_notices)),
        )
    except FipsRestricted:
        raise
    except (IssuerWithdrawn, CSRGone) as e:
        return error_response(str(e), 409)
    except (ParentGone, IssuerGone):
        # The signing CA's tree was deleted between the request's read and the write
        db.session.rollback()
        return error_response('The signing CA was deleted meanwhile', 409)
    except SubjectTaken as e:
        return taken_response(e)
    except PolicyViolation as e:
        logger.warning(f"CSR {csr_id} not signed, refused: {e}")
        return error_response(f'Policy violation: {e}', 400)
    except (TemplateConfigError, RequestRejected) as e:
        return error_response(str(e), 400)
    except ValidityOutOfRange as e:
        # Accepted at the route's clock, it reaches 9999-12-31T23:59:59Z at the signature's
        return error_response(str(e), 400)
    except ValueError as e:
        if 'another request' in str(e):
            return error_response('CSR was signed by another request; reload it', 409)
        logger.error(f"CSR Sign Error: {e}", exc_info=True)
        return error_response("Failed to sign CSR", 500)
    except Exception as e:
        # Another writer held SQLite: nothing was stored, the busy 503 asks to send it again
        refused = locked_refusal(e)
        if refused is not None:
            logger.warning(f"CSR {csr_id} not signed: the database is busy with another write")
            return refused
        logger.error(f"CSR Sign Error: {e}", exc_info=True)
        return error_response("Failed to sign CSR", 500)


# ============================================================
# Bulk Operations
# ============================================================

def _request_in_batch(csr_id, perm):
    """``(request, None)`` when ``perm`` reaches it, else ``(None, error)``: one the caller cannot
    read fails as an absent one."""
    try:
        return readable_request(csr_id, perm), None
    except OutOfScope as refused:
        return None, ('Not found' if refused.status == 404 else refused.message)


@bp.route('/api/v2/csrs/bulk/sign', methods=['POST'])
@require_auth(['write:csrs', 'write:certificates'], ca_scoped=True)
def bulk_sign_csrs():
    """Bulk sign CSRs with a CA"""

    ids, ids_error = parse_bulk_ids(request.get_json())
    if ids_error:
        return ids_error
    data = request.get_json()
    refused = signing_error(data)
    if refused:
        return error_response(refused, 400)

    ca_id = data.get('ca_id')
    from utils import no_expiry as no_expiry_mod
    no_expiry, no_expiry_err = no_expiry_mod.requested(data)
    if no_expiry_err:
        return error_response(no_expiry_err, 400)
    validity_days = coerce_validity_days(data.get('validity_days', 365))
    if validity_days is None:
        return error_response('validity_days must be an integer', 400)
    if not validity_days_in_range(validity_days):
        return error_response(f'validity_days must be {days_rule()}', 400)
    validity_seconds, validity_err = requested_seconds(data, validity_days)
    if validity_err:
        return error_response(validity_err, 400)

    if not ca_id:
        return error_response('ca_id required', 400)

    # The scope first: an absent CA and one out of scope answer alike (#464)
    ca = _signing_ca(_ca_by_id_or_refid(ca_id))
    if not ca.crt or not ca.has_private_key:
        return error_response('CA is not valid for signing', 400)
    from services.template_service import requested_template
    _template, refused = requested_template(data)
    if refused:
        return error_response(refused, 400)

    if no_expiry:
        refusal = _no_expiry_refusal(ca, 1, 0)
        if refusal:
            return error_response(refusal, 400)
        validity_seconds = _no_expiry_probe(False)
    # Clamp validity to CA expiration (a certificate without expiry is never clamped)
    bulk_clamp_notice = None
    try:
        if not no_expiry:
            validity_seconds, bulk_clamp_notice, expired = _ca_clamped_validity(ca, validity_seconds)
            if expired:
                return error_response(expired, 400)
    except Exception as e:
        logger.warning(f"Could not clamp validity to CA expiration: {e}")

    results = {'success': [], 'failed': []}
    signed_notices = []

    for csr_id in ids:
        try:
            cert, refused = _request_in_batch(csr_id, 'write:csrs')
            if refused:
                results['failed'].append({'id': csr_id, 'error': refused})
                continue
            if not cert.csr:
                results['failed'].append({'id': csr_id, 'error': 'No CSR data'})
                continue
            if cert.crt:
                results['failed'].append({'id': csr_id, 'error': 'Already signed'})
                continue
            try:
                refusal = (_san_type_refusal(cert, data.get('template_id'))
                           or _malformed_request_refusal(cert, 'server_cert',
                                                         data.get('template_id')))
            except (ValueError, TypeError) as e:
                refusal = f'Invalid CSR: {e}'
            if refusal:
                results['failed'].append({'id': csr_id, 'error': refusal})
                continue
            refusal, item_validity, _item_notice = _policy_rule_refusal(
                ca, cert, data.get('template_id'), validity_seconds)
            if not refusal and no_expiry:
                refusal = _no_expiry_refusal(ca, item_validity, validity_seconds)
            if refusal:
                results['failed'].append({'id': csr_id, 'error': refusal})
                continue
            try:
                _refuse_compromised_key(cert)
                policy, approval = _approval_for_csr(
                    g.current_user, ca, cert, data, item_validity, 'server_cert', None,
                    validity_notice=_item_notice, no_expiry=no_expiry)
            except PairApprovalConflict as e:
                results['failed'].append({'id': csr_id, 'error': e.separately() if isinstance(e, NamesApprovalConflict) else str(e)})
                continue
            except CompromisedKey as e:
                results['failed'].append({'id': csr_id, 'error': compromised_keys.told(e)})
                continue
            except Exception as e:
                # Rolled back: a failed flush would otherwise fail every request after this one
                db.session.rollback()
                if is_locked(e):
                    logger.warning(f"Bulk sign: CSR {csr_id} not evaluated, the database is busy with another write")
                    results['failed'].append({'id': csr_id, 'error': BUSY_MESSAGE})
                    continue
                logger.error(f"Policy evaluation failed for CSR {csr_id}: {e}", exc_info=True)
                results['failed'].append({'id': csr_id, 'error': 'Policy evaluation failed'})
                continue
            if approval is not None:
                results.setdefault('pending_approval', []).append(
                    {'id': csr_id, 'approval_id': approval.id, 'policy_name': policy.name,
                     'notice': ' '.join(_item_notice) or None})
                continue

            item_notices = []
            # A duration the operator typed is refused beyond the CA/Browser Forum maximum, not capped
            with requested_validity('validity_days' in data or 'validity_seconds' in data):
                signed_cert = CertificateService.sign_csr(
                    cert_id=csr_id, caref=ca.refid, validity_days=days_view(item_validity),
                    validity_seconds=item_validity,
                    not_after=no_expiry_mod.NO_EXPIRY_NOT_AFTER if no_expiry else None,
                    no_expiry=no_expiry,
                    allow_sensitive_ekus=True,
                    username=getattr(g.current_user, 'username', 'system'),
                    policy_template_id=data.get('template_id'), notices=item_notices)
            results['success'].append(csr_id)
            signed_notices += [f'CSR {csr_id}: {n}' for n in item_notices if n]
        except PolicyViolation as e:
            logger.warning(f"Bulk sign: CSR {csr_id} not signed, refused: {e}")
            results['failed'].append({'id': csr_id, 'error': f'Policy violation: {e}'})
        except SubjectTaken as e:
            results['failed'].append({'id': csr_id, 'error': e.audited})
        except (FipsRestricted, TemplateConfigError, RequestRejected, ValidityOutOfRange,
                IssuerWithdrawn, CSRGone) as e:
            results['failed'].append({'id': csr_id, 'error': compromised_keys.told(e)})
        except Exception as e:
            # Rolled back: the next requests go on, this one is sent again by its caller
            db.session.rollback()
            if is_locked(e):
                logger.warning(f"Bulk sign: CSR {csr_id} not signed, the database is busy with another write")
                results['failed'].append({'id': csr_id, 'error': BUSY_MESSAGE})
                continue
            logger.error(f"Bulk sign: CSR {csr_id} failed (template {data.get('template_id')}): {e}", exc_info=True)
            results['failed'].append({'id': csr_id, 'error': 'Signing failed'})

    AuditService.log_action(
        action='csrs_bulk_signed',
        resource_type='csr',
        resource_id=','.join(str(i) for i in results['success']),
        resource_name=f'{len(results["success"])} CSRs',
        details=f'Bulk signed {len(results["success"])} CSRs with CA {ca.descr}',
        success=True
    )

    return success_response(
        data=results, message=f'{len(results["success"])} CSRs signed',
        meta=notices_mod.meta_with_notices(
            notices_mod.collect(bulk_clamp_notice, signed_notices)))


@bp.route('/api/v2/csrs/bulk/delete', methods=['POST'])
@require_auth(['delete:csrs'], ca_scoped=True)
def bulk_delete_csrs():
    """Bulk delete CSRs"""

    ids, ids_error = parse_bulk_ids(request.get_json())
    if ids_error:
        return ids_error

    results = {'success': [], 'failed': []}

    for csr_id in ids:
        try:
            if not _is_a_request(csr_id):
                results['failed'].append({'id': csr_id, 'error': 'Not found'})
                continue
            _cert, refused = _request_in_batch(csr_id, 'delete:csrs')
            if refused:
                results['failed'].append({'id': csr_id, 'error': refused})
                continue
            if CertificateService.delete_certificate(csr_id, username=getattr(g.current_user, 'username', 'system')):
                results['success'].append(csr_id)
            else:
                results['failed'].append({'id': csr_id, 'error': 'Not found'})
        except Exception as e:
            results['failed'].append({'id': csr_id, 'error': 'Deletion failed'})

    AuditService.log_action(
        action='csrs_bulk_deleted',
        resource_type='csr',
        resource_id=','.join(str(i) for i in results['success']),
        resource_name=f'{len(results["success"])} CSRs',
        details=f'Bulk deleted {len(results["success"])} CSRs',
        success=True
    )

    return success_response(data=results, message=f'{len(results["success"])} CSRs deleted')
