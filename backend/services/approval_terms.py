"""What the certificate of an approval request will be, read from its own issuance.

The issuance is run up to its signature (``utils.signature_watch``) and the certificate it was about to
sign is described, every extension included: nothing here lists what an issuance may add. The certificate
an approval then signs is compared with the one described, and refused when it differs.
"""
import base64
import contextlib
import datetime
import hashlib
import json
import logging
import math
from typing import NamedTuple, Optional

from asn1crypto import x509 as asn1_x509
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from cryptography.x509.oid import ExtensionOID

from models import db
from utils import signature_watch
from utils.cert_extensions import EKU_NAMES, parse_certificate_extensions, san_texts
from utils.custom_extensions import extension_name
from utils.datetime_utils import CERT_NOT_BEFORE_SKEW, utc_isoformat
from utils.pending_decision import is_locked
from utils.validity import DEFAULT_CERTIFICATE_VALIDITY_DAYS, MAX_VALIDITY_DAYS

logger = logging.getLogger(__name__)

# Where a stored request keeps the terms read when it was made, then those of its decision
STORED = 'issued_terms'
CHANGED_PROBLEM = 'urn:ucm:problem:approval-terms-changed'

_ANY_EKU, _SMARTCARD_LOGON, _REQUEST_AGENT = '2.5.29.37.0', '1.3.6.1.4.1.311.20.2.2', '1.3.6.1.4.1.311.20.2.1'
_USAGE_NAMES = {**EKU_NAMES, _ANY_EKU: 'anyExtendedKeyUsage', _REQUEST_AGENT: 'msCertificateRequestAgent'}
SENSITIVE_EKUS = frozenset({
    x509.ExtendedKeyUsageOID.OCSP_SIGNING.dotted_string, x509.ExtendedKeyUsageOID.TIME_STAMPING.dotted_string,
    x509.ExtendedKeyUsageOID.CODE_SIGNING.dotted_string, _ANY_EKU, _SMARTCARD_LOGON,
    _REQUEST_AGENT})
_CA_USAGES = ({'keyCertSign', 'cRLSign'}, {'keyCertSign', 'cRLSign', 'digitalSignature'})
_SCT_OIDS = frozenset({'1.3.6.1.4.1.11129.2.4.2', '1.3.6.1.4.1.11129.2.4.3'})  # the CT logs' answer, and the poison
# Set by UCM on every certificate, from its key and its issuer; the CT logs answer for a leaf only
_OWN_OIDS = frozenset({ExtensionOID.SUBJECT_KEY_IDENTIFIER.dotted_string,
                       ExtensionOID.AUTHORITY_KEY_IDENTIFIER.dotted_string})
_LONGEST_VALUE = 1024  # hexadecimal digits of an extension shown; the digest covers it whole


class Issuer(NamedTuple):
    """What a CA puts itself on the certificates it signs, and when it ends."""
    crl: frozenset
    aia: frozenset
    policies: frozenset
    ends: Optional[datetime.datetime]


def issuer_of(ca) -> Issuer:
    if ca is None:
        return Issuer(frozenset(), frozenset(), frozenset(), None)
    from utils.ca_pointer_extensions import add_ca_pointer_extensions
    own = {e.oid: frozenset(e.value)
           for e in add_ca_pointer_extensions(x509.CertificateBuilder(), ca)._extensions}
    return Issuer(own.get(ExtensionOID.CRL_DISTRIBUTION_POINTS, frozenset()),
                  own.get(ExtensionOID.AUTHORITY_INFORMATION_ACCESS, frozenset()),
                  own.get(ExtensionOID.CERTIFICATE_POLICIES, frozenset()),
                  x509.load_pem_x509_certificate(base64.b64decode(ca.crt)).not_valid_after_utc if ca.crt else None)


def _set_by_issuer(ext, issuer, is_ca) -> bool:
    """Whether *ext* holds nothing but what UCM or the CA puts on every certificate."""
    if ext.oid.dotted_string in _OWN_OIDS or (not is_ca and ext.oid.dotted_string in _SCT_OIDS):
        return True
    own = {ExtensionOID.CRL_DISTRIBUTION_POINTS: issuer.crl, ExtensionOID.AUTHORITY_INFORMATION_ACCESS: issuer.aia,
           ExtensionOID.CERTIFICATE_POLICIES: issuer.policies}.get(ext.oid)
    return own is not None and not ext.critical and set(ext.value) <= own


def _der(ext, paired=False) -> bytes:
    """*paired*: a leaf renewed with the certificate it names, whose hash is not known yet."""
    from utils.related_cert import RELATED_CERT_EXTENSION_OID
    if paired and ext.oid == RELATED_CERT_EXTENSION_OID:
        return b'related'
    return ext.value.value if isinstance(ext.value, x509.UnrecognizedExtension) else ext.value.public_bytes()


def _san_key(ext) -> list:
    """The names of *ext*, a host written with other capitals or the root dot being the same (RFC 4343)."""
    return sorted(f'DNS:{name.value.lower().rstrip(".")}' if isinstance(name, x509.DNSName) else repr(name)
                  for name in ext.value)


def _name_key(name) -> list:
    """The attributes of a DN, compared without case (RFC 5280 7.1), a CN as the host it may be."""
    return [[a.oid.dotted_string, a.value.lower().rstrip('.' if a.oid == x509.NameOID.COMMON_NAME else '')
             if isinstance(a.value, str) else a.value.hex()] for a in name]


# --- how each extension is written; one that is not here, or not written whole, is shown by its value

def _key_usage(ext, shown):
    return {'key_usage': shown['key_usage']['usages']}, True


def _ekus(ext, shown):
    return {'extended_key_usage': [
        {'oid': o.dotted_string, 'name': _USAGE_NAMES.get(o.dotted_string) or extension_name(o) or o.dotted_string,
         'sensitive': o.dotted_string in SENSITIVE_EKUS} for o in ext.value]}, True


def _basic_constraints(ext, shown):
    return ({'path_length': ext.value.path_length} if ext.value.ca else {}), ext.critical


def _name_constraints(ext, shown):
    return {'name_constraints': {
        'permitted': san_texts(ext.value.permitted_subtrees or ()),
        'excluded': san_texts(ext.value.excluded_subtrees or ())}}, True


def _crl(ext, shown):
    urls = shown['crl_distribution_points']['urls']
    whole = all(p.full_name and not (p.relative_name or p.reasons or p.crl_issuer) for p in ext.value)
    return {'crl_distribution_points': urls}, whole


def _aia(ext, shown):
    aia = shown['authority_info_access']
    return {'authority_info_access': [f'OCSP:{u}' for u in aia['ocsp']] + [f'CA:{u}' for u in aia['ca_issuers']]}, \
        len(aia['ocsp']) + len(aia['ca_issuers']) == len(ext.value)


def _policies(ext, shown):
    written = [{'oid': p['oid'], 'name': p.get('name'), 'cps': [q['value'] for q in p.get('qualifiers') or ()
                                                               if q['type'] == 'CPS']}
               for p in shown['certificate_policies']['policies']]
    return {'policies': written}, all(isinstance(q, str) for p in ext.value for q in p.policy_qualifiers or ())


def _tls_feature(ext, shown):
    return {'tls_features': [f.name for f in ext.value]}, True


def _ocsp_nocheck(ext, shown):
    return {'ocsp_nocheck': True}, True


def _names(ext, shown):
    return {}, True  # written with those of the subject


_WRITTEN = {
    ExtensionOID.KEY_USAGE: _key_usage, ExtensionOID.EXTENDED_KEY_USAGE: _ekus,
    ExtensionOID.BASIC_CONSTRAINTS: _basic_constraints, ExtensionOID.NAME_CONSTRAINTS: _name_constraints,
    ExtensionOID.CRL_DISTRIBUTION_POINTS: _crl, ExtensionOID.AUTHORITY_INFORMATION_ACCESS: _aia,
    ExtensionOID.CERTIFICATE_POLICIES: _policies, ExtensionOID.TLS_FEATURE: _tls_feature,
    ExtensionOID.OCSP_NO_CHECK: _ocsp_nocheck, ExtensionOID.SUBJECT_ALTERNATIVE_NAME: _names}
# Critical on every certificate, or by the emptiness of the subject alone
_CRITICAL_AS_USUAL = frozenset({ExtensionOID.BASIC_CONSTRAINTS, ExtensionOID.KEY_USAGE,
                                ExtensionOID.NAME_CONSTRAINTS, ExtensionOID.SUBJECT_ALTERNATIVE_NAME})


def _raw(ext, certificate, paired) -> dict:
    from services.trust_store.csr_operations_mixin import _SID_SECURITY_EXT_OID, ad_security_extension_sid
    from utils.related_cert import RELATED_CERT_EXTENSION_OID
    value = _der(ext).hex()
    text = ad_security_extension_sid(certificate) if ext.oid == _SID_SECURITY_EXT_OID else None
    return {'oid': ext.oid.dotted_string, 'name': extension_name(ext.oid), 'critical': ext.critical,
            'value': None if paired and ext.oid == RELATED_CERT_EXTENSION_OID else text or (
                value if len(value) <= _LONGEST_VALUE else  # cut, a change beyond the cut still shows
                f'{value[:_LONGEST_VALUE]}… sha256:{hashlib.sha256(bytes.fromhex(value)).hexdigest()}')}


def terms_of(certificate, issuer: Issuer, given_key=False, paired=False) -> dict:
    """*certificate*, signed or about to be, as an approver reads it. *given_key*: its key is not made for it,
    so another one is another certificate. *paired*: renewed with the certificate it names."""
    from services.approval_names import names_of, sans_of, written
    from services.policy_service import key_label_for_public_key
    shown = parse_certificate_extensions(certificate.public_bytes(Encoding.PEM))
    is_ca = bool((shown.get('basic_constraints') or {}).get('ca'))
    terms = {'kind': 'ca' if is_ca else 'leaf', 'names': names_of(certificate.subject, sans_of(certificate)),
             'subject': certificate.subject.rfc4514_string(),
             'issuer': certificate.issuer.rfc4514_string(),
             'subject_fields': [[a.oid.dotted_string, _attribute_name(a.oid), str(a.value)] for a in certificate.subject],
             'key_usage': [], 'extended_key_usage': [],
             'ocsp_nocheck': False, 'tls_features': [], 'path_length': None, 'name_constraints': None, 'policies': [],
             'crl_distribution_points': [], 'authority_info_access': [], 'extensions': [], 'critical': []}
    covered = []
    for ext in certificate.extensions:
        if _set_by_issuer(ext, issuer, is_ca):
            continue
        covered.append([ext.oid.dotted_string, ext.critical, _san_key(ext) if isinstance(
            ext.value, x509.SubjectAlternativeName) else _der(ext, paired).hex()])
        writer = _WRITTEN.get(ext.oid)
        fields, whole = writer(ext, shown) if writer is not None else ({}, False)
        terms.update(fields)
        if not whole:
            terms['extensions'].append(_raw(ext, certificate, paired))
        elif ext.critical and ext.oid not in _CRITICAL_AS_USUAL:
            terms['critical'].append(extension_name(ext.oid) or ext.oid.dotted_string)
    ekus = [e['oid'] for e in terms['extended_key_usage']]
    terms['cert_type'] = 'intermediate_ca' if is_ca else _leaf_type(ekus)
    terms['key_type'] = key_label_for_public_key(certificate.public_key())
    terms['public_key'] = hashlib.sha256(certificate.public_key().public_bytes(
        Encoding.DER, PublicFormat.SubjectPublicKeyInfo)).hexdigest() if given_key else None
    algorithm = _signature_algorithm(certificate)
    terms['signature_algorithm'] = _signature_name(algorithm)
    terms['key_usage_as_usual'] = _usual(certificate, set(terms['key_usage']), ekus, is_ca)
    terms.update(_validity(certificate, issuer))
    terms = _made_visible(terms, written)
    terms['digest'] = hashlib.sha256(json.dumps(
        [_name_key(certificate.subject), certificate.issuer.public_bytes().hex(), terms['key_type'],
         terms['public_key'], algorithm.dump().hex(), _lasts(terms), sorted(covered)]).encode()).hexdigest()
    return terms


def _signature_algorithm(certificate):
    return asn1_x509.TbsCertificate.load(certificate.tbs_certificate_bytes)['signature']


def _signature_name(algorithm) -> str:
    """``sha256_rsa``, ``sha384_rsassa_pss``, ``sha256_ecdsa``: the name of the algorithm, its hash when apart."""
    name = algorithm['algorithm'].native
    if name == 'rsassa_pss':
        return f"{algorithm['parameters']['hash_algorithm']['algorithm'].native}_{name}"
    named = getattr(x509.ObjectIdentifier(algorithm['algorithm'].dotted), '_name', None)
    return named if name == algorithm['algorithm'].dotted and named and named != 'Unknown OID' else name


def _leaf_type(ekus):
    """The type the usages make of a leaf; None when they make no usual one (none at all, OCSP signing alone)."""
    from utils.request_names import cert_type_for_ekus
    server, client = (o.dotted_string in ekus for o in (
        x509.ExtendedKeyUsageOID.SERVER_AUTH, x509.ExtendedKeyUsageOID.CLIENT_AUTH))
    found = cert_type_for_ekus(ekus)
    return 'combined_cert' if server and client else found if server or found != 'server_cert' else None


def _made_visible(value, written):
    if isinstance(value, str):
        return written(value)
    if isinstance(value, list):
        return [_made_visible(v, written) for v in value]
    if isinstance(value, dict):
        return {k: _made_visible(v, written) for k, v in value.items()}
    return value


def _usual(certificate, usages, ekus, is_ca) -> bool:
    """Whether the key usage is the one of a CA, or of the profile the usages of a leaf belong to."""
    if is_ca:
        return usages in _CA_USAGES
    from utils.cert_profiles import CERT_PROFILES
    from utils.leaf_key_usage import key_usage_for_key
    dotted = set(ekus)
    profiles = [p for name, p in CERT_PROFILES.items() if name != 'custom'
                and {o.dotted_string for o in p['eku']} <= dotted] or [CERT_PROFILES['custom']]

    def names(profile):
        usage = key_usage_for_key(certificate.public_key(), x509.KeyUsage(**profile['ku']),
                                  [x509.ObjectIdentifier(o) for o in ekus])
        return {name for name, on in (
            ('digitalSignature', usage.digital_signature), ('nonRepudiation', usage.content_commitment),
            ('keyEncipherment', usage.key_encipherment), ('dataEncipherment', usage.data_encipherment),
            ('keyAgreement', usage.key_agreement)) if on}
    return any(usages == names(p) for p in profiles)


def _validity(certificate, issuer) -> dict:
    end = certificate.not_valid_after_utc
    span = end - certificate.not_valid_before_utc
    # Whole days, and before them the skew of the paths that set one
    lasting = span - CERT_NOT_BEFORE_SKEW if span % datetime.timedelta(days=1) == CERT_NOT_BEFORE_SKEW else span
    return {'not_after': utc_isoformat(end), 'validity_seconds': int(lasting.total_seconds()),
            # As long as its CA lasts: the duration left shrinks every second, the end does not
            'ends_with_ca': issuer.ends is not None and end >= issuer.ends - datetime.timedelta(minutes=2)}


def _lasts(terms):
    return 'as long as its CA' if terms['ends_with_ca'] else terms['validity_seconds']


_COMPARED = ('kind', 'names', 'subject', 'issuer', 'key_type', 'public_key', 'signature_algorithm',
             'extended_key_usage', 'key_usage', 'ocsp_nocheck', 'tls_features',
             'path_length', 'name_constraints', 'policies', 'crl_distribution_points', 'authority_info_access',
             'extensions', 'critical')


def changes(before, after, slack=0) -> list:
    """The fields two terms differ by, the duration as ``validity`` beyond *slack* seconds."""
    if not before or not after or before.get('digest') == after.get('digest'):
        return []
    found = [f for f in _COMPARED if before.get(f) != after.get(f)]
    if before['ends_with_ca'] != after['ends_with_ca'] or (
            not after['ends_with_ca'] and abs(before['validity_seconds'] - after['validity_seconds']) > slack):
        found.append('validity')
    if before.get('related') or after.get('related'):
        found += ['related_certificate'] if changes(before.get('related'), after.get('related')) else []
    return found or ([] if slack else ['extensions'])


# --- the issuance of a request, rehearsed

class _Read(NamedTuple):
    issuer: Issuer
    how: dict
    terms: dict

    def of(self, certificate) -> dict:
        return terms_of(certificate, self.issuer, **self.how)


class Outcome(NamedTuple):
    """``terms`` of what approving would issue, or the ``error`` it would meet; both None when it issues nothing."""
    terms: Optional[dict] = None
    error: Optional[str] = None
    read: tuple = ()

    @property
    def digest(self):
        return self.terms['digest'] if self.terms else None


def _issues(approval) -> bool:
    return bool(approval.request_data) and approval.request_type in ('certificate', 'csr', 'renewal')


def _until_signed(issue) -> Optional[x509.Certificate]:
    try:
        with signature_watch.rehearsal():
            issue()
    except signature_watch.Rehearsed as reached:
        return reached.certificate
    except signature_watch.RehearsalWrote as e:  # issued meanwhile: approving only links its certificate
        logger.info('%s', e)
    finally:
        db.session.rollback()
    return None


def rehearse(approval) -> Outcome:
    """What approving *approval* now would issue. The session is rolled back: call it with nothing pending."""
    if not _issues(approval):
        return Outcome()
    from api.v2.policies import _ca_for_request, _issue_approved_certificate
    data = request_data(approval)
    if approval.request_type == 'renewal':
        return _told(f'Approval #{approval.id}', lambda: _renewal(data, approval))
    # The key of the issue form is made for each issuance; the one of a CSR is its requester's
    return rehearse_issuance(f'Approval #{approval.id}', lambda: _ca_for_request(data),
                             lambda: _issue_approved_certificate(approval), given_key=approval.request_type == 'csr')


def rehearse_issuance(label, ca_of, issue, given_key) -> Outcome:
    """What *issue* would sign under the CA *ca_of* gives; *given_key*: the certified key is the requester's."""
    def told():
        issuer = issuer_of(ca_of())
        certificate = _until_signed(issue)
        if certificate is None:
            return Outcome()
        read = _Read(issuer, {'given_key': given_key}, {})
        terms = read.of(certificate)
        return Outcome(terms, None, (read._replace(terms=terms),))
    return _told(label, told)


def _told(label, read) -> Outcome:
    try:
        return read()
    except Exception as e:  # noqa: BLE001 - told to the approver, whose approval would meet it too
        db.session.rollback()
        if is_locked(e):
            raise  # SQLite held by another writer: to be tried again, not a reason to tell
        logger.info('%s: what it would issue cannot be told: %s', label, e)
        return Outcome(error=_reading_error(e))


def _reading_error(e) -> str:
    """Why a reading failed, nothing having been attempted: never what a library said of a key."""
    from api.v2.policies import ISSUE_FAILED, issue_error_text
    text = issue_error_text(e)
    if isinstance(e, signature_watch.SigningKeyUnavailable) or 'signing key' in str(e):
        return 'The signing key of the CA cannot be loaded. Check the server logs.'
    if 'is offline' in text:
        return 'The CA is offline: bring it back online first'
    return 'Unexpected error. Check the server logs.' if text == ISSUE_FAILED else text


def _renewal(data, approval) -> Outcome:
    """The renewed certificate against the one it replaces, and so for the other member of a related pair."""
    from api.v2.policies import approved_renewal
    from services.cert.renewal import rehearsed_members
    cert, options = approved_renewal(approval, data)
    if cert is None:
        return Outcome()
    told, reads = [], []
    members = rehearsed_members(cert, **options)
    for original, ca, stage in members:
        read = _Read(issuer_of(ca), {'given_key': not options['rekey'], 'paired': len(members) > 1}, {})
        certificate = _until_signed(stage)
        if certificate is None:
            return Outcome()
        terms = read.of(certificate)
        reads.append(read._replace(terms=terms))
        # A certificate issued before the two ends shared a clock lasts seconds more or less
        told.append({**terms, 'renewal_changes': changes(read.of(original), terms, slack=60)})
    terms = told[0]
    if len(told) > 1:
        terms['related'] = told[1]
        terms['digest'] = hashlib.sha256(''.join(t['digest'] for t in told).encode()).hexdigest()
    return Outcome(terms, None, tuple(reads))


@contextlib.contextmanager
def signing_only(outcome: Outcome):
    """Inside the block a CA signs no certificate but those of *outcome*, whatever changed since."""
    with signature_watch.expecting(lambda certificate: any(
            r.of(certificate)['digest'] == r.terms['digest'] for r in outcome.read)):
        yield


def differing(outcome: Outcome, certificate) -> list:
    """The fields of *certificate*, refused by ``signing_only``, that were not read; [] when nothing was."""
    return min((changes(r.terms, r.of(certificate)) for r in outcome.read),
               key=len, default=[])


def request_data(approval) -> dict:
    """The stored request, {} when it is not a JSON object."""
    try:
        data = json.loads(approval.request_data or '{}')
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


# --- what a request keeps of it

def stored(approval) -> Optional[dict]:
    terms = request_data(approval).get(STORED)
    return terms if isinstance(terms, dict) and terms.get('digest') else None


def template_name(template_id) -> Optional[str]:
    from models.certificate_template import CertificateTemplate
    from utils.row_id import row_of
    template = row_of(CertificateTemplate, template_id)
    return template.name if template is not None else None


def keep(approval, terms) -> None:
    """Record *terms* on *approval*, in the caller's transaction."""
    if not terms:
        return
    data = request_data(approval)
    data[STORED] = {**terms, 'template_name': template_name(data.get('template_id'))}
    approval.request_data = json.dumps(data)


def of_issued(approval) -> Optional[dict]:
    """The terms of the certificate a decided request is linked to, while it is still the one it produced."""
    from models import CA, Certificate
    row = db.session.get(Certificate, approval.certificate_id) if approval.certificate_id else None
    if (not _issues(approval) or row is None or not row.crt or approval.status != 'approved'
            or (row.renewed_at and (approval.resolved_at is None or row.renewed_at > approval.resolved_at))):
        return None
    ca = CA.query.filter_by(refid=row.caref).first() if row.caref else None
    try:
        return terms_of(x509.load_pem_x509_certificate(base64.b64decode(row.crt)), issuer_of(ca),
                        given_key=approval.request_type == 'csr')
    except Exception as e:  # noqa: BLE001 - a row that does not read leaves the lists readable
        logger.warning('Certificate of approval request #%s not read: %s', approval.id, e)
        return None


def sensitive_usages(terms) -> list:
    return [e['name'] for e in (terms or {}).get('extended_key_usage') or () if e.get('sensitive')]


def warnings_of(terms) -> list:
    """What a notification says of *terms*: a CA, the usages that act for others."""
    if not terms:
        return []
    usages = sensitive_usages(terms)
    return ((['Issues an intermediate CA certificate'] if terms['kind'] == 'ca' else [])
            + ([f"Sensitive usages: {', '.join(usages)}"] if usages else []))


# --- the rules of the issue form, for its issuance

def form_key(data, template) -> str:
    """The key generated for a request of the issue form (a KEY_TYPES id). Raises ValueError for one UCM has not."""
    from utils.key_type import fill_key_params_from_template, issue_key_size, parse_issue_key_type
    kind, size = data.get('key_type') or data.get('keyType'), data.get('key_size') or data.get('keySize')
    if template is not None:
        kind, size = fill_key_params_from_template(kind, size, template.key_type)
    kind = kind or 'RSA'
    return parse_issue_key_type(kind, issue_key_size(kind, size, '2048'), curve=data.get('curve'))


def days_of(value) -> int:
    """The days *value* writes; a ValueError the approver understands when an old request stored no number."""
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError('The duration stored with this request is not a number of days: have it made again') from None


def form_validity(data, template, policy) -> tuple:
    """``(days asked, days kept)`` of a request of the issue form: the template's without one, the default for
    one that is no duration, bounded by *policy*, the one that holds the request."""
    asked = days_of(data.get('validity_days') or (template.validity_days if template is not None else None)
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


# --- the fields of ``request_summary`` that the terms give, as an integration reads them

_SHOWN_APART = (x509.NameOID.COMMON_NAME, x509.NameOID.ORGANIZATION_NAME, x509.NameOID.ORGANIZATIONAL_UNIT_NAME)


def fields_of(terms) -> dict:
    if not terms:
        return {}
    apart = [oid.dotted_string for oid in _SHOWN_APART]

    def values(oid):
        return [v for o, _name, v in terms['subject_fields'] if o == oid]
    return {'validity_days': math.ceil(terms['validity_seconds'] / 86400), 'key_type': terms['key_type'],
            'organization': values(apart[1]), 'organizational_unit': values(apart[2]),
            'subject_attributes': [f'{name}={v}' for oid, name, v in terms['subject_fields'] if oid not in apart],
            'custom_extensions': [{k: e[k] for k in ('oid', 'critical', 'value')} for e in terms['extensions']],
            'ocsp_must_staple': 'status_request' in terms['tls_features']}


def _attribute_name(oid) -> str:
    if oid == x509.NameOID.EMAIL_ADDRESS:
        return 'emailAddress'
    return x509.NameAttribute(oid, 'XX').rfc4514_attribute_name if oid._name != 'Unknown OID' else oid.dotted_string
