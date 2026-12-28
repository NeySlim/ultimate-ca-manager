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
from utils.sqlite_wait import is_locked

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
    cabf: bool


def issuer_of(ca) -> Issuer:
    if ca is None:
        return Issuer(frozenset(), frozenset(), frozenset(), None, False)
    from services.cabf.profile import subscriber_policy_oids
    from utils.ca_pointer_extensions import add_ca_pointer_extensions
    cabf = getattr(ca, 'cabf_mode', False) is True
    reserved = subscriber_policy_oids(ca.cabf_validation_type, ()) if cabf else ()
    own = {e.oid: frozenset(e.value)
           for e in add_ca_pointer_extensions(x509.CertificateBuilder(), ca, reserved)._extensions}
    return Issuer(own.get(ExtensionOID.CRL_DISTRIBUTION_POINTS, frozenset()),
                  own.get(ExtensionOID.AUTHORITY_INFORMATION_ACCESS, frozenset()),
                  own.get(ExtensionOID.CERTIFICATE_POLICIES, frozenset()),
                  x509.load_pem_x509_certificate(base64.b64decode(ca.crt)).not_valid_after_utc if ca.crt else None, cabf)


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
    from utils.related_cert import RELATED_CERT_EXTENSION_OID
    from services.trust_store.csr_operations_mixin import _SID_SECURITY_EXT_OID, ad_security_extension_sid
    value = _der(ext).hex()
    text = ad_security_extension_sid(certificate) if ext.oid == _SID_SECURITY_EXT_OID else None
    return {'oid': ext.oid.dotted_string, 'name': extension_name(ext.oid), 'critical': ext.critical,
            'value': None if paired and ext.oid == RELATED_CERT_EXTENSION_OID else text or (
                value if len(value) <= _LONGEST_VALUE else  # cut, a change beyond the cut still shows
                f'{value[:_LONGEST_VALUE]}… sha256:{hashlib.sha256(bytes.fromhex(value)).hexdigest()}')}


def terms_of(certificate, issuer: Issuer, given_key=False, paired=False, fixed_start=False, fixed_end=False) -> dict:
    """*certificate*, signed or about to be, as an approver reads it. *given_key*: its key is not made for it,
    so another one is another certificate. *paired*: renewed with the certificate it names. *fixed_start*,
    *fixed_end*: this end is a date asked for, not counted from the signature."""
    from services.approval_names import names_of, sans_of, written
    from services.policy_service import key_label_for_public_key
    shown = parse_certificate_extensions(certificate)
    is_ca = bool((shown.get('basic_constraints') or {}).get('ca'))
    terms = {'kind': 'ca' if is_ca else 'leaf', 'names': names_of(certificate.subject, sans_of(certificate)),
             'subject': certificate.subject.rfc4514_string(), 'issuer': certificate.issuer.rfc4514_string(), 'key_usage': [], 'extended_key_usage': [],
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
    terms['key_usage_as_usual'] = _usual(certificate, set(terms['key_usage']), ekus, is_ca, issuer)
    terms.update(_validity(certificate, issuer, fixed_start, fixed_end))
    terms = _made_visible(terms, written)
    terms['digest'] = hashlib.sha256(json.dumps(
        [_name_key(certificate.subject), certificate.issuer.public_bytes().hex(), terms['key_type'],
         terms['public_key'], algorithm.dump().hex(), _starts(terms), _lasts(terms), sorted(covered)]).encode()).hexdigest()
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


def _usual(certificate, usages, ekus, is_ca, issuer) -> bool:
    """Whether the key usage is the one of a CA, or of the profile the usages of a leaf belong to."""
    if is_ca:
        return usages in _CA_USAGES
    from utils.cert_profiles import CERT_PROFILES
    from utils.leaf_key_usage import key_usage_for_key, requested_key_usage_names
    if issuer.cabf and usages == {'digitalSignature'}:
        return True
    dotted = set(ekus)
    profiles = [p for name, p in CERT_PROFILES.items() if name != 'custom'
                and {o.dotted_string for o in p['eku']} <= dotted] or [CERT_PROFILES['custom']]

    def names(profile):
        usage = key_usage_for_key(certificate.public_key(), x509.KeyUsage(**profile['ku']),
                                  [x509.ObjectIdentifier(o) for o in ekus])
        return set(requested_key_usage_names({
            f: getattr(usage, f) for f in ('digital_signature', 'content_commitment', 'key_encipherment',
                                           'data_encipherment', 'key_agreement')}))
    return any(usages == names(p) for p in profiles)


def _validity(certificate, issuer, fixed_start, fixed_end) -> dict:
    from utils.no_expiry import is_no_expiry
    end = certificate.not_valid_after_utc
    start = certificate.not_valid_before_utc
    span = end - start
    # Backdated but from a start asked for
    lasting = span if fixed_start or span <= CERT_NOT_BEFORE_SKEW else span - CERT_NOT_BEFORE_SKEW
    no_expiry = is_no_expiry(end)
    return {'no_expiry': no_expiry, 'not_after': utc_isoformat(end),
            'validity_seconds': None if no_expiry else int(lasting.total_seconds()), 'fixed_end': bool(fixed_end),
            'fixed_start': bool(fixed_start), 'not_before': utc_isoformat(start) if fixed_start else None,
            # As long as its CA lasts: the duration left shrinks every second, the end does not
            'ends_with_ca': not no_expiry and issuer.ends is not None
            and end >= issuer.ends - datetime.timedelta(minutes=2)}


def _starts(terms):
    return terms.get('not_before') if terms.get('fixed_start') else 'at the signature'


def _lasts(terms):
    if terms.get('no_expiry') or terms['ends_with_ca']:
        return 'no expiry' if terms.get('no_expiry') else 'as long as its CA'
    return terms['not_after'] if terms.get('fixed_end') else terms['validity_seconds']


_COMPARED = ('kind', 'names', 'subject', 'issuer', 'key_type', 'public_key', 'signature_algorithm', 'not_before',
             'extended_key_usage', 'key_usage', 'ocsp_nocheck', 'tls_features',
             'path_length', 'name_constraints', 'policies', 'crl_distribution_points', 'authority_info_access',
             'extensions', 'critical')


# Told beside the terms, on some of them only
_APART = {'template_name', 'renewal_changes', 'related', 'old_certificate', 'ca_refid'}


def changes(before, after, slack=0) -> list:
    """The fields two terms differ by, the duration as ``validity`` beyond *slack* seconds. Terms kept by a
    2.254 have fewer fields: only those both have are compared."""
    if not before or not after or before.get('digest') == after.get('digest'):
        return []
    found = [f for f in _COMPARED if f in before and f in after and before[f] != after[f]]
    was, now = _lasts(before), _lasts(after)
    if was != now and not (isinstance(was, int) and isinstance(now, int) and abs(was - now) <= slack):
        found.append('validity')
    if before.get('related') or after.get('related'):
        found += ['related_certificate'] if changes(before.get('related'), after.get('related')) else []
    return found or ([] if slack or (before.keys() ^ after.keys()) - _APART else ['extensions'])


# --- the issuance of a request, rehearsed

class _Read(NamedTuple):
    issuer: Issuer
    how: dict
    terms: dict

    def of(self, certificate) -> dict:
        return terms_of(certificate, self.issuer, **self.how)


class Outcome(NamedTuple):
    """``terms`` of what approving would issue, or the ``error`` it would meet; both None when it issues nothing.
    *of_related*: the error is the one of the second certificate of a pair."""
    terms: Optional[dict] = None
    error: Optional[str] = None
    read: tuple = ()
    of_related: bool = False

    @property
    def digest(self):
        return self.terms['digest'] if self.terms else None


class _RelatedRefused(Exception):
    """What the second certificate of a pair met, its cause."""


def refuse_unissuable(issue) -> None:
    """Raise what *issue* meets before its signature, nothing being signed nor stored."""
    _until_signed(issue)


def _issues(approval) -> bool:
    from services.ca import ca_approval
    from services.protocol_approval import is_protocol_request
    return bool(approval.request_data) and (
        approval.request_type in ('certificate', 'csr', 'renewal', *ca_approval.REQUEST_TYPES) or is_protocol_request(approval))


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
    from api.v2.policies import _issue_approved_certificate
    from services import protocol_approval
    from services.approval_gate import stored_ca
    from services.ca import ca_approval
    data = protocol_approval.request_data(approval)
    if approval.request_type == 'renewal':
        return _told(f'Approval #{approval.id}', lambda: _renewal(data, approval))
    if protocol_approval.is_protocol_request(approval):
        run, how = protocol_approval.rehearsed_issuance(approval, data), protocol_approval.how_issued(approval, data)
    elif approval.request_type in ca_approval.REQUEST_TYPES:
        run = lambda: _issue_approved_certificate(approval)  # noqa: E731
        how = {'given_key': ca_approval.given_key(approval.request_type, data)}
    else:  # the key of the issue form is made for each issuance; the one of a CSR is its requester's
        run, how = lambda: _issue_approved_certificate(approval), {'given_key': approval.request_type == 'csr'}
    return rehearse_issuance(f'Approval #{approval.id}', lambda: stored_ca(data), run, **how)


def rehearse_issuance(label, ca_of, issue, **how) -> Outcome:
    """What *issue* would sign under the CA *ca_of* gives; *how*: see ``terms_of``."""
    def told():
        issuer = issuer_of(ca_of())
        certificate = _until_signed(issue)
        if certificate is None:
            return Outcome()
        read = _Read(issuer, how, {})
        terms = read.of(certificate)
        return Outcome(terms, None, (read._replace(terms=terms),))
    return _told(label, told)


def _told(label, read) -> Outcome:
    from services.ad_connector.lookup import answers_kept
    try:
        with answers_kept():
            return read()
    except Exception as e:  # noqa: BLE001 - told to the approver, whose approval would meet it too
        db.session.rollback()
        related = isinstance(e, _RelatedRefused)
        cause = e.__cause__ if related else e
        related = related or getattr(e, 'of_related', False)
        if is_locked(cause):
            raise cause  # SQLite held by another writer: to be tried again, not a reason to tell
        logger.info('%s: what it would issue cannot be told: %s', label, cause)
        return Outcome(error=_reading_error(cause), of_related=related)


def _reading_error(e) -> str:
    """Why a reading failed, nothing having been attempted: never what a library said of a key."""
    from api.v2.policies import issue_error_text
    from services.protocol_approval import GENERIC_ISSUE_ERROR
    text = issue_error_text(e)
    if isinstance(e, signature_watch.SigningKeyUnavailable) or 'signing key' in str(e):
        return 'The signing key of the CA cannot be loaded. Check the server logs.'
    if 'is offline' in text:
        return 'The CA is offline: bring it back online first'
    return 'Unexpected error. Check the server logs.' if text == GENERIC_ISSUE_ERROR else text


def _renewal(data, approval) -> Outcome:
    """The renewed certificate against the one it replaces, and so for the other member of a related pair."""
    from api.v2.policies import approved_renewal
    from services.cert.renewal import rehearsed_members
    cert, scope, options = approved_renewal(approval, data)
    if cert is None:
        return Outcome()
    told, reads = [], []
    with scope():
        members = rehearsed_members(cert, **options)
        for index, (original, ca, stage) in enumerate(members):
            read = _Read(issuer_of(ca), {'given_key': not options['rekey'], 'paired': len(members) > 1}, {})
            try:
                certificate = _until_signed(stage)
            except Exception as e:
                if index:
                    raise _RelatedRefused() from e
                raise
            if certificate is None:
                return Outcome()
            terms = read.of(certificate)
            reads.append(read._replace(terms=terms))
            told.append({**terms, 'ca_refid': ca.refid if ca is not None else None, 'renewal_changes': changes(_as_renewed(read, original), terms, slack=60)})
    terms = told[0]
    if len(told) > 1:
        terms['related'] = told[1]
        terms['digest'] = hashlib.sha256(''.join(t['digest'] for t in told).encode()).hexdigest()
    # Kept in the request, or ``keep`` in one older than the choice: it cannot change under the approver
    choice = options['old_certificate']
    terms['old_certificate'] = {'policy': choice.policy, 'days': choice.days}
    return Outcome(terms, None, tuple(reads))


def _as_renewed(read, original) -> dict:
    """The terms of *original*, with the duration its renewal counts it for: backdated or not, to a few
    seconds when it was issued before both ends shared a clock."""
    from services.cert.renewal import _requested_seconds
    terms = read.of(original)
    return terms if terms['no_expiry'] else {**terms, 'validity_seconds': _requested_seconds(original, None)}


@contextlib.contextmanager
def signing_only(outcome: Outcome):
    """Inside the block a CA signs no certificate but those of *outcome*, whatever changed since."""
    with signature_watch.expecting(outcome.read and (lambda certificate: any(
            r.of(certificate)['digest'] == r.terms['digest'] for r in outcome.read))):
        yield


def differing(outcome: Outcome, certificate) -> list:
    """The fields of *certificate*, refused by ``signing_only``, that were not read; [] when nothing was."""
    return min((changes(r.terms, r.of(certificate)) for r in outcome.read),
               key=len, default=[])


@contextlib.contextmanager
def signing_as_approved(approval):
    """``signing_only`` for a certificate issued after its approval (EST server key generation)."""
    from services.approval_gate import stored_ca
    from services.audit.on_behalf import carrying_out
    from services.protocol_approval import request_data
    data = request_data(approval) if approval is not None else {}
    terms = data.get(STORED)
    if not terms:
        with carrying_out(approval):
            yield
        return
    with signing_only(Outcome(terms, None, (_Read(issuer_of(stored_ca(data)), {}, terms),))), carrying_out(approval):
        yield


# --- what a request keeps of it

def stored(approval) -> Optional[dict]:
    from services.protocol_approval import request_data
    terms = request_data(approval).get(STORED)
    return terms if isinstance(terms, dict) and terms.get('digest') else None


def keep(approval, terms) -> None:
    """Record *terms* on *approval*, in the caller's transaction."""
    from models.policy import _template_name
    from services.protocol_approval import request_data
    if not terms:
        return
    data = request_data(approval)
    data[STORED] = {**terms, 'template_name': _template_name(data.get('template_id'))}
    approval.request_data = json.dumps(data)


def of_issued(approval) -> Optional[dict]:
    """The terms of the certificate a decided request is linked to, while it is still the one it produced."""
    from models import CA, Certificate
    row = db.session.get(Certificate, approval.certificate_id) if approval.certificate_id else None
    if (not _issues(approval) or row is None or not row.crt or approval.status != 'approved'
            or (row.renewed_at and (approval.resolved_at is None or row.renewed_at > approval.resolved_at))):
        return None
    ca = CA.query.filter_by(refid=row.caref).first() if row.caref else None
    from services import protocol_approval
    how = (protocol_approval.how_issued(approval, protocol_approval.request_data(approval))
           if protocol_approval.is_protocol_request(approval) else {'given_key': approval.request_type == 'csr'})
    try:
        return terms_of(x509.load_pem_x509_certificate(base64.b64decode(row.crt)), issuer_of(ca), **how)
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
