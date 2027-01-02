"""
CAs CRUD Operations
"""

from . import bp
from flask import g, jsonify, request
import base64
import ipaddress
import re
import logging
from datetime import datetime, timezone

from auth import ca_scope
from auth.unified import hsm_binding_refusal, require_auth, has_permission
from utils.pagination import parse_request_pagination
from utils.cert_status import current_condition
from utils.response import success_response, error_response, created_response, no_content_response
from utils.request_fields import BOOL, Body
from utils.pagination import paginate
from utils.dn_validation import validate_dn_field, validate_dn
from services import approval_gate
from services.approval_names import comment_error
from services.ca import ca_approval
from services.hsm.base_provider import HsmKeyExistsError
from services.hsm.key_binding import HsmKeyBound
from utils.process_lock import LockBusyError
from utils.protocol_url import get_protocol_base_url
from utils.decorators import require_json_body
from utils.kept_keys import refuse_kept_key
from utils.signing_ca import chain_refusal
from utils.validity import coerce_validity_days, days_rule, validity_days_in_range
from utils.db_transaction import DEADLOCK_RETRY, is_deadlock, safe_commit
import fips_mode
from fips_mode import FipsRestricted
from utils.ha import HaRestricted
from services.ca_service import CAService
from services.ca import labels as ca_labels, tags as ca_tags
from services.ca.parent_confirmation import one_reading
from services.audit_service import AuditService
from services.smart_import.parser import PasswordNotTried, inspected_key
from utils.key_codec import MalformedKey, load_private_key_any
from utils.key_cost import READ, KeyBudget, RequestTooCostly
import compliance_profiles
from services.ca.signature_scheme import ca_pss_refusal, normalize_signature_scheme, pss_refusal
from services.deletion_blockers import MAX_BULK_IDS, ca_deletion_blockers, first_blocker
from services.notification_service import NotificationService
from utils.ca_profile import (
    default_digest_for_key_type,
    resolve_digest,
    validate_ca_key_usage,
    normalize_ca_eku,
    default_key_usage_for_ca,
)
from models import Certificate, CA, db
from models.ca_parent_lock import ParentGone
from services.ca.ca_signing import IssuerWithdrawn
from utils.ca_serial_counter import IssuerGone
from models.hsm import HsmKey, HsmProvider
from services.hsm import HsmService
from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.asymmetric import dsa
from utils import key_algorithms, notices as notices_mod
from utils.issuance_defaults import default_issue_key_id, digest_for_key, stronger_digest
from websocket.emitters import on_ca_created, on_ca_updated, on_ca_deleted

logger = logging.getLogger(__name__)


def _needs_protocol_url(current_url):
    """Check if a protocol URL needs (re)generation.
    Returns True if URL is empty or uses https:// (protocol URLs must be http://).
    """
    if not current_url:
        return True
    return current_url.startswith('https://')


# ---- Validation helpers (defense-in-depth: values land in extensions of
# every issued certificate, so we cap length, charset and list size). ----
_MAX_URL_LEN = 2048
_MAX_URLS_PER_FIELD = 8
_MAX_DESCRIPTION_LEN = 1024


def _hsm_digest_key_type(hsm_algorithm, key_type):
    """The key_type resolve_digest picks 'auto' from for an HSM key algorithm: the
    registry's, so an ML-DSA key takes no digest; *key_type* when unregistered."""
    alg = key_algorithms.get(hsm_algorithm) if hsm_algorithm else None
    return alg.trust_store_id if alg is not None and alg.trust_store_id else key_type


_MAX_OID_LEN = 100
_MAX_NAME_CONSTRAINTS = 32
_MAX_NAME_CONSTRAINT_LEN = 255
_MAX_SIA_URLS = 8
_MAX_PATH_LENGTH = 32
_OID_RE = re.compile(r'^[0-2](\.\d+)+$')


_CA_KEY_FAMILIES = {'rsa': ('RSA',), 'ecdsa': ('EC',), 'ec': ('EC',), 'ml-dsa': ('ML-DSA',),
                    'mldsa': ('ML-DSA',), 'eddsa': ('ED25519', 'ED448')}
_CA_KEY_NAMES = 'RSA, ECDSA (EC), EdDSA or ML-DSA'


def _size_names(alg, size) -> bool:
    """Whether keySize *size* (bits, curve or level, int or text) names *alg*."""
    if isinstance(size, bool):
        return False
    text = str(size).strip()
    return (key_algorithms.get(text) is alg or text == alg.param
            or (alg.key_size is not None and text == str(alg.key_size)))


def _blank(value):
    return value is None or (isinstance(value, str) and not value.strip())


def _resolve_local_key_type(data, compliance_profile=None):
    """(TrustStore key type, error) for a locally generated CA key.

    keyType is accepted as an alias of keyAlgo; a value that names no usable
    key is an error, only a request without any key field gets the default key.
    """
    algo, alias, size = data.get('keyAlgo'), data.get('keyType'), data.get('keySize')
    if _blank(algo) and _blank(alias):
        if _blank(size):
            parent_id = data.get('parentCAId') if data.get('type') == 'intermediate' else None
            try:
                parent_id = int(parent_id) if parent_id else None
            except (TypeError, ValueError):
                parent_id = None
            return default_issue_key_id(parent_id, compliance_profile), None
        return None, f'keySize requires keyAlgo ({_CA_KEY_NAMES})'
    names = [v for v in (algo, alias) if not _blank(v)]
    if not all(isinstance(v, str) for v in names):
        return None, f'keyAlgo must be a string ({_CA_KEY_NAMES})'
    # A full label ('RSA-4096', 'EC-P384', 'Ed25519') names size and curve at once
    labels = {key_algorithms.get(v) for v in names}
    if len(labels) == 1 and None not in labels:
        alg = labels.pop()
        if alg.ca_key_type:
            if not _blank(size) and not _size_names(alg, size):
                return None, 'keyAlgo and keySize name different keys'
            return alg.ca_key_type, None
    families = {_CA_KEY_FAMILIES.get(v.strip().lower()) for v in names}
    if None in families:
        return None, f'Unsupported keyAlgo {names[0]!r}: a CA key is {_CA_KEY_NAMES}'
    if len(families) > 1:
        return None, 'keyAlgo and keyType name different algorithms'
    family = families.pop()
    choices = [a for f in family for a in key_algorithms.algorithms(f) if a.ca_key_type]
    if not choices:
        return None, f'{family[0]} keys are not available on this build: they need OpenSSL 3.5 or later'
    if _blank(size) and family != ('ML-DSA',):
        return choices[0].ca_key_type, None
    alg = None
    if isinstance(size, (int, str)) and not _blank(size):
        alg = next((a for a in choices if _size_names(a, size)), None)
    if alg is None:
        if family == ('RSA',):
            return None, f'RSA key size must be one of {[a.key_size for a in choices]}'
        if family == ('ML-DSA',):
            return None, f'ML-DSA key size must be one of {[int(a.param) for a in choices]}'
        if family == ('EC',):
            return None, f'ECDSA curve must be one of {[a.trust_store_id for a in choices]}'
        return None, f'EdDSA keySize must be one of {[a.display for a in choices]}'
    return alg.ca_key_type, None


def _public_key_summary(public_key):
    """(keyAlgo, keySize) of a CA public key, as the detail view reports them."""
    family = key_algorithms.family_for_public_key(public_key)
    if family in ('RSA', 'EC'):
        return family, public_key.key_size
    alg = key_algorithms.get(key_algorithms.label_for_public_key(public_key))
    if alg is not None:
        return alg.display, alg.key_size
    if isinstance(public_key, dsa.DSAPublicKey):
        return 'DSA', public_key.key_size
    return 'Unknown', getattr(public_key, 'key_size', None)


def _validate_protocol_url(url, field):
    """Validate a single AIA/CDP/OCSP/CPS URL: scheme + length cap."""
    if url is None or url == '':
        return None  # allowed: clears the field
    if not isinstance(url, str):
        return f'{field} must be a string'
    if len(url) > _MAX_URL_LEN:
        return f'{field} too long (max {_MAX_URL_LEN} chars)'
    lo = url.lower()
    if not (lo.startswith('http://') or lo.startswith('https://')):
        return f'{field} must use http:// or https:// (RFC 5280)'
    return None


def _normalize_url_list(value, field):
    """Accept str or list; return (list_or_none, error_str_or_none)."""
    if value is None:
        return None, None
    if isinstance(value, str):
        value = [value] if value else []
    if not isinstance(value, list):
        return None, f'{field} must be a string or array of strings'
    if len(value) > _MAX_URLS_PER_FIELD:
        return None, f'{field} accepts at most {_MAX_URLS_PER_FIELD} URLs'
    cleaned = []
    for u in value:
        err = _validate_protocol_url(u, field)
        if err:
            return None, err
        if u:
            cleaned.append(u)
    return cleaned, None


_NAME_CONSTRAINT_TYPES = ('dns', 'ip', 'email')

# One or more LDH labels ("host", "host.example.com"); no leading/trailing dot,
# no empty labels, no scheme, path, space, underscore or wildcard.
_LDH_LABELS_RE = re.compile(
    r'^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?'
    r'(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$'
)

# RFC 5322 dot-atom local part: atext runs joined by single dots, no leading,
# trailing or doubled dot. Quoted local parts are deliberately unsupported.
_EMAIL_LOCAL_RE = re.compile(
    r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+"
    r"(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$"
)


def _valid_dns_name_constraint(v):
    """RFC 5280 §4.2.1.10 dnsName constraint: plain LDH labels. A bare
    "example.com" already covers the host and every subdomain; RFC 5280 has no
    leading-dot form for dnsName (OpenSSL rejects it), so neither do we."""
    return _LDH_LABELS_RE.match(v) is not None


def _valid_email_name_constraint(v):
    """RFC 5280 §4.2.1.10 rfc822Name constraint: a full ``local@domain`` mailbox,
    a bare ``domain`` (mailboxes on that host), or ``.domain`` (the domain
    subtree). The leading dot IS valid here, unlike dnsName."""
    if '@' in v:
        local, _, domain = v.partition('@')
        if '@' in domain or len(local) > 64 or not _EMAIL_LOCAL_RE.match(local):
            return False
        return _LDH_LABELS_RE.match(domain) is not None
    return _LDH_LABELS_RE.match(v[1:] if v.startswith('.') else v) is not None


def _normalize_name_constraints(value, field):
    """Validate a NameConstraints subtree list for CA creation.

    Accepts a list of ``{"type": "dns|ip|email", "value": "..."}`` objects, the
    shape stored on the CA and consumed by
    ``ConstraintsMixin._build_general_subtrees``. Returns
    ``(list_or_none, error_str_or_none)``. Entries are rejected rather than
    silently skipped: a dropped entry would yield a CA with no NameConstraints
    extension at all, which is the opposite of what the caller asked for.
    """
    if value is None:
        return None, None
    if not isinstance(value, list):
        return None, f'{field} must be an array of {{type, value}} objects'
    if len(value) > _MAX_NAME_CONSTRAINTS:
        return None, f'{field} accepts at most {_MAX_NAME_CONSTRAINTS} entries'
    cleaned = []
    for item in value:
        if not isinstance(item, dict):
            return None, (
                f'{field} entries must be objects like '
                '{"type": "dns|ip|email", "value": "example.com"}'
            )
        ctype = str(item.get('type', '')).strip().lower()
        cval = item.get('value', '')
        if not isinstance(cval, str):
            return None, f'{field} entry value must be a string'
        cval = cval.strip()
        if ctype not in _NAME_CONSTRAINT_TYPES:
            return None, f'{field} entry type must be one of dns, ip, email'
        if not cval:
            return None, f'{field} entry value must not be empty'
        if len(cval) > _MAX_NAME_CONSTRAINT_LEN:
            return None, (
                f'{field} entry value too long (max {_MAX_NAME_CONSTRAINT_LEN} chars)'
            )
        if ctype == 'ip':
            try:
                # Same call the extension builder makes; a host with mask bits
                # set (e.g. 10.0.0.5/8) raises here rather than 500ing later.
                ipaddress.ip_network(cval)
            except ValueError:
                return None, (
                    f'{field} entry "{cval}" is not a valid IP network '
                    '(e.g. 10.0.0.0/8 or 2001:db8::/32)'
                )
        elif ctype in ('dns', 'email'):
            # These land verbatim in the critical, permanent extension. An
            # unvalidated value (URL, path, wildcard, non-ASCII) makes the CA
            # either unusable (permitted subtree nothing matches) or the
            # constraint inert (excluded subtree nothing matches).
            if not cval.isascii():
                return None, (
                    f'{field} entry "{cval}" must be ASCII '
                    '(IDNA-encode internationalized domains)'
                )
            ok = (_valid_dns_name_constraint(cval) if ctype == 'dns'
                  else _valid_email_name_constraint(cval))
            if not ok:
                return None, (
                    f'{field} entry "{cval}" is not a valid {ctype} name constraint'
                    + (' (e.g. example.com, which covers its subdomains)' if ctype == 'dns'
                       else ' (e.g. user@example.com, example.com, or .example.com)')
                )
        cleaned.append({'type': ctype, 'value': cval})
    return cleaned, None


# What a CA picker shows of a CA its caller may not read (#464): naming, state, validity, place
_PICKER_FIELDS = ('id', 'refid', 'descr', 'name', 'common_name', 'caref', 'parent_id', 'is_root', 'type',
                  'status', 'revoked', 'revoked_in_chain', 'on_hold', 'on_hold_in_chain', 'pending', 'offline',
                  'has_private_key', 'uses_hsm', 'issuance_hidden', 'valid_from', 'valid_to', 'issued', 'expires', 'expiry')


def _is_permission(name) -> bool:
    """Only a permission a role may limit to CAs names a set of CAs; any other is global."""
    from auth.permissions import CA_SCOPABLE_PERMISSIONS
    return name in CA_SCOPABLE_PERMISSIONS


@bp.route('/api/v2/cas', methods=['GET'])
@require_auth(ca_scoped=True)
def list_cas():
    """
    List CAs for current user
    Query: ?page=1&per_page=20&search=xxx&type=xxx&ca_tag=xxx&for=<permission>
    ``ca_tag`` (repeatable) keeps, among the CAs read through read:cas, those whose effective tag is one
    of the values, '' for none (#499).
    Without ``for`` the caller needs read:cas; with it, any caller gets the CAs it holds that
    permission on, those it may not read reduced to the fields of a picker (#464).
    """
    page, per_page = parse_request_pagination(default_per_page=20)
    paginated = 'page' in request.args or 'per_page' in request.args
    search = request.args.get('search', '')
    ca_type = request.args.get('type', '')
    wanted = request.args.get('for')
    if wanted is not None and not _is_permission(wanted):
        return error_response('for must be a permission limitable to CAs, such as write:certificates', 400)
    readable = ca_scope.scope_of('read:cas')
    if wanted is None and not readable:
        # The refusal require_auth gives a caller without the permission
        return jsonify({'error': 'Forbidden', 'message': 'Insufficient permissions'}), 403

    # Get all CAs
    all_cas = CAService.list_cas()

    # The CAs the caller reads, or with ?for= those it holds that permission on (#464)
    shown = ca_scope.scope_of(wanted) if wanted else readable
    tags = ca_tags.effective(all_cas)
    tagged = ca_tags.matching(request.args.getlist('ca_tag'), tags) if 'ca_tag' in request.args else None
    filtered_cas = []
    for ca in all_cas:
        if not ca_scope.covers(shown, ca.id):
            continue
        # A CA the caller does not read answers no tag filter, not even the empty one: it would tell its tag
        if tagged is not None and (ca.refid not in tagged or not ca_scope.covers(readable, ca.id)):
            continue
        if search and search.lower() not in ca.descr.lower():
            continue

        # Optional: Filter by 'orphan' logic if requested
        if ca_type == 'orphan':
             # Orphan = Intermediate (caref set) but parent not found in list?
             # Or imported manually without parent link?
             # For now, we'll return manual imports that have no caref but are not self-signed?
             if ca.imported_from == 'manual' and not ca.is_root and not ca.caref:
                 filtered_cas.append(ca)
             continue

        filtered_cas.append(ca)

    # Paginate manually since list_cas returns list
    total = len(filtered_cas)
    if paginated:
        start = (page - 1) * per_page
        end = start + per_page
        paginated_cas = filtered_cas[start:end]
    else:
        # No explicit pagination requested -> return all so the UI (which has no
        # pagination controls) doesn't silently truncate the list. See issue #89.
        paginated_cas = filtered_cas

    # Grouped queries for the whole page: the cost does not grow with the CA count
    from services.ca import list_prefetch
    # First: whether a cross-certificate is served asks if its CA is revoked
    list_prefetch.prime_chains(paginated_cas, all_cas)
    prefetched = {**list_prefetch.build(paginated_cas), 'tags': tags}
    by_issuer = None
    certificates = ca_scope.scope_of('read:certificates')
    result = []
    with one_reading():
        for ca in paginated_cas:
            ca_dict = ca.to_dict(prefetched=prefetched)
            # Count certificates by refid first, then by issuer CN
            cert_count = ca_dict['certs']
            if certificates is not ca_scope.ALL:
                # Only what the caller reads: the issuer CN fallback counts rows of no CA of its scope
                cert_count = cert_count if ca_scope.covers(certificates, ca.id) else 0
            elif cert_count == 0 and ca_dict.get('common_name'):
                if by_issuer is None:
                    by_issuer = list_prefetch.issuer_counts()
                cert_count = list_prefetch.count_by_issuer_cn(by_issuer, ca_dict['common_name'])
            ca_dict['certs'] = cert_count
            if not ca_scope.covers(readable, ca.id):
                ca_dict = {name: ca_dict[name] for name in _PICKER_FIELDS if name in ca_dict}
            result.append(ca_dict)

    return success_response(
        data=result,
        meta={
            'total': total,
            'page': page if paginated else 1,
            'per_page': per_page if paginated else total,
            'total_pages': ((total + per_page - 1) // per_page) if paginated else 1
        }
    )


@bp.route('/api/v2/cas', methods=['POST'])
@require_auth(['write:cas'])
def create_ca():
    """
    Create new CA
    Body: {commonName, organization, country, keyAlgo, keySize, validityYears, type, tag...}
    """
    data = request.json

    if not data or not data.get('commonName'):
        return error_response('Common Name is required', 400)

    try:
        # Map frontend fields to backend expected fields
        dn = {
            'CN': data.get('commonName'),
            'O': data.get('organization'),
            'OU': data.get('organizationalUnit') or None,
            'C': (data.get('country') or '').upper() or None,
            'ST': data.get('state') or None,
            'L': data.get('locality') or None
        }

        # SECURITY: Validate DN fields
        is_valid, error = validate_dn(dn)
        if not is_valid:
            return error_response(error, 400)

        tag, tag_error = ca_tags.to_store(data.get('tag'))
        if tag_error:
            return error_response(tag_error, 400)

        # Absent means the instance default; an explicit null or '' means no profile
        if 'complianceProfile' in data or 'compliance_profile' in data:
            compliance_profile, profile_err = compliance_profiles.normalize(
                data.get('complianceProfile', data.get('compliance_profile')))
            if profile_err:
                return error_response(profile_err, 400)
        else:
            compliance_profile = compliance_profiles.default_profile()

        # CA/Browser Forum mode (#483): absent follows the parent (services.cabf.activation)
        cabf_mode = data.get('cabfMode', data.get('cabf_mode'))
        if cabf_mode is not None and not isinstance(cabf_mode, bool):
            return error_response('cabfMode must be true or false', 400)
        from services.cabf.activation import normalize_validation_type
        cabf_validation_type, cabf_type_err = normalize_validation_type(
            data.get('cabfValidationType', data.get('cabf_validation_type')))
        if cabf_type_err:
            return error_response(cabf_type_err, 400)
        if cabf_mode and data.get('type') == 'external':
            return error_response('cabfMode: a CA awaiting its certificate from another CA is turned on '
                                  'once it has it', 400)

        # Registry sizes and curves only: no huge RSA keys, no unknown curves
        key_type, key_err = _resolve_local_key_type(data, compliance_profile)
        if key_err:
            return error_response(key_err, 400)

        # ----- HSM key selection (Issue #77.3) -----
        hsm_provider_id = data.get('hsm_provider_id') or data.get('hsmProviderId')
        hsm_key_id = data.get('hsm_key_id') or data.get('hsmKeyId')
        hsm_key_label = data.get('hsm_key_label') or data.get('hsmKeyLabel')
        hsm_key_algorithm = data.get('hsm_key_algorithm') or data.get('hsmKeyAlgorithm')
        if hsm_key_id or hsm_provider_id or hsm_key_label or hsm_key_algorithm:
            refusal = hsm_binding_refusal('an X.509 CA')
            if refusal:
                return refusal

        # Mutually exclusive: local vs existing-HSM-key vs new-HSM-key
        modes = []
        if hsm_key_id:
            modes.append('existing-hsm-key')
        if hsm_provider_id and hsm_key_label and hsm_key_algorithm:
            modes.append('new-hsm-key')
        if (hsm_provider_id or hsm_key_label or hsm_key_algorithm) and 'new-hsm-key' not in modes and not hsm_key_id:
            return error_response(
                'To generate a new HSM key, hsm_provider_id, hsm_key_label '
                'and hsm_key_algorithm are all required',
                400,
            )
        if len(modes) > 1:
            return error_response(
                'Provide either hsm_key_id (existing) OR '
                'hsm_provider_id+hsm_key_label+hsm_key_algorithm (new), not both',
                400,
            )
        # A locally generated key FIPS mode excludes is refused as such, as on the issue path
        local_alg = None if modes else key_algorithms.get(key_type)
        if local_alg is not None and not local_alg.fips_approved:
            fips_mode.refuse(f'{local_alg.display} keys')

        # An intermediate without a parent would be created as a self-signed root
        if data.get('type') == 'intermediate' and not data.get('parentCAId'):
            return error_response('parentCAId is required for an intermediate CA', 400)

        # Resolve parent CA for intermediate CAs
        caref = None
        if data.get('type') == 'intermediate' and data.get('parentCAId'):
            parent_ca = db.session.get(CA, int(data['parentCAId']))
            if not parent_ca:
                return error_response('Parent CA not found', 400)
            if not parent_ca.has_private_key:
                return error_response('Parent CA has no private key', 400)
            if not parent_ca.crt:
                return error_response('Parent CA is awaiting its certificate', 400)
            refusal = chain_refusal(parent_ca, 'Parent CA is revoked and can no longer sign')
            if refusal:
                return error_response(refusal, 400)
            # The parent must be inside its own validity window
            parent_cert = x509.load_pem_x509_certificate(
                base64.b64decode(parent_ca.crt), default_backend()
            )
            from utils.ca_signing_window import check_issuer_window
            try:
                check_issuer_window(parent_cert)
            except ValueError as e:
                return error_response(str(e).replace('Issuing CA certificate', 'Parent CA certificate'), 400)
            caref = parent_ca.refid

        username = g.user.username if hasattr(g, 'user') else (g.current_user.username if hasattr(g, 'current_user') else 'system')

        # No ceiling of policy (#497): the duration only ends before 9999-12-31T23:59:59Z, or
        # never with no_expiry (notAfter 99991231235959Z), under a parent without expiry.
        # validityDays, when given, takes precedence for a CA that does not
        # last a whole number of years (#378).
        from utils import no_expiry as no_expiry_mod
        if 'noExpiry' in data and 'no_expiry' not in data:
            data['no_expiry'] = data['noExpiry']
        no_expiry, no_expiry_err = no_expiry_mod.requested(data, 'validityDays', 'validityYears')
        if no_expiry_err:
            return error_response(no_expiry_err, 400)
        if no_expiry and data.get('type') not in ('root', 'intermediate', None):
            return error_response('no_expiry applies to a root or an intermediate CA', 400)
        if no_expiry and data.get('cabfMode', data.get('cabf_mode')) is True:
            return error_response(no_expiry_mod.cabf_ca_refusal(root=not caref), 400)
        if no_expiry and caref:
            refusal = no_expiry_mod.issuer_refusal(parent_cert.not_valid_after_utc, parent_ca, 'parent CA')
            if refusal:
                return error_response(refusal[0].upper() + refusal[1:], 400)
        raw_days = data.get('validityDays')
        if no_expiry:
            validity_days = None
        elif raw_days is not None and raw_days != '':
            validity_days = coerce_validity_days(raw_days)
            if validity_days is None or not validity_days_in_range(validity_days):
                return error_response(f'validityDays must be an integer ({days_rule()})', 400)
        else:
            raw_validity = data.get('validityYears')
            if raw_validity is None or raw_validity == '':
                validity_years = 10
            else:
                # A boolean or a fractional year is refused, as for validityDays
                validity_years = coerce_validity_days(raw_validity)
                if validity_years is None:
                    return error_response('Invalid validityYears', 400)
            if validity_years < 1 or not validity_days_in_range(validity_years * 365):
                return error_response(f'validityYears must be {days_rule()}', 400)
            validity_days = validity_years * 365

        # Cap description (stored in CA.descr, ends up in UI + audit logs)
        description = data.get('description') or data.get('commonName')
        if description and len(description) > _MAX_DESCRIPTION_LEN:
            return error_response(
                f'description too long (max {_MAX_DESCRIPTION_LEN} chars)', 400
            )

        # Validate optional X.509 extension parameters (defense-in-depth: these
        # land in the cert and must be sane integers / bounded lists).
        path_length = data.get('pathLength')
        if path_length is not None and path_length != '':
            try:
                path_length = int(path_length)
            except (TypeError, ValueError):
                return error_response('pathLength must be an integer', 400)
            if not 0 <= path_length <= _MAX_PATH_LENGTH:
                return error_response(
                    f'pathLength must be between 0 and {_MAX_PATH_LENGTH}', 400
                )
        else:
            path_length = None

        inhibit_any_policy = data.get('inhibitAnyPolicy')
        if inhibit_any_policy is not None and inhibit_any_policy != '':
            try:
                inhibit_any_policy = int(inhibit_any_policy)
            except (TypeError, ValueError):
                return error_response('inhibitAnyPolicy must be an integer', 400)
            if not 0 <= inhibit_any_policy <= _MAX_PATH_LENGTH:
                return error_response(
                    f'inhibitAnyPolicy must be between 0 and {_MAX_PATH_LENGTH}', 400
                )
        else:
            inhibit_any_policy = None

        for pc_field in ('policyConstraintsRequire', 'policyConstraintsInhibit'):
            pc_val = data.get(pc_field)
            if pc_val is not None and pc_val != '':
                try:
                    pc_int = int(pc_val)
                except (TypeError, ValueError):
                    return error_response(f'{pc_field} must be an integer', 400)
                if not 0 <= pc_int <= _MAX_PATH_LENGTH:
                    return error_response(
                        f'{pc_field} must be between 0 and {_MAX_PATH_LENGTH}', 400
                    )
                data[pc_field] = pc_int

        # Validate NameConstraints subtree lists ({type, value} objects, the
        # shape stored on the CA and turned into the critical extension).
        nc_permitted, nc_err = _normalize_name_constraints(
            data.get('nameConstraintsPermitted'), 'nameConstraintsPermitted'
        )
        if nc_err:
            return error_response(nc_err, 400)
        nc_excluded, nc_err = _normalize_name_constraints(
            data.get('nameConstraintsExcluded'), 'nameConstraintsExcluded'
        )
        if nc_err:
            return error_response(nc_err, 400)
        if (nc_permitted or nc_excluded) and data.get('type') == 'external':
            return error_response(
                'Name constraints cannot be set on an external-CSR CA; they '
                'are applied by the signing CA when it issues the certificate',
                400,
            )

        # Validate SIA URLs (same rules as AIA/CDP/OCSP)
        sia_urls_validated, sia_err = _normalize_url_list(data.get('siaUrls'), 'siaUrls')
        if sia_err:
            return error_response(sia_err, 400)

        is_root = not caref
        raw_digest = data.get('digest') or data.get('hashAlgorithm')
        # 'auto' follows the key: for an HSM key that is the HSM algorithm,
        # not the local key_type default (#366).
        if hsm_key_id:
            hsm_key = db.session.get(HsmKey, int(hsm_key_id)) if str(hsm_key_id).isdigit() else None
            hsm_key_algorithm_for_digest = hsm_key.algorithm if hsm_key else None
        else:
            hsm_key_algorithm_for_digest = hsm_key_algorithm
        digest_key_type = _hsm_digest_key_type(hsm_key_algorithm_for_digest, key_type)
        if hsm_key_id or hsm_provider_id:
            if hsm_key_id:
                chosen_provider = hsm_key.provider if hsm_key else None
            else:
                chosen_provider = (db.session.get(HsmProvider, int(hsm_provider_id))
                                   if str(hsm_provider_id).isdigit() else None)
            algorithm_refusal = (HsmService.algorithm_refusal(chosen_provider.type, hsm_key_algorithm_for_digest)
                                 if chosen_provider else None)
            if algorithm_refusal:
                return error_response(algorithm_refusal, 400)
        # The parent signs an intermediate: its key decides whether a digest applies,
        # and 'auto' follows the child key only when both keys take one.
        signer_key_type = digest_key_type
        signer_default = None
        if caref and data.get('type') != 'external':
            parent_pub = parent_cert.public_key()
            if (not key_algorithms.needs_digest(parent_pub)
                    or default_digest_for_key_type(digest_key_type) is None):
                parent_alg = key_algorithms.get(key_algorithms.label_for_public_key(parent_pub))
                if parent_alg is not None:
                    signer_key_type = parent_alg.trust_store_id or parent_alg.label
                else:
                    # Outside the registry (RSA-8192, DSA): takes a digest, its own by default
                    signer_key_type = None
                    signer_default = key_algorithms.default_digest_for_key(parent_pub)
        if signer_key_type is None and str(raw_digest or 'auto').strip().lower() == 'auto':
            digest, digest_err = signer_default, None
        else:
            digest, digest_err = resolve_digest(raw_digest, signer_key_type)
        if digest_err:
            return error_response(digest_err, 400)
        digest_explicit = digest is not None and str(raw_digest or 'auto').strip().lower() != 'auto'
        # 'auto' never signs an intermediate below the parent key's own hash
        if (caref and data.get('type') != 'external' and digest is not None
                and not digest_explicit and key_algorithms.needs_digest(parent_cert.public_key())):
            digest = stronger_digest(digest, digest_for_key(parent_cert.public_key()))
        notices = []
        if digest is None and str(raw_digest or 'auto').strip().lower() != 'auto':
            notices.append(notices_mod.digest_ignored(
                raw_digest, key_algorithms.normalize_label(signer_key_type) or signer_key_type))

        signature_scheme, scheme_err = normalize_signature_scheme(data.get('signatureScheme'))
        if scheme_err:
            return error_response(scheme_err, 400)
        if signature_scheme == 'pss':
            hsm_type = None
            if hsm_key_id:
                hsm_type = hsm_key.provider.type if hsm_key and hsm_key.provider else 'unknown'
            elif hsm_provider_id:
                provider = db.session.get(HsmProvider, int(hsm_provider_id))
                hsm_type = provider.type if provider else 'unknown'
            refusal = pss_refusal(str(digest_key_type).isdigit(), hsm_type)
            if refusal:
                return error_response(refusal, 400)

        raw_ku = data.get('keyUsage')
        if raw_ku is None and data.get('key_usage') is not None:
            raw_ku = data.get('key_usage')
        if raw_ku is None:
            key_usage = default_key_usage_for_ca(is_root, digest_key_type)
        else:
            ku_err = validate_ca_key_usage(raw_ku)
            if ku_err:
                return error_response(ku_err, 400)
            key_usage = list(dict.fromkeys(s.strip() for s in raw_ku if isinstance(s, str)))

        # External-CSR mode (#298): generate the key pair + CA CSR now, the
        # certificate is installed later via POST /cas/<id>/certificate.
        # validityYears/parentCAId/EKU/constraints are decided by the external
        # signer and deliberately not consumed here.
        if data.get('type') == 'external':
            ca = CAService.create_external_ca(
                descr=description,
                dn=dn,
                key_type=key_type,
                digest=digest,
                username=username,
                path_length=path_length,
                key_usage=key_usage if raw_ku is not None else None,
                hsm_provider_id=int(hsm_provider_id) if hsm_provider_id else None,
                hsm_key_id=int(hsm_key_id) if hsm_key_id else None,
                hsm_key_label=hsm_key_label,
                hsm_key_algorithm=hsm_key_algorithm,
                named_urls=bool(data.get('namedUrls')),
                signature_scheme=signature_scheme,
                compliance_profile=compliance_profile,
                tag=tag,
            )
            ca_dict = ca.to_dict()
            from services.webhook_service import emit_ca_created
            emit_ca_created(ca_dict, actor=username)
            return created_response(
                data=ca_dict,
                message='CA created, awaiting certificate from external CA',
                meta=notices_mod.meta_with_notices(notices),
            )

        raw_eku = data.get('extendedKeyUsage')
        if raw_eku is None and data.get('extended_key_usage') is not None:
            raw_eku = data.get('extended_key_usage')
        if raw_eku is None:
            extended_key_usage = None
        else:
            extended_key_usage, eku_err = normalize_ca_eku(raw_eku, is_root)
            if eku_err:
                return error_response(eku_err, 400)

        options = dict(
            descr=description,
            key_type=key_type,
            validity_days=validity_days,
            no_expiry=no_expiry,
            digest=digest,
            path_length=path_length,
            name_constraints_permitted=nc_permitted,
            name_constraints_excluded=nc_excluded,
            policy_constraints_require=data.get('policyConstraintsRequire'),
            policy_constraints_inhibit=data.get('policyConstraintsInhibit'),
            inhibit_any_policy=inhibit_any_policy,
            sia_urls=sia_urls_validated,
            key_usage=key_usage,
            extended_key_usage=extended_key_usage,
            hsm_provider_id=int(hsm_provider_id) if hsm_provider_id else None,
            hsm_key_id=int(hsm_key_id) if hsm_key_id else None,
            hsm_key_label=hsm_key_label,
            hsm_key_algorithm=hsm_key_algorithm,
            named_urls=bool(data.get('namedUrls')),
            # 'auto' (or nothing) is no choice: it yields to the policies
            digest_explicit=digest_explicit,
            signature_scheme=signature_scheme,
            compliance_profile=compliance_profile,
            cabf_mode=cabf_mode,
            cabf_validation_type=cabf_validation_type,
            tag=tag,
        )
        # A subordinate is an issuance of its parent, held by the parent's policies; a root signs itself
        if caref:
            refused = comment_error(data)
            if refused:
                return error_response(refused, 400)
            policy, approval = ca_approval.queue_creation(
                g.current_user, parent_ca, dn, options, data.get('approval_comment'))
            if approval is not None:
                return success_response(data=approval_gate.approval_payload(policy, approval),
                                        message='CA creation waiting for approval',
                                        meta=notices_mod.meta_with_notices(notices))
        ca = CAService.create_internal_ca(dn=dn, caref=caref, username=username, **options)

        # Single lifecycle event — bus fans out to webhook + email + WebSocket.
        # Snapshot before emit: subscribers may commit and expire the instance.
        ca_dict = ca.to_dict()
        from services.webhook_service import emit_ca_created
        emit_ca_created(ca_dict, actor=username)

        return created_response(
            data=ca_dict,
            message='CA created successfully',
            meta=notices_mod.meta_with_notices(notices),
        )
    except (FipsRestricted, HaRestricted):
        raise
    except HsmKeyBound as e:
        return error_response(str(e), 409)
    except approval_gate.PairApprovalConflict as e:
        db.session.rollback()
        return approval_gate.new_request_conflict(e)
    except IssuerWithdrawn as e:
        db.session.rollback()
        return error_response(str(e), 409)
    except ValueError as e:
        # Validation errors (HSM key conflicts, missing fields, etc.) -- surface to user
        logger.info(f"CA creation validation error: {e}")
        return error_response(str(e), 400)
    except (HsmKeyExistsError, LockBusyError) as e:
        return error_response(str(e), 409)
    except (ParentGone, IssuerGone):
        # The parent's tree was deleted between the request's read and the sub-CA's write
        db.session.rollback()
        return error_response('The parent CA was deleted meanwhile', 409)
    except Exception as e:
        logger.error(f"Failed to create CA: {e}")
        return error_response("Failed to create CA", 500)


def ca_certificate_fields(ca, crl_status, next_crl_update):
    """The detail's fields read from *ca*'s certificate (a row or an unsaved one), with its CRL state."""
    out = {}
    try:
        details = CAService.ca_details_of(ca)
        fingerprints = details.get('fingerprints', {})
        key_algo, key_size = _public_key_summary(x509.load_pem_x509_certificate(
            base64.b64decode(ca.crt), default_backend()).public_key())
        out.update({
            'commonName': details.get('subject', {}).get('CN', ca.descr),
            'org': details.get('subject', {}).get('O', ''),
            'country': details.get('subject', {}).get('C', ''),
            'keyAlgo': key_algo,
            'keySize': key_size,
            'fingerprint': fingerprints.get('sha256', ''),
            'thumbprint_sha256': fingerprints.get('sha256', ''),
            'thumbprint_sha1': fingerprints.get('sha1', ''),
            'signature_algorithm': details.get('signature_algorithm'),
            'crlStatus': crl_status,
            'nextCrlUpdate': next_crl_update
        })
        from utils.serial_format import format_serial_colon
        serial_raw = details.get('serial_number')
        if serial_raw:
            # Hexadecimal here: read as such, "1234" would pass for a decimal
            out['serial_number'] = format_serial_colon(int(serial_raw, 16))
    except Exception:
        # Fallback if parsing fails
        pass

    # Parse X.509 extensions from CA certificate
    try:
        from utils.cert_extensions import parse_certificate_extensions
        out['extensions'] = parse_certificate_extensions(ca.crt)
    except Exception:
        pass
    return out


@bp.route('/api/v2/cas/<int:ca_id>', methods=['GET'])
@require_auth(['read:cas'], ca_scoped=True)
def get_ca(ca_id):
    """Get CA details"""
    ca = ca_scope.usable_ca(ca_id, 'read:cas')

    # Get basic model data
    ca_data = ca.to_dict()

    # Add certificate count
    certificates = ca_scope.scope_of('read:certificates')
    cert_count = (Certificate.query.filter(Certificate.caref == ca.refid, current_condition()).count()
                  if ca_scope.covers(certificates, ca.id) else 0)
    if certificates is ca_scope.ALL and cert_count == 0 and ca_data.get('common_name'):
        # The listing's match: the CN escaped as stored, on both backends
        from services.ca import list_prefetch
        cert_count = list_prefetch.count_by_issuer_cn(
            list_prefetch.issuer_counts(), ca_data['common_name'])
    ca_data['certs'] = cert_count
    # The certificates it carried before, valid until their end unless revoked
    from services.ca import cross_certs
    with cross_certs.without_storing():
        ca_data['previous_certificates'] = [
            {**row.to_dict(), 'issuer_held': cross_certs.issuer_of(row) is not None} for row in ca.previous_certificates]

    # Get CRL status
    crl_status = 'Not Generated'
    next_crl_update = 'N/A'
    try:
        from services.crl_service import CRLService
        crl_info = CRLService.get_crl_info(ca_id)
        if crl_info and crl_info.get('exists'):
            crl_status = 'Active'
            next_crl_update = crl_info.get('next_update', 'N/A')
    except Exception:
        pass

    ca_data.update(ca_certificate_fields(ca, crl_status, next_crl_update))
    # Where its revocation stands at the issuer; null for a CA that is not revoked
    from services.revocation_publication import as_data, publication_of_ca
    ca_data['revocation_publication'] = as_data(publication_of_ca(ca))
    return success_response(data=ca_data)


_CA_SWITCHES = Body({key: BOOL for key in (
    'ocsp_enabled', 'cdp_enabled', 'aia_ca_issuers_enabled', 'cps_enabled', 'namedUrls')})


@bp.route('/api/v2/cas/<int:ca_id>', methods=['PATCH'])
@require_auth(['write:cas'])
def update_ca(ca_id):
    """
    Update CA settings (OCSP, CDP, etc.)

    Body (all optional):
        name: Display name (trimmed, 1 to 255 characters); the certificate is unchanged
        description: Free text (at most 1000 characters, line feed and tab kept); '' or null clears it
        tag: Free tag that sorts CAs in lists (at most 64 characters), no right attached; '' or null clears it
        ocsp_enabled: bool - Enable OCSP responder
        ocsp_url: string - OCSP responder URL
        cdp_enabled: bool - Enable CRL Distribution Point
        cdp_url: string - CRL Distribution Point URL
        shortLivedRevocation (short_lived_revocation): bool - leaves of 7 days or less keep
            CDP and OCSP instead of carrying noRevAvail (RFC 9608)
        cabfMode (cabf_mode): bool - CA/Browser Forum mode (#483); turning it on runs the
            preflight of GET /cabf-preflight, a blocker answers 409 with its findings
        cabfValidationType (cabf_validation_type): dv, ov, iv or ev; null clears it
    """

    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)

    data = request.json or {}
    # The service switches are JSON booleans; the other fields keep their own checks
    refused = _CA_SWITCHES.refuse({k: v for k, v in data.items() if k in _CA_SWITCHES.fields})
    if refused:
        return refused

    # A pending external-CSR CA has no certificate: CDP/OCSP would advertise
    # services it cannot serve.
    if ca.is_pending and (data.get('cdp_enabled') or data.get('ocsp_enabled')):
        return error_response(
            'Cannot enable CDP/OCSP on a CA awaiting its certificate', 400
        )

    # Checked before any field changes: a refused scheme leaves the CA as it was
    new_scheme = None
    if 'signatureScheme' in data or 'signature_scheme' in data:
        raw_scheme = data.get('signatureScheme', data.get('signature_scheme'))
        # A blank value names no scheme: it must not switch a PSS CA back to v1.5
        if raw_scheme in (None, ''):
            return error_response('signatureScheme must be pkcs1v15 or pss', 400)
        new_scheme, scheme_err = normalize_signature_scheme(raw_scheme)
        if scheme_err:
            return error_response(scheme_err, 400)
        if new_scheme == 'pss' and ca.signature_scheme != 'pss':
            refusal = ca_pss_refusal(ca)
            if refusal:
                return error_response(refusal, 400)

    # Same rule: validated before any mutation; null or '' removes the profile.
    # It binds future issuance only, nothing already issued is re-checked.
    new_profile, profile_changed = None, False
    if 'complianceProfile' in data or 'compliance_profile' in data:
        new_profile, profile_err = compliance_profiles.normalize(
            data.get('complianceProfile', data.get('compliance_profile')))
        if profile_err:
            return error_response(profile_err, 400)
        profile_changed = True

    new_hidden = None
    if 'issuanceHidden' in data or 'issuance_hidden' in data:
        new_hidden = data.get('issuanceHidden', data.get('issuance_hidden'))
        if not isinstance(new_hidden, bool):
            return error_response('issuanceHidden must be true or false', 400)

    new_unique = None
    if 'enforceUniqueSubject' in data or 'enforce_unique_subject' in data:
        new_unique = data.get('enforceUniqueSubject', data.get('enforce_unique_subject'))
        if not isinstance(new_unique, bool):
            return error_response('enforceUniqueSubject must be true or false', 400)

    new_short_lived = None
    if 'shortLivedRevocation' in data or 'short_lived_revocation' in data:
        new_short_lived = data.get('shortLivedRevocation', data.get('short_lived_revocation'))
        if not isinstance(new_short_lived, bool):
            return error_response('shortLivedRevocation must be true or false', 400)

    # CA/Browser Forum mode (#483): turned on after its preflight, kept on a TLS subordinate of a CA in it
    from services.cabf import activation as cabf_activation, preflight as cabf_preflight
    from services.cabf.revocation import cdp_off_refusal
    new_cabf = None
    if 'cabfMode' in data or 'cabf_mode' in data:
        new_cabf = data.get('cabfMode', data.get('cabf_mode'))
        if not isinstance(new_cabf, bool):
            return error_response('cabfMode must be true or false', 400)
    cabf_type_given = 'cabfValidationType' in data or 'cabf_validation_type' in data
    new_cabf_type = None
    if cabf_type_given:
        new_cabf_type, cabf_type_err = cabf_activation.normalize_validation_type(
            data.get('cabfValidationType', data.get('cabf_validation_type')))
        if cabf_type_err:
            return error_response(cabf_type_err, 400)
    if new_cabf is False and ca.cabf_mode:
        refusal = cabf_preflight.deactivation_refusal(ca)
        if refusal:
            return error_response(refusal, 409)
    if 'cdp_enabled' in data:
        refusal = cdp_off_refusal(ca, bool(data['cdp_enabled']),
                                  bool(ca.cabf_mode) if new_cabf is None else new_cabf)
        if refusal:
            return error_response(refusal, 409)

    label_error = ('name' in data and ca_labels.name_error(data['name'])) or \
        ('description' in data and ca_labels.description_error(data['description']))
    new_tag, tag_error = ca_tags.to_store(data.get('tag'), own_id=ca.id)
    if label_error or tag_error:
        return error_response(label_error or tag_error, 400)

    # Track which fields actually changed for the audit log
    changed = []

    # The display name and the description are the operator's: both values go to the audit log
    if 'name' in data:
        new_name = data['name'].strip()
        if new_name != ca.descr:
            changed.append(f'name "{ca.descr}" -> "{new_name}"')
            ca.descr = new_name
    if 'description' in data:
        new_description = ca_labels.stored_description(data['description'])
        if new_description != ca.description:
            changed.append(f'description "{ca.description or ""}" -> "{new_description or ""}"')
            ca.description = new_description
    if 'tag' in data and new_tag != ca.tag:
        changed.append(f'tag "{ca.tag or ""}" -> "{new_tag or ""}"')
        ca.tag = new_tag
    if 'namedUrls' in data:
        want = bool(data['namedUrls'])
        if not want and ca.url_slug:
            return error_response('Named URLs cannot be disabled once enabled', 400)
        if want and not ca.url_slug:
            from services.ca.ca_creation import CACreationMixin
            slug = CACreationMixin._unique_url_slug(ca.descr)
            if not slug:
                return error_response('Cannot derive a URL slug from the CA name', 400)
            old_ref = ca.refid or ''
            ca.url_slug = slug
            # Re-materialize the auto-generated protocol URLs so new issuance
            # embeds the named form. Custom URLs are left untouched ({ca_refid}
            # templates resolve through url_ref at issuance and follow the slug).
            if old_ref:
                ca.set_cdp_urls([u.replace(f'/cdp/{old_ref}.crl', f'/cdp/{slug}.crl')
                                 for u in ca.get_cdp_urls()])
                ca.set_aia_urls([u.replace(f'/ca/{old_ref}.cer', f'/ca/{slug}.cer')
                                 for u in ca.get_aia_urls()])
            changed.append('namedUrls')
    if 'ocsp_enabled' in data:
        new_val = bool(data['ocsp_enabled'])
        if new_val != bool(ca.ocsp_enabled):
            changed.append('ocsp_enabled')
        ca.ocsp_enabled = new_val
        primary_ocsp = ca.get_primary_ocsp_url()
        if ca.ocsp_enabled and _needs_protocol_url(primary_ocsp):
            base_url = get_protocol_base_url()
            if not base_url:
                return error_response('Cannot auto-generate OCSP URL: configure a FQDN or Protocol Base URL in Settings first', 400)
            ca.set_ocsp_urls([f"{base_url}/ocsp"])
    for field, setter in (
        ('ocsp_url', ca.set_ocsp_urls),
        ('ocsp_urls', ca.set_ocsp_urls),
    ):
        if field in data:
            urls, err = _normalize_url_list(data[field], field)
            if err:
                return error_response(err, 400)
            setter(urls or [])
            changed.append(field)
    if 'cdp_enabled' in data:
        new_val = bool(data['cdp_enabled'])
        if new_val != bool(ca.cdp_enabled):
            changed.append('cdp_enabled')
        ca.cdp_enabled = new_val
        primary_cdp = ca.get_primary_cdp_url()
        if ca.cdp_enabled and _needs_protocol_url(primary_cdp):
            base_url = get_protocol_base_url()
            if not base_url:
                return error_response('Cannot auto-generate CDP URL: configure a FQDN or Protocol Base URL in Settings first', 400)
            ca.set_cdp_urls([f"{base_url}/cdp/{ca.url_ref}.crl"])
    for field, setter in (
        ('cdp_url', ca.set_cdp_urls),
        ('cdp_urls', ca.set_cdp_urls),
    ):
        if field in data:
            urls, err = _normalize_url_list(data[field], field)
            if err:
                return error_response(err, 400)
            setter(urls or [])
            changed.append(field)
    if 'aia_ca_issuers_enabled' in data:
        new_val = bool(data['aia_ca_issuers_enabled'])
        if new_val != bool(ca.aia_ca_issuers_enabled):
            changed.append('aia_ca_issuers_enabled')
        ca.aia_ca_issuers_enabled = new_val
        primary_aia = ca.get_primary_aia_url()
        if ca.aia_ca_issuers_enabled and _needs_protocol_url(primary_aia):
            base_url = get_protocol_base_url()
            if not base_url:
                return error_response('Cannot auto-generate AIA URL: configure a FQDN or Protocol Base URL in Settings first', 400)
            ca.set_aia_urls([f"{base_url}/ca/{ca.url_ref}.cer"])
    for field, setter in (
        ('aia_ca_issuers_url', ca.set_aia_urls),
        ('aia_ca_issuers_urls', ca.set_aia_urls),
    ):
        if field in data:
            urls, err = _normalize_url_list(data[field], field)
            if err:
                return error_response(err, 400)
            setter(urls or [])
            changed.append(field)
    # CPS fields
    if 'cps_enabled' in data:
        new_val = bool(data['cps_enabled'])
        if new_val != bool(ca.cps_enabled):
            changed.append('cps_enabled')
        ca.cps_enabled = new_val
    if 'cps_uri' in data:
        err = _validate_protocol_url(data['cps_uri'] or '', 'cps_uri')
        if err and data['cps_uri']:
            return error_response(err, 400)
        ca.cps_uri = data['cps_uri']
        changed.append('cps_uri')
    if 'cps_oid' in data:
        oid = (data['cps_oid'] or '').strip()
        if oid:
            if len(oid) > _MAX_OID_LEN or not _OID_RE.match(oid):
                return error_response('cps_oid must be a valid OID (e.g. 2.5.29.32.0)', 400)
        ca.cps_oid = oid or '2.5.29.32.0'
        changed.append('cps_oid')
    # Offline state is mutated EXCLUSIVELY through the dedicated /offline and
    # /restore endpoints (they enforce password complexity + real key
    # encryption / decryption). Silently ignore any attempt to set
    # offline/offline_reason/offline_mode through the generic update path.
    # Only what the CA signs from now on: issued certificates keep their signature
    old_scheme = ca.signature_scheme or 'pkcs1v15'
    if new_scheme is not None and new_scheme != old_scheme:
        ca.signature_scheme = new_scheme
        changed.append(f'signature_scheme {old_scheme} -> {new_scheme}')
    if profile_changed and new_profile != ca.compliance_profile:
        changed.append(f'compliance_profile {ca.compliance_profile or "none"} -> '
                       f'{new_profile or "none"}')
        ca.compliance_profile = new_profile
    if new_hidden is not None and new_hidden != bool(ca.issuance_hidden):
        ca.issuance_hidden = new_hidden
        changed.append('hidden from issuance pickers' if new_hidden else 'listed in issuance pickers')
    unique_turned_on = new_unique is True and not ca.enforce_unique_subject
    if new_unique is not None and new_unique != bool(ca.enforce_unique_subject):
        ca.enforce_unique_subject = new_unique
        changed.append('unique subject enforced' if new_unique else 'unique subject no longer enforced')
    # Leaves signed from now on: a short-lived one keeps CDP and OCSP instead of noRevAvail (RFC 9608)
    if new_short_lived is not None and new_short_lived != bool(ca.short_lived_revocation):
        ca.short_lived_revocation = new_short_lived
        changed.append('revocation published for short-lived certificates' if new_short_lived
                       else 'short-lived certificates issued with noRevAvail')
    if new_cabf is True and not ca.cabf_mode:
        # Judged on the CA as this request leaves it; a blocker leaves it as it was
        findings = cabf_preflight.activation_findings(ca)
        if cabf_preflight.blockers(findings):
            db.session.rollback()
            return _activation_refused(findings)
        from utils.datetime_utils import utc_now
        ca.cabf_mode = True
        ca.cabf_enabled_at = utc_now()
        changed.append('cabf_mode off -> on')
    elif new_cabf is False and ca.cabf_mode:
        ca.cabf_mode = False
        ca.cabf_enabled_at = None
        changed.append('cabf_mode on -> off')
    # A CA in the mode always has a type: cleared, it falls back to the default, audited as stored
    final_type = new_cabf_type if cabf_type_given else ca.cabf_validation_type
    if ca.cabf_mode and not final_type:
        final_type = cabf_activation.default_validation_type(None)
    if final_type != ca.cabf_validation_type:
        if cabf_type_given:
            changed.append(f'cabf_validation_type {ca.cabf_validation_type or "none"} -> {final_type or "none"}')
        ca.cabf_validation_type = final_type
    for forbidden in ('offline', 'offline_reason', 'offline_mode'):
        if forbidden in data:
            logger.warning(
                "Ignoring attempt to mutate '%s' through PUT /api/v2/cas/%s "
                "(use /offline or /restore instead)",
                forbidden, ca_id
            )

    turned_on = 'cabf_mode off -> on' in changed
    if turned_on or ('cdp_enabled' in data and not data['cdp_enabled']):
        # Written, then judged again on the row as other requests left it: a concurrent change
        # of the mode or of CRL regeneration waits for this write or is seen here (BR 4.9.7)
        try:
            db.session.flush()
        except Exception as e:  # noqa: BLE001 - the same answer as a failed commit
            db.session.rollback()
            logger.error(f"Failed to update CA: {e}")
            return error_response('Failed to update CA', 500)
        db.session.refresh(ca)
        refusal = cdp_off_refusal(ca, ca.cdp_enabled) if 'cdp_enabled' in data else None
        findings = cabf_preflight.activation_findings(ca) if turned_on and not refusal else []
        if refusal or cabf_preflight.blockers(findings):
            db.session.rollback()
            return error_response(refusal, 409) if refusal else _activation_refused(findings)
    if turned_on:
        from models.generated_key import record_older_node_keys
        record_older_node_keys()  # no older node runs (preflight): what one generated is recorded

    try:
        db.session.commit()
        if turned_on or any(c.startswith('signature_scheme ') for c in changed):
            # A cached OCSP answer would keep the previous scheme, or answer as before the mode
            from services.ocsp_service import OCSPService
            OCSPService.invalidate_ca_cache(ca_id)
        if turned_on:
            _publish_crl_in_mode(ca)

        # Audit log
        AuditService.log_action(
            action='ca_updated',
            resource_type='ca',
            resource_id=ca_id,
            resource_name=ca.descr,
            details=f'CA {ca.descr} updated: {", ".join(changed) if changed else "no changes"}',
            success=True
        )

        username = g.current_user.username if hasattr(g, 'current_user') else 'system'
        ca_dict = ca.to_dict()
        from services.webhook_service import emit_ca_updated
        # The tag as stored: trimmed, in the spelling another CA gives it
        emit_ca_updated(ca_dict, actor=username, changes={**data, **({'tag': ca.tag} if 'tag' in data else {})})
        if unique_turned_on:
            # Checked at issuance only: subjects already shared stay, their holders are refused
            from services.cert.unique_subject import shared_subjects
            shared = shared_subjects(ca)
            ca_dict['shared_subjects'] = len(shared)
            ca_dict['shared_subject_examples'] = shared[:20]

        return success_response(data=ca_dict, message='CA updated successfully')
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to update CA: {e}")
        return error_response('Failed to update CA', 500)


def _activation_refused(findings):
    from services.cabf.preflight import blockers
    return error_response('The CA/Browser Forum mode cannot be turned on: '
                          + '; '.join((f"BR {f['section']}: " if f['section'] != '-' else '') + f['message']
                                      for f in blockers(findings)),
                          409, details={'findings': findings})


def _publish_crl_in_mode(ca):
    """A CA entering the mode serves a CRL it signed in the mode, not the one of before (BR 7.2);
    a failure is audited and the scheduler or the work queue takes it up."""
    if not ca.cdp_enabled or not ca.has_private_key or ca.offline:
        return
    from services.crl_service import CRLService
    try:
        CRLService.generate_crl(ca.id, username=getattr(getattr(g, 'current_user', None), 'username', 'system'))
    except Exception as e:  # noqa: BLE001
        db.session.rollback()
        logger.warning(f"CRL of CA {ca.descr} not regenerated after turning the CA/Browser Forum mode on: {e}")
        AuditService.log_ca('crl_auto_generation_failed', ca,
                            f'Failed to generate the CRL of {ca.descr} after turning the CA/Browser Forum mode on',
                            success=False)


@bp.route('/api/v2/cas/<int:ca_id>/cabf-preflight', methods=['GET'])
@require_auth(['read:cas'], ca_scoped=True)
def cabf_preflight(ca_id):
    """What turning the CA/Browser Forum mode on for this CA would break (#483); changes nothing."""
    from services.cabf import BR_VERSION
    from services.cabf.bindings import issued_before_activation
    from services.cabf.preflight import activation_findings, blockers
    ca = ca_scope.usable_ca(ca_id, 'read:cas')
    findings = activation_findings(ca)
    return success_response(data={
        'ca_id': ca.id, 'cabf_mode': bool(ca.cabf_mode), 'br_version': BR_VERSION,
        'can_enable': not blockers(findings), 'findings': findings,
        # What the CA issued that the mode would refuse; the mode changes none of it
        'issued_before_activation': issued_before_activation(ca)})


@bp.route('/api/v2/cas/<int:ca_id>', methods=['DELETE'])
@require_auth(['delete:cas'])
def delete_ca(ca_id):
    """Delete CA and all dependent records (CRLs, OCSP responses, etc.)"""

    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)

    ca_name = ca.descr or f'CA #{ca_id}'

    blocker = first_blocker(ca_deletion_blockers(ca))
    if blocker:
        return error_response(blocker.message, blocker.status)

    try:
        username = g.current_user.username if hasattr(g, 'current_user') else 'system'
        # Delegate to the service so the CA cert/key files on disk are
        # unlinked and its dependent rows purged along with the DB row
        # instead of leaving them orphaned (audit log and webhook are
        # emitted by the service itself).
        CAService.delete_ca(ca_id=ca_id, username=username)

        return no_content_response()
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to delete CA: {e}")
        return error_response('Failed to delete CA', 500)


@bp.route('/api/v2/cas/kept-revocations', methods=['GET'])
@require_auth(['delete:cas'])
def kept_revocations_preview():
    """How many revocations deleting the CAs ``ids`` (comma-separated) keeps for their return; changes nothing."""
    from services.ca import tree_deletion
    try:
        ids = {int(part) for part in (request.args.get('ids') or '').split(',')}
    except ValueError:
        return error_response('ids must be a comma-separated list of CA ids', 400)
    if len(ids) > MAX_BULK_IDS:
        return error_response(f'Maximum {MAX_BULK_IDS} ids per request', 400)
    # An id no integer column holds names no CA (PostgreSQL refuses to compare it)
    cas = CA.query.filter(CA.id.in_([i for i in ids if 0 < i < 2 ** 31])).order_by(CA.id).all()
    return success_response(data={'kept_revocations': tree_deletion.kept_revocations(cas)})


# A route of its own (#490): the plain DELETE stays global only, this one weighs the caller's
# delete:certificates, which may hold on some CAs only, against every CA of the tree
@bp.route('/api/v2/cas/<int:ca_id>/delete-tree', methods=['GET'])
@require_auth(['delete:cas', 'delete:certificates'], ca_scoped=True)
def delete_tree_preview(ca_id):
    """What deleting the CA with its sub-CAs and their certificates would remove; changes nothing."""
    from services.ca import tree_deletion
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)
    return success_response(data=tree_deletion.preview(ca, actor=getattr(g, 'current_user', None)))


@bp.route('/api/v2/cas/<int:ca_id>/delete-tree', methods=['POST'])
@require_auth(['delete:cas', 'delete:certificates'], ca_scoped=True)
def delete_tree(ca_id):
    """Delete the CA, its sub-CAs and every certificate they issued, all or nothing; the valid
    certificates of CAs in CA/Browser Forum mode are revoked first.
    Body: {"confirm": "<the CA's name>", "revocation_reason": "<optional, cessationOfOperation>"}."""
    from services.ca import tree_deletion
    data = request.get_json(silent=True)
    confirm = data.get('confirm') if isinstance(data, dict) else None
    reason = data.get('revocation_reason') if isinstance(data, dict) else None
    username = g.current_user.username if hasattr(g, 'current_user') else 'system'
    try:
        counts = tree_deletion.delete_tree(ca_id, confirm, username, revocation_reason=reason,
                                           actor=getattr(g, 'current_user', None))
    except tree_deletion.TreeRefused as refused:
        details = {'blockers': refused.blockers} if refused.blockers else {}
        if refused.revoked:
            details['revoked'] = refused.revoked
        return error_response(refused.message, refused.status, details=details or None)
    except Exception:
        return error_response('Failed to delete the CA with what it issued: nothing was deleted', 500)
    return success_response(data={'deleted': counts},
                            message=f"Deleted the CA, {counts['sub_cas']} sub-CA(s) and "
                                    f"{counts['certificates']} certificate(s)")


def announce_ca_revoked(ca, username, reason):
    """Webhook and WebSocket notice of a CA revocation; returns the CA's
    snapshot, taken before the emit (subscribers may commit)."""
    ca_dict = ca.to_dict()
    from services.webhook_service import emit_ca_updated
    emit_ca_updated(ca_dict, actor=username, changes={'revoked': True, 'reason': reason})
    try:
        on_ca_updated(ca.id, ca_dict.get('descr'), {'revoked': True, 'reason': reason})
    except Exception:
        pass
    return ca_dict


@bp.route('/api/v2/cas/<int:ca_id>/revoke', methods=['POST'])
@require_auth(['write:cas'])
def revoke_ca(ca_id):
    """Revoke an intermediate CA from its parent (#343).

    Body (JSON): ``{reason: <RFC 5280 reason name>, invalidity_date?: ISO 8601,
    certificates?: [SHA-256 fingerprint]}``.
    The serial is published on the parent's CRL and answered ``revoked`` by
    the parent's OCSP responder; the CA can no longer sign. Permanent.
    ``certificates`` names the other certificates of its key (GET .../key-certificates) revoked with it;
    without it a compromise revokes every one UCM can, another reason none.
    """
    from services.cabf import CabfRefused
    from utils.revocation_reasons import normalize_revocation_reason, invalid_reason_message

    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)

    # A malformed body must not become an "unspecified" revocation
    data = request.get_json(silent=True)
    if data is None:
        if request.get_data(cache=True).strip():
            return error_response('Invalid JSON body', 400)
        data = {}
    if not isinstance(data, dict):
        return error_response('JSON body must be an object', 400)
    refused = comment_error(data)
    if refused:
        return error_response(refused, 400)
    from services.ca import key_certificates
    try:
        certificates = _fingerprints(data.get('certificates'))
    except ValueError as e:
        return error_response(str(e), 400)
    if ca.revoked:
        if not data.get('reason') or certificates:
            count = sum(e.action == key_certificates.REVOKE for e in key_certificates.still_valid(ca))
            return error_response('CA is already revoked' + (
                f'; {count} other certificate(s) of its key can still be revoked: POST '
                f'/api/v2/cas/{ca_id}/key-certificates/revoke' if count else ''), 409)
        reason = normalize_revocation_reason(data.get('reason'))
        if reason is None:
            return error_response(invalid_reason_message(data.get('reason')), 400)
        return _give_revocation_reason(ca, reason, data)
    try:
        reason, invalidity_at = _revocation_terms(data)
    except ValueError as e:
        return error_response(str(e), 400)

    # Refused at once when no revocation could honour it, then queued when a
    # policy requires approval for revocations under the parent (fail closed).
    # A CA the parent already revoked, by a record or its served CRL, is left to revoke_ca (409, flag restored)
    if not (ca.is_revoked or ca.listed_revoked):
        try:
            parent = CAService.revocation_issuer(ca, reason)
            chosen, left = key_certificates.choose(ca, reason, certificates)
        except CabfRefused:
            raise  # the app handler answers 400 with the requirements
        except ValueError as e:
            return error_response(str(e), 400)
        try:
            from services.approval_gate import approval_payload, queue_ca_revocation
            policy, approval = queue_ca_revocation(
                g.current_user, ca, parent, reason=reason, invalidity_at=invalidity_at,
                comment=data.get('approval_comment'), certificates=certificates, chosen=chosen, left=left)
        except Exception as e:
            logger.error(f"Policy evaluation failed for revocation of CA {ca_id}: {e}", exc_info=True)
            return error_response('Policy evaluation failed; the CA was not revoked', 500)
        if approval is not None:
            return success_response(data=approval_payload(policy, approval),
                                    message='CA revocation submitted for approval')

    username = g.current_user.username if hasattr(g, 'current_user') else 'system'
    try:
        ca, warnings = CAService.revoke_ca(
            ca_id, reason=reason, username=username, invalidity_at=invalidity_at, certificates=certificates
        )
    except CabfRefused:
        db.session.rollback()
        raise
    except ValueError as e:
        db.session.rollback()
        # A CA already revoked, by its flag or by the parent's record, is a conflict, not a bad request
        return error_response(str(e), 409 if 'already revoked' in str(e) else 400)
    except Exception as e:
        db.session.rollback()
        if is_deadlock(getattr(e, '__cause__', None) or e):
            return error_response(DEADLOCK_RETRY, 409)
        logger.error(f"Failed to revoke CA {ca_id}: {e}", exc_info=True)
        return error_response('Failed to revoke CA', 500)

    outcome = ca.key_certificates
    codes = list(getattr(ca, 'revocation_warning_codes', []) or [])
    ca_dict = announce_ca_revoked(ca, username, reason)
    from services.revocation_publication import as_data, publication_of_ca
    publication = publication_of_ca(ca)
    return success_response(data={**ca_dict, 'warnings': warnings, 'warning_codes': codes,
                                  'key_certificates': outcome, 'revocation_publication': as_data(publication)},
                            message=_revocation_message('CA revoked', warnings, outcome, codes, publication))


def _revocation_message(done, warnings, outcome, codes=(), publication=None):
    """What was revoked, what is not published yet, and the certificates of the key still valid.
    *publication* (of the CA itself) says better what the warnings about its parent say."""
    from services.ca.key_certificates import told
    if outcome['revoked']:
        done += f", with {len(outcome['revoked'])} other certificate(s) of its key"
    if publication is not None and not publication.reaches_clients:
        warnings = [publication.sentence()] + [
            text for code, text in zip(codes, warnings) if not code.startswith('parent_')]
    message = done + (', but not fully published: ' + ' '.join(warnings) if warnings else '')
    if outcome['still_valid']:
        message = message.rstrip('.') + '. Still valid with the same key: ' + ', '.join(
            told(e) for e in outcome['still_valid'])
    return message


def _revocation_terms(data):
    """``(reason, invalidity_at)`` a revocation body asks for; ValueError when either is not valid."""
    from datetime import timedelta
    from utils.datetime_utils import utc_now, to_naive_utc
    from utils.revocation_reasons import normalize_revocation_reason, invalid_reason_message
    reason = normalize_revocation_reason(data.get('reason', 'unspecified'))
    if reason is None:
        raise ValueError(invalid_reason_message(data.get('reason')))
    invalidity_raw = data.get('invalidity_date') or data.get('invalidity_at')
    if not invalidity_raw:
        return reason, None
    try:
        invalidity_at = to_naive_utc(datetime.fromisoformat(str(invalidity_raw).strip().replace('Z', '+00:00')))
    except (ValueError, TypeError, OverflowError) as e:
        raise ValueError(f'Invalid invalidity_date: {e}') from e
    if invalidity_at > utc_now() + timedelta(minutes=5):
        raise ValueError('invalidity_date cannot be in the future')
    return reason, invalidity_at


def _fingerprints(value):
    """The SHA-256 fingerprints a body lists, lower case without separators; None when it lists none."""
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > 1000 or not all(isinstance(f, str) for f in value):
        raise ValueError('certificates must be a list of SHA-256 fingerprints')
    return [f.replace(':', '').strip().lower() for f in value]


@bp.route('/api/v2/cas/<int:ca_id>/key-certificates/revoke', methods=['POST'])
@require_auth(['write:cas'])
@require_json_body
def revoke_key_certificates(ca_id):
    """Revoke certificates of a CA's key beside the one it holds: a replaced one, a cross-certificate, or
    what stayed valid when the CA was revoked. Approval policies apply as on the revocation of the CA.

    Body: ``{certificates: [SHA-256 fingerprint], reason, invalidity_date?, approval_comment?}``.
    """
    from services.ca import key_certificates
    from services.cabf import CabfRefused
    ca = db.session.get(CA, ca_id)
    if ca is None:
        return error_response('CA not found', 404)
    data = request.json
    refused = comment_error(data)
    if refused:
        return error_response(refused, 400)
    try:
        certificates = _fingerprints(data.get('certificates'))
        if not certificates:
            raise ValueError('certificates is required')
        reason, invalidity_at = _revocation_terms(data)
    except ValueError as e:
        return error_response(str(e), 400)
    try:
        chosen, left = key_certificates.choose(ca, reason, certificates)
        concerned = chosen + key_certificates.missing_reasons(ca, reason, certificates)
        from services.approval_gate import approval_payload, queue_ca_revocation
        policy, approval = (None, None) if not concerned else queue_ca_revocation(
            g.current_user, ca, None, reason=reason, invalidity_at=invalidity_at,
            comment=data.get('approval_comment'), certificates=certificates, chosen=concerned, left=left)
    except CabfRefused:
        raise  # the app handler answers 400 with the requirements
    except ValueError as e:
        return error_response(str(e), 400)
    except Exception as e:
        logger.error(f"Policy evaluation failed for the certificates of the key of CA {ca.id}: {e}", exc_info=True)
        return error_response('Policy evaluation failed; nothing was revoked', 500)
    if approval is not None:
        return success_response(data=approval_payload(policy, approval),
                                message='CA revocation submitted for approval')
    username = g.current_user.username if hasattr(g, 'current_user') else 'system'
    try:
        ca, warnings = CAService.revoke_key_certificates(ca.id, certificates, reason, username, invalidity_at)
    except CabfRefused:
        db.session.rollback()
        raise
    except ValueError as e:
        db.session.rollback()
        return error_response(str(e), 409 if 'already revoked' in str(e) else 400)
    except Exception as e:
        db.session.rollback()
        if is_deadlock(e):
            return error_response(DEADLOCK_RETRY, 409)
        logger.error(f"Failed to revoke certificates of the key of CA: {e}", exc_info=True)
        return error_response('Failed to revoke the certificates', 500)
    outcome, codes = ca.key_certificates, ca.revocation_warning_codes
    return success_response(
        data={**ca.to_dict(), 'warnings': warnings, 'warning_codes': codes, 'key_certificates': outcome},
        message=_revocation_message(f"{len(outcome['revoked'])} certificate(s) of the CA key revoked", warnings,
                                    {**outcome, 'revoked': []}))


@bp.route('/api/v2/cas/<int:ca_id>/key-certificates', methods=['GET'])
@require_auth(['read:cas'], ca_scoped=True)
def key_certificates_of_ca(ca_id):
    """The other certificates of this CA's key UCM knows: replaced ones, cross-certificates, copies held as
    another CA, each with its state and who can revoke it."""
    from services.ca import key_certificates
    ca = ca_scope.usable_ca(ca_id, 'read:cas')
    # A copy held as a CA outside the caller's scope is not shown
    return success_response(data=[entry for e in key_certificates.others(ca)
                                  if (entry := e.to_dict())['ca_id'] is not None])


def _give_revocation_reason(ca, reason, data):
    """BR 7.2.2: a CA revoked without a reason the mode publishes is given one, under the approval
    policies of its revocation; nothing else changes."""
    from services.cabf import CabfRefused
    try:
        issuer, _record = CAService.revocation_reason_record(ca, reason)
    except CabfRefused:
        raise  # the app handler answers 400 with the requirements
    except ValueError as e:
        return error_response(str(e), 409)
    try:
        from services.approval_gate import approval_payload, queue_ca_revocation
        policy, approval = queue_ca_revocation(g.current_user, ca, issuer, reason=reason, reason_only=True,
                                               comment=data.get('approval_comment'))
    except Exception as e:
        logger.error(f"Policy evaluation failed for the revocation reason of CA {ca.id}: {e}", exc_info=True)
        return error_response('Policy evaluation failed; the revocation reason was not set', 500)
    if approval is not None:
        return success_response(data=approval_payload(policy, approval),
                                message='Revocation reason submitted for approval')
    try:
        ca = CAService.give_revocation_reason(
            ca.id, reason, username=g.current_user.username if hasattr(g, 'current_user') else 'system')
    except ValueError as e:
        db.session.rollback()
        return error_response(str(e), 409)
    return success_response(data=ca.to_dict(), message=f'Revocation reason of CA "{ca.descr}" set')


def _offline_refusal(ca):
    """The answer refusing to take *ca* offline, or None."""
    if ca.offline:
        return error_response('CA is already offline', 409)
    if ca.is_revoked:
        # Offline would hide the revocation in the tree; a revoked CA has
        # nothing left to protect from use (review of #343)
        return error_response('A revoked CA is not taken offline: it stays visibly revoked', 409)
    if ca.is_pending:
        return error_response(
            'Cannot take a pending CA offline: install its certificate first', 409
        )
    if not ca.prv:
        return error_response(
            'CA has no in-DB private key to take offline (HSM-backed or '
            'externally-stored CAs cannot be taken offline through this flow)',
            400
        )
    return None


@bp.route('/api/v2/cas/<int:ca_id>/offline', methods=['POST'])
@require_auth(['write:cas'])
def take_ca_offline(ca_id):
    """Take a CA offline by encrypting its private key with a user-supplied
    password.

    Two modes:

    - ``password_protected`` (default): the key is re-encrypted with the user
      password (PKCS#8 + ``BestAvailableEncryption``) and stored back in the
      DB under the master-key wrap. Restore needs the same password.
    - ``file_exported``: same key encryption is returned to the caller as a
      ``.key`` file download and **removed** from the DB. Restore needs the
      file uploaded back together with the password.

    Body (JSON): ``{password: str, mode: 'password_protected'|'file_exported'}``
    """
    from security.password_policy import validate_password
    from security.encryption import (
        decrypt_private_key, encrypt_private_key,
    )
    from utils.key_codec import load_pem_bytes, store_pem_bytes
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.backends import default_backend
    from flask import Response

    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)
    refusal = _offline_refusal(ca)
    if refusal:
        return refusal
    decided_prv = ca.prv

    # Accept JSON OR multipart (multipart unused for offline today, kept
    # symmetric with /restore which DOES need multipart for file_exported)
    data = request.get_json(silent=True) or {}
    password = (data.get('password') or '').strip()
    mode = data.get('mode', 'password_protected')

    if mode not in ('password_protected', 'file_exported'):
        return error_response(
            "Invalid mode: must be 'password_protected' or 'file_exported'", 400
        )
    # file_exported hands the key to the caller: same gate as a CA key export
    if mode == 'file_exported' and not has_permission('read:private_keys', g.permissions):
        return error_response(
            'Exporting the CA key to a file requires the read:private_keys permission', 403)
    kept = refuse_kept_key(ca) if mode == 'file_exported' else None
    if kept:
        return kept

    # Password complexity (canonical UCM policy)
    ok, errs = validate_password(password)
    if not ok:
        # errs is now list of dicts with 'key' and 'message' fields
        msgs = [e.get('message', str(e)) if isinstance(e, dict) else str(e) for e in errs]
        return error_response(
            'Password does not meet complexity requirements: ' + '; '.join(msgs),
            400
        )

    # Load + re-encrypt the private key
    try:
        master_decrypted = decrypt_private_key(ca.prv)
        if not master_decrypted:
            raise ValueError('CA private key is empty after master decryption')
        pem_bytes = load_pem_bytes(master_decrypted.encode() if isinstance(master_decrypted, str) else master_decrypted,
                                   context=f"CA {ca_id}")
        priv = serialization.load_pem_private_key(
            pem_bytes, password=None, backend=default_backend()
        )
        encrypted_pem = priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.BestAvailableEncryption(password.encode('utf-8')),
        )
    except Exception as e:
        logger.error(f"take_ca_offline: failed to encrypt key for CA {ca_id}: {e}")
        return error_response('Failed to encrypt CA private key', 500)

    try:
        # Decided again on the row locked until the commit: a concurrent offline, restore or import (#504)
        from services.import_service import lock_ca_row
        if lock_ca_row(ca_id) is None:
            db.session.rollback()
            return error_response('CA not found', 404)
        refusal = _offline_refusal(ca)
        if refusal or ca.prv != decided_prv:
            db.session.rollback()
            return refusal or error_response('The key of this CA changed meanwhile; try again', 409,
                                              {'code': 'ca_key_changed'})
        if mode == 'password_protected':
            # Store user-encrypted PEM under master-key wrap (defense-in-depth)
            ca.prv = encrypt_private_key(store_pem_bytes(encrypted_pem))
        else:  # file_exported
            # Wipe key from DB; caller receives the only copy as a download
            ca.prv = None

        ca.offline = True
        ca.offline_mode = mode
        ca.offline_reason = None  # legacy field, no longer collected
        ok, err = safe_commit(logger, "Failed to take CA offline")
        if not ok:
            return err

        AuditService.log_action(
            action='ca_offline',
            resource_type='ca',
            resource_id=ca_id,
            resource_name=ca.descr,
            details=f"CA taken offline: mode={mode}",
            success=True
        )

        if mode == 'file_exported':
            from utils.sanitize import content_disposition
            disposition = content_disposition(ca.descr or ca.refid or f'ca-{ca_id}', '-offline.key',
                                              fallback=ca.refid or f'ca-{ca_id}')
            return Response(
                encrypted_pem,
                mimetype='application/x-pem-file',
                headers={
                    'Content-Disposition': disposition,
                    'X-UCM-Offline-Mode': 'file_exported',
                }
            )

        return success_response(data=ca.to_dict(), message='CA taken offline')
    except Exception as e:
        db.session.rollback()
        if is_deadlock(e):
            return error_response(DEADLOCK_RETRY, 409)
        logger.error(f"take_ca_offline: DB write failed for CA {ca_id}: {e}")
        return error_response('Failed to take CA offline', 500)


@bp.route('/api/v2/cas/<int:ca_id>/restore', methods=['POST'])
@require_auth(['write:cas'])
def restore_ca(ca_id):
    """Restore an offline CA back to online state.

    - ``password_protected``: JSON ``{password}``. The DB-stored key is
      decrypted with the password; on success it is re-stored unencrypted
      (under the master-key wrap) and the CA is marked online.
    - ``file_exported``: multipart ``password`` field + ``key_file`` upload
      of the previously downloaded encrypted PEM. Same verification, same
      re-storage path.
    """
    from security.encryption import decrypt_private_key, encrypt_private_key
    from utils.key_codec import load_pem_bytes, store_pem_bytes
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.backends import default_backend

    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)

    if not ca.offline:
        return error_response('CA is not offline', 409)

    mode = ca.offline_mode or 'password_protected'
    decided_on = (ca.prv, ca.offline_mode, ca.crt)

    # Detect transport: multipart for file upload, JSON otherwise.
    if request.content_type and request.content_type.startswith('multipart/'):
        password = (request.form.get('password') or '').strip()
        upload = request.files.get('key_file')
    else:
        body = request.get_json(silent=True) or {}
        password = (body.get('password') or '').strip()
        upload = None

    if not password:
        return error_response('Password is required', 400)

    # Obtain the encrypted PEM bytes
    try:
        if mode == 'password_protected':
            if not ca.prv:
                return error_response(
                    'CA has no in-DB encrypted key. Was it taken offline as '
                    'file_exported? Use the file upload flow.',
                    409
                )
            wrapped = decrypt_private_key(ca.prv)
            encrypted_pem = load_pem_bytes(
                wrapped.encode() if isinstance(wrapped, str) else wrapped,
                context=f"CA {ca_id}"
            )
        else:  # file_exported
            if upload is None:
                return error_response(
                    'Encrypted key file is required (field name: key_file)', 400
                )
            encrypted_pem = upload.read()
            if not encrypted_pem or len(encrypted_pem) > 256 * 1024:
                return error_response('Uploaded key file is empty or too large', 400)
    except Exception as e:
        logger.error(f"restore_ca: failed to load encrypted PEM for CA {ca_id}: {e}")
        return error_response('Failed to read encrypted CA key', 500)

    # Verify password by attempting decryption, of the DER whose key derivation was costed
    try:
        key_data, key_password = inspected_key(encrypted_pem, password.encode('utf-8'))
    except PasswordNotTried as e:
        return error_response(str(e), 400)
    try:
        priv = load_private_key_any(key_data, key_password, KeyBudget(READ))
    except (MalformedKey, RequestTooCostly) as e:
        return error_response(str(e), 400)
    except (ValueError, TypeError) as e:
        # cryptography raises ValueError on bad password / malformed PEM
        logger.warning(f"restore_ca: password rejected for CA {ca_id}: {e}")
        return error_response('Invalid password or corrupted key file', 401)
    except Exception as e:
        logger.error(f"restore_ca: unexpected error decrypting key for CA {ca_id}: {e}")
        return error_response('Failed to decrypt CA key', 500)

    # The uploaded key must be the CA certificate's own, as the import
    # route already requires: a foreign key would put the CA back online
    # signing certificates nothing can verify
    if ca.crt:
        from utils.cert_issuer import private_key_matches
        try:
            ca_cert_obj = x509.load_pem_x509_certificate(
                base64.b64decode(ca.crt), default_backend())
        except Exception:
            ca_cert_obj = None
        if ca_cert_obj is not None and not private_key_matches(priv, ca_cert_obj):
            return error_response('The key file is not the private key of this CA certificate', 400)

    # Re-serialize unencrypted, re-wrap with master key, store
    try:
        plain_pem = priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        # The key was decrypted and matched off the lock: written only on the state it was decided on (#504)
        from services.import_service import lock_ca_row
        if lock_ca_row(ca_id) is None:
            db.session.rollback()
            return error_response('CA not found', 404)
        if not ca.offline:
            db.session.rollback()
            return error_response('CA is not offline', 409)
        if (ca.prv, ca.offline_mode, ca.crt) != decided_on:
            db.session.rollback()
            return error_response('This CA changed meanwhile; try again', 409, {'code': 'ca_changed'})
        ca.prv = encrypt_private_key(store_pem_bytes(plain_pem))
        ca.offline = False
        ca.offline_mode = None
        ca.offline_reason = None
        db.session.commit()

        AuditService.log_action(
            action='ca_restored',
            resource_type='ca',
            resource_id=ca_id,
            resource_name=ca.descr,
            details=f"CA restored from offline (mode={mode})",
            success=True
        )
        # What was revoked while it was offline goes out with its return, not at the next pass
        from services.revocation_publication import publish_what_waited
        waiting, done = publish_what_waited(
            ca, getattr(getattr(g, 'current_user', None), 'username', 'system'))
        message = 'CA restored to online state'
        if waiting:
            message += (f'. {waiting} revocation(s) recorded meanwhile are now on its CRL' if done else
                        f'. {waiting} revocation(s) recorded meanwhile are not published: its CRL could not be signed')
        return success_response(data={**ca.to_dict(), 'revocations_published': waiting if done else 0},
                                message=message)
    except Exception as e:
        db.session.rollback()
        if is_deadlock(e):
            return error_response(DEADLOCK_RETRY, 409)
        logger.error(f"restore_ca: DB write failed for CA {ca_id}: {e}")
        return error_response('Failed to restore CA', 500)
