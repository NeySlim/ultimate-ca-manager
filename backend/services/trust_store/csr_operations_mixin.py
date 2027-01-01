"""
CSR operations mixin for TrustStoreService
"""
import ipaddress
import math
import re
import logging
from datetime import datetime
from typing import List, NamedTuple, Optional, Tuple

from cryptography import x509
from utils.dn_parse import common_names, most_specific_common_name
from utils.csr_extensions import requested_extensions
from utils.request_names import (RequestRejected, cn_implied_names, cn_may_name_host,
                                 cn_without_name_notice, refuse_malformed_request,
                                 subject_email_names)
from utils.eku_validation import add_ocsp_nocheck_if_responder
from cryptography.x509.oid import NameOID, ExtensionOID
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.backends import default_backend

from utils.datetime_utils import CERT_NOT_BEFORE_SKEW, utc_now, cert_not_before
from utils.ca_signing_window import check_issuer_window, clamp_not_after, granted_not_after
from utils.validity import NO_EXPIRY_TEXT, SECONDS_PER_DAY, ValidityOutOfRange, format_duration, is_no_expiry
from utils.x509_aki import authority_key_identifier_from_issuer
from utils.leaf_key_usage import builder_key_usage, constrain_builder_key_usage, key_usage_notice
from .constants import hash_algorithm
from .key_operations_mixin import KeyOperationsMixin
from .constraints_mixin import ConstraintsMixin
from utils.key_codec import private_key_to_pem

logger = logging.getLogger(__name__)

_MS_CERTIFICATE_TEMPLATE_OID = x509.ObjectIdentifier('1.3.6.1.4.1.311.21.7')

# Trunk certificate types whose default Key Usage is the issue form's profile
_PROFILE_FOR_CERT_TYPE = {
    'usr_cert': 'client', 'client_cert': 'client', 'user': 'client',
    'code_signing': 'code_signing', 'email_cert': 'email',
    'combined_cert': 'combined', 'combined_server_client': 'combined',
}


from utils.signing_hash import signing_hash_for, rsa_padding_for
from utils.qc_statements import add_certificate_policies, add_qc_statements, template_policy_oids
from utils.custom_extensions import add_custom_extensions
from utils.signature_check import csr_signature_valid


# Revision of every template, as XCEP announces it (100 is AD CS's first v2 revision)
MS_TEMPLATE_MAJOR_VERSION = 100
MS_TEMPLATE_MINOR_VERSION = 0


def _duration_words(seconds):
    """A policy cap as the refusal says it: "30 days" when whole, else its units."""
    return f'{seconds // SECONDS_PER_DAY} days' if seconds % SECONDS_PER_DAY == 0 else format_duration(seconds)


def _certificate_template_extension(template_oid, major=MS_TEMPLATE_MAJOR_VERSION,
                                    minor=MS_TEMPLATE_MINOR_VERSION):
    """Build the Microsoft CertificateTemplateOID extension (MS-WCCE 2.2.2.7.7.2):
    ``SEQUENCE { templateID OBJECT IDENTIFIER, major INTEGER, minor
    INTEGER }``. ``cryptography`` has no native type for it, so it's
    hand-built with asn1crypto and wrapped as UnrecognizedExtension.
    XCEP announces the same value, which CertEnroll copies into its request."""
    from asn1crypto import core as asn1_core

    class _TemplateVersion(asn1_core.Integer):
        pass

    class _CertificateTemplateOID(asn1_core.Sequence):
        _fields = [
            ('template_id', asn1_core.ObjectIdentifier),
            ('template_major_version', _TemplateVersion),
            ('template_minor_version', _TemplateVersion, {'optional': True}),
        ]

    der = _CertificateTemplateOID({
        'template_id': template_oid,
        'template_major_version': major,
        'template_minor_version': minor,
    }).dump()
    return x509.UnrecognizedExtension(_MS_CERTIFICATE_TEMPLATE_OID, der)


_SID_SECURITY_EXT_OID = x509.ObjectIdentifier('1.3.6.1.4.1.311.25.2')
_NTDS_OBJECT_SID_OID = '1.3.6.1.4.1.311.25.2.1'


def _ad_security_extension(sid_string):
    """Build the Microsoft SID security extension
    (``szOID_NTDS_CA_SECURITY_EXT``, 1.3.6.1.4.1.311.25.2) real ADCS embeds
    on AD-authenticated issuances for KB5014754 strong certificate mapping:
    ``SEQUENCE OF [0] { type OBJECT IDENTIFIER, value [0] EXPLICIT OCTET
    STRING }``, one entry, the OCTET STRING holding the requester's SID in
    its ``"S-1-5-21-..."`` string form (not raw binary -- confirmed by
    capturing a real cert's extension in the lab). ``cryptography`` has no
    native type for this either, so hand-built with asn1crypto and wrapped
    as UnrecognizedExtension -- same approach as
    ``_certificate_template_extension`` above. Byte-for-byte verified
    against a real ADCS-issued certificate's own extension for the same
    SID (see test_ad_security_extension.py)."""
    spec = _security_ext_spec()
    entry = spec._child_spec({
        'type': _NTDS_OBJECT_SID_OID,
        'value': sid_string.encode('ascii'),
    })
    der = spec([entry]).dump()
    return x509.UnrecognizedExtension(_SID_SECURITY_EXT_OID, der)


def _security_ext_spec():
    """asn1crypto spec of the SID security extension: SEQUENCE OF [0] {OID, [0] EXPLICIT OCTET STRING}."""
    from asn1crypto import core as asn1_core

    class _SidValue(asn1_core.OctetString):
        pass

    class _SecurityExtEntry(asn1_core.Sequence):
        class_ = 2  # context
        tag = 0
        _fields = [
            ('type', asn1_core.ObjectIdentifier),
            ('value', _SidValue, {'explicit': 0}),
        ]

    class _SecurityExt(asn1_core.SequenceOf):
        _child_spec = _SecurityExtEntry

    return _SecurityExt


_SID_STRING = re.compile(r'S-1-[0-9]{1,15}(-[0-9]{1,10}){1,15}')


def ad_security_extension_sid(cert):
    """The SID ``cert``'s SID security extension carries, or None when it is absent or not
    exactly what ``_ad_security_extension`` writes for one SID: a renewal re-encodes it byte for byte."""
    try:
        raw = cert.extensions.get_extension_for_oid(_SID_SECURITY_EXT_OID).value.value
        sid = _security_ext_spec().load(raw)[0]['value'].native.decode('ascii')
    except Exception:
        return None
    if not _SID_STRING.fullmatch(sid) or _ad_security_extension(sid).value != raw:
        return None
    return sid


# CA-only constraints a leaf never carries; the allow-list below is what
# actually decides, this set documents the intent
_LEAF_CA_ONLY_EXTENSION_OIDS = frozenset({
    ExtensionOID.NAME_CONSTRAINTS,
    ExtensionOID.POLICY_CONSTRAINTS,
    ExtensionOID.INHIBIT_ANY_POLICY,
})

# The only extensions a leaf CSR may contribute to the issued certificate.
# Everything else on a leaf is the issuer's to set: CRL Distribution Points,
# AIA and Certificate Policies come from the CA configuration below, the
# Microsoft template and SID security extensions only from the caller's kwargs,
# SKI/AKI from the keys. Copying unknown extensions verbatim let an enrollee
# that reached this trunk through ACME, EST or WSTEP choose the revocation
# endpoints of its own certificate, or carry a szOID_NTDS_CA_SECURITY_EXT of
# its choosing -- the strong-mapping bypass KB5014754 closes. The SCEP
# builder applies a stricter list of the same kind (SAN, KU and EKU only);
# sub-CA CSRs (an operator holding write:cas signs those deliberately) keep
# the wider behaviour. The CA-only constraints of
# _LEAF_CA_ONLY_EXTENSION_OIDS are among what a leaf never gets from its CSR.
_LEAF_CSR_COPYABLE_EXTENSION_OIDS = frozenset({
    ExtensionOID.SUBJECT_ALTERNATIVE_NAME,
    ExtensionOID.KEY_USAGE,
    ExtensionOID.EXTENDED_KEY_USAGE,
    ExtensionOID.BASIC_CONSTRAINTS,
    ExtensionOID.TLS_FEATURE,
    ExtensionOID.OCSP_NO_CHECK,
})

# EKUs a leaf cert signed from a CSR must never carry: an OCSPSigning leaf that
# chains to the CA is trusted by validators as a delegated OCSP responder for
# the whole CA (it can sign "good" for revoked certs), and timeStamping grants
# trusted-timestamp authority. Neither may be obtained by a protocol client
# (ACME/EST) that only proved domain control or mTLS. Admin-configured delegated
# responders are issued through the dedicated certificate-creation path, not here.
_LEAF_FORBIDDEN_EKU_OIDS = frozenset({
    x509.ExtendedKeyUsageOID.OCSP_SIGNING,
    x509.ExtendedKeyUsageOID.TIME_STAMPING,
})

# anyExtendedKeyUsage defeats EKU chaining entirely: a leaf carrying it is
# usable for every purpose, which makes any per-type EKU policy meaningless.
# Never honoured from a CSR on any protocol path (ACME/EST/renewal). NB: the
# admin Sign-CSR endpoints pass allow_sensitive_ekus=True and are deliberately
# uncapped (explicit operator intent), so this block-list does not apply there.
_ANY_EKU_OID = x509.ObjectIdentifier('2.5.29.37.0')

# Microsoft Smartcard Logon — grants Active Directory interactive logon when
# paired with a UPN SAN. Never honoured from CSR-supplied EKU on a protocol
# path (same admin-path caveat as above); an operator who genuinely wants it
# passes it explicitly via ``extra_ekus``.
_SMARTCARD_LOGON_OID = x509.ObjectIdentifier('1.3.6.1.4.1.311.20.2.2')

# Per-certificate-type EKU ceiling for CSR-supplied Extended Key Usage.
#
# Without this, whatever EKU a CSR carries is copied onto the leaf, so a client
# that only proved DNS control (ACME finalize signs with cert_type
# 'server_cert') could mint a codeSigning or emailProtection certificate. The
# resolved certificate type — not the requester's CSR — decides what the leaf
# may be used for. Operator-supplied ``extra_ekus`` are deliberate admin intent
# and are merged in separately, so they are not capped here.
_TLS_EKUS = frozenset({
    x509.ExtendedKeyUsageOID.SERVER_AUTH,
    x509.ExtendedKeyUsageOID.CLIENT_AUTH,
})
_CERT_TYPE_ALLOWED_EKUS = {
    'server_cert': _TLS_EKUS,
    'server': _TLS_EKUS,
    'host': _TLS_EKUS,
    'client_cert': _TLS_EKUS,
    'usr_cert': _TLS_EKUS,
    'user': _TLS_EKUS,
    'combined_cert': _TLS_EKUS,
    'combined_server_client': _TLS_EKUS,
    'code_signing': frozenset({x509.ExtendedKeyUsageOID.CODE_SIGNING}),
    'email_cert': frozenset({
        x509.ExtendedKeyUsageOID.EMAIL_PROTECTION,
        x509.ExtendedKeyUsageOID.CLIENT_AUTH,
    }),
    # EST device enrollment — same reviewed allow-list SCEP applies to its
    # protocol enrollees (scep_service._ALLOWED_EKU_OIDS): both protocols
    # enroll the same kinds of devices, and a narrower EST ceiling silently
    # strips EKUs (e.g. ipsecIKE on a VPN gateway) that the equivalent SCEP
    # enrollment would keep.
    'device_cert': frozenset({
        x509.ExtendedKeyUsageOID.SERVER_AUTH,
        x509.ExtendedKeyUsageOID.CLIENT_AUTH,
        x509.ExtendedKeyUsageOID.EMAIL_PROTECTION,
        x509.ExtendedKeyUsageOID.CODE_SIGNING,
        x509.ExtendedKeyUsageOID.IPSEC_IKE,
    }),
}


def _default_ekus_for_cert_type(cert_type):
    """The EKU profile a leaf of *cert_type* carries when its CSR supplies no
    usable EKU.

    Shared by the no-EKU-in-CSR default and the every-EKU-refused fallback in
    ``_filter_csr_ekus`` so both shapes resolve to the same profile: a CSR
    that requests nothing and a CSR whose every request is refused must not
    end up with different key purposes. Types without a profile (e.g. the
    deliberate ``custom`` type) return an empty list.
    """
    if cert_type in ('server_cert', 'server', 'host'):
        return [x509.ExtendedKeyUsageOID.SERVER_AUTH]
    if cert_type in ('usr_cert', 'client_cert', 'user'):
        return [x509.ExtendedKeyUsageOID.CLIENT_AUTH]
    if cert_type in ('combined_server_client', 'combined_cert', 'device_cert'):
        return [
            x509.ExtendedKeyUsageOID.SERVER_AUTH,
            x509.ExtendedKeyUsageOID.CLIENT_AUTH,
        ]
    if cert_type == 'code_signing':
        return [x509.ExtendedKeyUsageOID.CODE_SIGNING]
    if cert_type == 'email_cert':
        return [x509.ExtendedKeyUsageOID.EMAIL_PROTECTION]
    return []


_TEMPLATE_KU_FLAGS = {
    'digitalsignature': 'digital_signature',
    'keyencipherment': 'key_encipherment',
    'contentcommitment': 'content_commitment',
    'nonrepudiation': 'content_commitment',
    'dataencipherment': 'data_encipherment',
    'keyagreement': 'key_agreement',
}


def _template_key_purposes(template_ext, allow_sensitive_ekus=False):
    """(KeyUsage or None, EKU OIDs or None) a bound template imposes on a leaf.

    Mirrors what the issue form (#226) and SCEP profiles (#228) do with a
    template's ``extensions_template``: a non-empty ``key_usage`` list
    replaces the CSR's KeyUsage, a non-empty ``extended_key_usage`` list
    replaces its EKUs. CA bits are never taken from a template. EKUs the
    protocol paths never hand out (OCSPSigning, timeStamping, anyEKU,
    Smartcard Logon) are dropped with a warning unless the caller is the
    admin Sign-CSR path.

    The EKU result distinguishes "the template has no EKU policy" (None:
    the CSR's own EKUs apply, filtered as usual) from "it has one but every
    entry was refused" ([]: the CSR's request must not slip back in; the
    caller issues the cert_type default profile instead).
    """
    if not isinstance(template_ext, dict):
        return None, None
    from utils.eku_validation import normalize_extra_ekus, to_object_identifiers

    usage = None
    ku_names = template_ext.get('key_usage')
    if isinstance(ku_names, list) and ku_names:
        flags = dict(
            digital_signature=False, content_commitment=False,
            key_encipherment=False, data_encipherment=False,
            key_agreement=False, key_cert_sign=False, crl_sign=False,
            encipher_only=False, decipher_only=False,
        )
        for name in ku_names:
            attr = _TEMPLATE_KU_FLAGS.get(str(name).lower())
            if attr:
                flags[attr] = True
        if any(flags.values()):
            usage = x509.KeyUsage(**flags)

    ekus = None
    eku_names = template_ext.get('extended_key_usage')
    if isinstance(eku_names, list) and eku_names:
        ekus = []
        oid_strs, err = normalize_extra_ekus(eku_names)
        if err:
            raise ValueError(f'Invalid template EKUs: {err}')
        for oid in to_object_identifiers(oid_strs):
            if not allow_sensitive_ekus and (
                oid in _LEAF_FORBIDDEN_EKU_OIDS
                or oid in (_ANY_EKU_OID, _SMARTCARD_LOGON_OID)
            ):
                logger.warning(
                    "sign_csr: dropped template EKU %s, never issued to "
                    "protocol enrollees", oid.dotted_string,
                )
                continue
            ekus.append(oid)
    return usage, ekus


def _prior_ekus(renewal_of):
    """EKUs the certificate being renewed already carries ([] if none)."""
    if renewal_of is None:
        return []
    try:
        return list(renewal_of.extensions.get_extension_for_oid(
            ExtensionOID.EXTENDED_KEY_USAGE
        ).value)
    except x509.ExtensionNotFound:
        return []


def _filter_csr_ekus(eku_oids, cert_type, allow_sensitive_ekus, renewal_of=None):
    """Cap CSR-supplied EKUs for a leaf to what *cert_type* permits.

    Returns (kept, dropped).

    ``allow_sensitive_ekus`` marks the admin Sign-CSR path — an operator with
    full CA control deliberately signing a CSR (e.g. a delegated OCSP responder
    or TSA). That is explicit human intent, so no ceiling is applied and the
    path behaves exactly as before. Every protocol path (ACME finalize, EST,
    SCEP, auto-renewal) leaves it False and gets the full cap: an enrollee that
    only proved domain control cannot widen its own leaf's key purposes.

    ``renewal_of`` is the certificate this signing renews. EKUs it already
    carries stay allowed (renewal at par): silently stripping them — e.g.
    ipsecIKE on a VPN device renewing over EST — breaks the service downstream
    with no error anywhere, which is the same reason SCEP preserves them
    (scep_service). The block-list above still applies, so OCSPSigning,
    timeStamping, anyExtendedKeyUsage and Smartcard Logon are never
    resurrected from a prior certificate.

    When every requested EKU is refused, the certificate type's own profile is
    issued instead: omitting the ExtendedKeyUsage extension entirely would
    make the leaf unrestricted for every purpose (RFC 5280 §4.2.1.12) —
    strictly weaker than the cap, and weaker than the same CSR with no EKU at
    all. A type with no profile to fall back to refuses outright.
    """
    if allow_sensitive_ekus:
        return list(eku_oids), []

    allowed = _CERT_TYPE_ALLOWED_EKUS.get(cert_type)
    if allowed is not None and renewal_of is not None:
        try:
            prior = set(renewal_of.extensions.get_extension_for_oid(
                ExtensionOID.EXTENDED_KEY_USAGE
            ).value)
        except x509.ExtensionNotFound:
            prior = set()
        extra = {
            oid for oid in prior - allowed
            if oid not in _LEAF_FORBIDDEN_EKU_OIDS
            and oid not in (_ANY_EKU_OID, _SMARTCARD_LOGON_OID)
        }
        if extra:
            logger.info(
                "sign_csr: renewal at par, keeping prior EKU(s) %s beyond "
                "the %r profile",
                sorted(o.dotted_string for o in extra), cert_type,
            )
            allowed = allowed | extra

    kept, dropped = [], []
    for oid in eku_oids:
        if oid in _LEAF_FORBIDDEN_EKU_OIDS or oid in (_ANY_EKU_OID, _SMARTCARD_LOGON_OID):
            dropped.append(oid)
            continue
        # Unknown/custom certificate types keep their historical behaviour:
        # no per-type ceiling, only the block-list above applies.
        if allowed is not None and oid not in allowed:
            dropped.append(oid)
            continue
        kept.append(oid)

    if not kept:
        # Every requested EKU was refused. Emitting no ExtendedKeyUsage
        # extension would hand back an unrestricted certificate — and create
        # the perverse incentive that a CSR requesting a forbidden EKU gets
        # MORE than a CSR requesting nothing. Fall back to the type's profile.
        kept = _default_ekus_for_cert_type(cert_type)
        if not kept:
            raise RequestRejected(
                "CSR requests only Extended Key Usages that are not permitted "
                f"for certificate type {cert_type!r}"
            )
    return kept, dropped


def request_ekus(asked, cert_type, renewal_of=None) -> list:
    """The EKUs a protocol request gets under *cert_type*: those *asked* once capped, else (None)
    the type's profile and what *renewal_of* carries."""
    from utils.eku_validation import merge_eku_lists
    if asked is not None:
        return _filter_csr_ekus(asked, cert_type, False, renewal_of=renewal_of)[0]
    return merge_eku_lists(_default_ekus_for_cert_type(cert_type), [
        oid for oid in _prior_ekus(renewal_of)
        if oid not in _LEAF_FORBIDDEN_EKU_OIDS and oid not in (_ANY_EKU_OID, _SMARTCARD_LOGON_OID)])


def grantable_ekus(held, cert_type) -> list:
    """Those of *held* a protocol request of *cert_type* may get."""
    return [oid for oid in held if oid in _CERT_TYPE_ALLOWED_EKUS[cert_type]
            and oid not in _LEAF_FORBIDDEN_EKU_OIDS]


def _capped_basic_constraints(csr_constraints, ca_cert):
    """Clamp a sub-CA's pathLenConstraint to what the parent CA permits.

    RFC 5280 §4.2.1.9: a CA with pathLenConstraint N may be followed by at most
    N further CAs in the chain, so a child issued by it may assert at most N-1;
    a parent with pathLen 0 may not issue a sub-CA at all. The value otherwise
    comes straight from the requester's CSR, so without this clamp a signed
    intermediate could claim a deeper (or unlimited) path than its issuer.
    """
    requested = csr_constraints.path_length

    try:
        parent_bc = ca_cert.extensions.get_extension_for_oid(
            ExtensionOID.BASIC_CONSTRAINTS
        ).value
        parent_limit = parent_bc.path_length
    except x509.ExtensionNotFound:
        parent_limit = None

    if parent_limit is None:
        # Unconstrained parent — the child's own request stands.
        return csr_constraints

    if parent_limit <= 0:
        raise RequestRejected(
            "Issuing CA has pathLenConstraint 0 and may not issue a subordinate CA"
        )

    max_allowed = parent_limit - 1
    if requested is None or requested > max_allowed:
        if requested is not None:
            logger.warning(
                "clamping requested sub-CA pathLenConstraint %s to %s "
                "(issuing CA permits %s)", requested, max_allowed, parent_limit,
            )
        return x509.BasicConstraints(ca=True, path_length=max_allowed)

    return csr_constraints


def capped_path_length(requested, parent_cert):
    """Clamp a sub-CA pathLenConstraint to what *parent_cert* permits.

    Public entry point for the create-CA path (POST /api/v2/cas), so both
    routes that mint a sub-CA at the same permission level enforce the same
    RFC 5280 §4.2.1.9 rule with the same error string. Returns the clamped
    value; raises ValueError when the parent may not issue a sub-CA at all.
    """
    return _capped_basic_constraints(
        x509.BasicConstraints(ca=True, path_length=requested), parent_cert
    ).path_length


def _key_usage_with_ca_signing(usage, enabled):
    """Return a KeyUsage with CA signing bits forced to the policy value."""
    return x509.KeyUsage(
        digital_signature=usage.digital_signature,
        content_commitment=usage.content_commitment,
        key_encipherment=usage.key_encipherment,
        data_encipherment=usage.data_encipherment,
        key_agreement=usage.key_agreement,
        key_cert_sign=enabled,
        crl_sign=enabled,
        encipher_only=usage.encipher_only if usage.key_agreement else False,
        decipher_only=usage.decipher_only if usage.key_agreement else False,
    )


_KEY_USAGE_BITS = ('digital_signature', 'content_commitment', 'key_encipherment', 'data_encipherment',
                   'key_agreement', 'key_cert_sign', 'crl_sign')


def _default_tls_key_usage(cabf_leaf) -> x509.KeyUsage:
    """Key Usage of a TLS leaf whose CSR asks for none; a CA in CA/Browser Forum mode gives
    RSA digitalSignature alone."""
    return x509.KeyUsage(
        digital_signature=True, key_encipherment=not cabf_leaf,
        content_commitment=False, data_encipherment=False,
        key_agreement=False, key_cert_sign=False, crl_sign=False,
        encipher_only=False, decipher_only=False,
    )


class ServerLeafUsages(NamedTuple):
    """What a server CSR obtains through sign_csr, before the key's algorithm trims Key Usage."""
    key_usage: Optional[frozenset]  # None: the bound template decides
    ekus: Optional[frozenset]       # None: the bound template decides
    tls_features: Optional[frozenset]
    ocsp_no_check: bool

    def within(self, other) -> bool:
        """Whether *self* obtains nothing *other* did not: usages included, TLS features identical."""
        return ((self.key_usage is None or other.key_usage is None or self.key_usage <= other.key_usage)
                and (self.ekus is None or other.ekus is None or self.ekus <= other.ekus)
                and self.tls_features == other.tls_features
                and (other.ocsp_no_check or not self.ocsp_no_check))


def server_leaf_usages(csr, template_ext=None, cabf_leaf=False) -> ServerLeafUsages:
    """The usages sign_csr gives a ``server_cert`` leaf for *csr*, by the filters it applies itself."""
    asked = {e.oid: e.value for e in requested_extensions(csr)}
    tpl_ku, tpl_ekus = _template_key_purposes(template_ext) if template_ext else (None, None)
    key_usage = ekus = None
    if tpl_ku is None:
        usage = asked.get(ExtensionOID.KEY_USAGE)
        usage = (_default_tls_key_usage(cabf_leaf) if usage is None
                 else _key_usage_with_ca_signing(usage, enabled=False))
        key_usage = {bit for bit in _KEY_USAGE_BITS if getattr(usage, bit)}
        if usage.key_agreement:  # the two bits are readable under keyAgreement only
            key_usage |= {bit for bit in ('encipher_only', 'decipher_only') if getattr(usage, bit)}
        key_usage = frozenset(key_usage)
    if tpl_ekus is None:
        wanted = asked.get(ExtensionOID.EXTENDED_KEY_USAGE)
        ekus = frozenset(_default_ekus_for_cert_type('server_cert') if wanted is None
                         else _filter_csr_ekus(wanted, 'server_cert', False)[0])
    features = asked.get(ExtensionOID.TLS_FEATURE)
    return ServerLeafUsages(key_usage, ekus, None if features is None else frozenset(features),
                            ExtensionOID.OCSP_NO_CHECK in asked)


def _synthesize_san_from_subject(subject, cert_type='server_cert'):
    """SAN entries a request without its own SAN gets from its subject, for
    every CSR path (utils.request_names.cn_implied_names)."""
    return cn_implied_names(subject, cert_type)


class CertificateNames(NamedTuple):
    subject: x509.Name
    sans: list
    rebuilt: bool  # the CSR's SAN extension gives way to ``sans``
    has_csr_san: bool
    override_san: Optional[list]


def certificate_names(csr, cert_type='server_cert', *, csr_exts=None, override_subject=None,
                      override_san=None, renewal_of=None, extra_san=None, san_template=None,
                      notices=None) -> CertificateNames:
    """Subject and SAN entries of the certificate *csr* is signed into (see sign_csr's arguments),
    template SAN types and name syntax checked; the one rule of the signature and its preview."""
    if csr_exts is None:
        csr_exts = requested_extensions(csr)
    # Effective subject: an override (if any) wins outright; otherwise
    # fall back to populating CN from the CSR's own first SAN DNS name
    # or IP address if the CSR's subject is empty.
    subject = override_subject if override_subject is not None else csr.subject
    if not list(subject):
        try:
            san_ext = csr_exts.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
            for name in san_ext.value:
                value = (name.value if isinstance(name, x509.DNSName)
                         else str(name.value) if isinstance(name, x509.IPAddress) else None)
                # ub-common-name is 64: a longer name stays in the SAN only
                if value and len(value) <= 64:
                    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, value)])
                    break
        except x509.ExtensionNotFound:
            pass

    # Effective SAN for constraint-checking: the CSR's own SAN extension
    # if it has one, else whatever will be auto-synthesized from the
    # (possibly overridden) subject below -- NameConstraints must see
    # the name that will actually land on the certificate, not an empty
    # list just because the CSR itself omitted SAN.
    try:
        san_ext = csr_exts.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
        csr_sans = list(san_ext.value)
        has_csr_san = True
    except x509.ExtensionNotFound:
        csr_sans = None
        has_csr_san = False

    if override_san is None and not has_csr_san and renewal_of is not None:
        # A renewal keeps its identity: the renewed certificate's names, or none,
        # never a name built from the CN (RFC 7030 §4.2.2)
        try:
            override_san = list(renewal_of.extensions.get_extension_for_class(
                x509.SubjectAlternativeName).value)
        except x509.ExtensionNotFound:
            override_san = []
    san_rebuilt = bool(extra_san)
    if override_san is not None:
        effective_sans = override_san
    elif has_csr_san:
        effective_sans = csr_sans
        if cert_type != 'intermediate_ca':
            # RFC 5280 §4.1.2.6: the subject's emailAddress is also an rfc822Name
            missing = [n for n in subject_email_names(subject) if n not in csr_sans]
            if san_template is not None and missing:
                from services.template_service import allowed_san_types, san_type_of
                allowed = allowed_san_types(san_template)
                missing = [n for n in missing if allowed is None or san_type_of(n) in allowed]
            if missing:
                effective_sans = list(csr_sans) + missing
                san_rebuilt = True
    else:
        effective_sans = _synthesize_san_from_subject(subject, cert_type)
        cn_notice = cn_without_name_notice(subject, cert_type)
        if cn_notice and notices is not None:
            notices.append(cn_notice)
    if extra_san:
        effective_sans = list(effective_sans) + [
            n for n in extra_san if n not in effective_sans]
    if san_template is not None:
        from services.template_service import allowed_san_types, check_san_types, san_type_of
        # The names that land: the override when given, else the CSR's own SAN
        requested = override_san if override_san is not None else list(csr_sans or [])
        check_san_types(san_template, list(requested) + list(extra_san or []))
        allowed = allowed_san_types(san_template)
        if allowed is not None and override_san is None and not has_csr_san:
            effective_sans = [n for n in effective_sans if san_type_of(n) in allowed]
    # Subject bounds and the syntax of the names that land; an override subject's bounds are the caller's
    refuse_malformed_request(subject, effective_sans, renewal_of,
                             caller_subject=override_subject is not None)
    return CertificateNames(subject, effective_sans, san_rebuilt, has_csr_san, override_san)


def _verified_related_certificate(csr, cert_type):
    """Certificate A a CSR's relatedCertRequest names, once verified (RFC 9763 §3.2); None without one."""
    from utils import related_cert
    from services.cert.related_pair import RelatedCertificateRefused, check_request_key, verify_request
    try:
        req = related_cert.request_from_csr_der(csr.public_bytes(serialization.Encoding.DER))
    except related_cert.RelatedCertError as e:
        raise RelatedCertificateRefused(str(e)) from e
    if req is None:
        return None
    if cert_type == 'intermediate_ca':
        raise RelatedCertificateRefused('Only an end-entity certificate may name a related certificate')
    cert_a = verify_request(req)[1]
    check_request_key(req, cert_a, csr.public_bytes(serialization.Encoding.DER))
    return cert_a


class CSROperationsMixin:
    """CSR generation and signing operations mixin"""

    @staticmethod
    def generate_csr(
        subject: x509.Name,
        key_type: Optional[str] = None,
        digest: Optional[str] = None,
        san_dns: Optional[List[str]] = None,
        san_ip: Optional[List[str]] = None,
        san_email: Optional[List[str]] = None,
        san_uri: Optional[List[str]] = None,
        san_upn: Optional[List[str]] = None,
        related_certificate: Optional[x509.Certificate] = None,
        related_private_key=None,
        private_key=None,
    ) -> Tuple[bytes, bytes]:
        """Generate a Certificate Signing Request, for a new key unless *private_key* is given. With *related_certificate* (A) and
        its *related_private_key*, the request carries an RFC 9763 relatedCertRequest."""
        # Generate private key
        # No database here: callers that know a CA, template or policy pass the resolved key
        from utils import issuance_defaults, key_algorithms
        if private_key is None:
            private_key = KeyOperationsMixin.generate_private_key(
                key_type or key_algorithms.get(issuance_defaults.BASELINE_ISSUE_KEY).trust_store_id)

        # Build CSR
        builder = x509.CertificateSigningRequestBuilder()
        builder = builder.subject_name(subject)

        # Add SANs if provided
        san_list = []
        if san_dns:
            san_list.extend([x509.DNSName(dns) for dns in san_dns])
        if san_ip:
            san_list.extend([
                x509.IPAddress(ipaddress.ip_address(ip)) for ip in san_ip
            ])
        if san_email:
            san_list.extend([x509.RFC822Name(email) for email in san_email])
        if san_uri:
            san_list.extend([x509.UniformResourceIdentifier(uri) for uri in san_uri])
        if san_upn:
            from utils.upn_san import build_upn_other_name
            for upn in san_upn:
                if upn and upn.strip():
                    san_list.append(build_upn_other_name(upn.strip()))

        if san_list:
            builder = builder.add_extension(
                x509.SubjectAlternativeName(san_list),
                critical=False,
            )

        # Sign CSR
        hash_algo = signing_hash_for(private_key, hash_algorithm(digest))
        csr = builder.sign(private_key, hash_algo, default_backend())
        if related_certificate is not None:
            from utils import related_cert
            request = related_cert.build_request(
                related_certificate, related_private_key,
                related_cert.data_url_for([related_certificate]))
            csr = related_cert.csr_with_request(csr, private_key, request)

        # Serialize
        csr_pem = csr.public_bytes(serialization.Encoding.PEM)
        key_pem = private_key_to_pem(private_key)

        return csr_pem, key_pem

    @staticmethod
    def generate_ca_csr(
        subject: x509.Name,
        private_key,
        digest: Optional[str] = None,
        path_length: Optional[int] = None,
        key_usage: Optional[List[str]] = None,
    ) -> bytes:
        """Generate a CA-flavored CSR for external signing (#298).

        The CSR asserts BasicConstraints CA:TRUE (with the requested
        pathLenConstraint, which the external signer may clamp) and a CA
        KeyUsage, both critical. No SKI is included — signers regenerate it
        from the public key, exactly as UCM's own sign_csr does. The key is
        passed in rather than generated here: HSM-backed keys
        (HsmRSAPrivateKey/HsmECPrivateKey are virtual rsa/ec subclasses) sign
        the CSR like any local key. A key that takes no digest (ML-DSA)
        ignores *digest*.
        """
        from utils.ca_profile import (
            DEFAULT_INTERMEDIATE_KEY_USAGE, build_key_usage_extension,
        )

        builder = (
            x509.CertificateSigningRequestBuilder()
            .subject_name(subject)
            .add_extension(
                x509.BasicConstraints(ca=True, path_length=path_length),
                critical=True,
            )
            .add_extension(
                build_key_usage_extension(key_usage or DEFAULT_INTERMEDIATE_KEY_USAGE),
                critical=True,
            )
        )

        hash_algo = hash_algorithm(digest)
        sign_hash = signing_hash_for(private_key, hash_algo)
        csr = builder.sign(private_key, sign_hash, default_backend(),
                           rsa_padding=rsa_padding_for(private_key, sign_hash))
        return csr.public_bytes(serialization.Encoding.PEM)

    @staticmethod
    def sign_csr(
        csr_pem: bytes,
        ca_cert: x509.Certificate,
        ca_private_key,
        validity_days: int = 397,
        digest: Optional[str] = None,
        cert_type: str = 'server_cert',
        cdp_url: str = None,
        cdp_urls: Optional[List[str]] = None,
        ocsp_url: str = None,
        ocsp_urls: Optional[List[str]] = None,
        aia_ca_issuers_url: str = None,
        aia_ca_issuers_urls: Optional[List[str]] = None,
        cps_uri: Optional[str] = None,
        cps_oid: Optional[str] = None,
        ocsp_must_staple: bool = False,
        extra_ekus: Optional[List[str]] = None,
        renewal_of=None,
        allow_sensitive_ekus: bool = False,
        require_pop: bool = True,
        ms_certificate_template_oid: Optional[str] = None,
        override_subject: Optional[x509.Name] = None,
        override_san: Optional[List[x509.GeneralName]] = None,
        requester_sid: Optional[str] = None,
        template_ext: Optional[dict] = None,
        extra_san: Optional[List[x509.GeneralName]] = None,
        policy_scope: Optional[dict] = None,
        san_template=None,
        qualification_template=None,
        notices: Optional[list] = None,
        custom_extensions: Optional[list] = None,
        not_before: Optional[datetime] = None,
        not_after: Optional[datetime] = None,
        before_publication=None,
        validity_seconds: Optional[int] = None,
        no_expiry: bool = False,
        key_only: bool = False,
    ) -> bytes:
        """Sign a CSR with a CA. ``validity_seconds``: the exact duration (#477), which wins
        over ``validity_days``. ``before_publication``: called with the signed leaf before
        anything leaves the server (the CT pre-certificate), to refuse it first. ``renewal_of``: existing certificate this
        signing renews — its names are graced by NameConstraints validation,
        and stand for the SAN of a CSR that carries none.
        ``allow_sensitive_ekus``: keep OCSPSigning/timeStamping from the CSR —
        reserved for the admin Sign-CSR path (an operator explicitly signing a
        delegated responder/TSA CSR); protocol enrollees never get them.
        ``require_pop=False`` skips the self-signature (proof-of-possession)
        check — only WSTEP passes this, for CSRs unwrapped from a PKCS#7/CMC
        envelope whose inner CertificationRequest isn't reliably self-signed
        by real Windows clients (see wstep_service._validate_csr, which
        makes the same exception for the same reason).
        ``ms_certificate_template_oid``: see the extension-building block
        below — only WSTEP passes this.
        ``override_subject``: replaces the CSR's own (possibly empty)
        subject before anything else happens with it — only WSTEP's Kerberos
        binding passes this, for the "naked" (no CN, no SAN) CSRs real
        Windows GPO autoenrollment submits for templates configured to build
        the subject from AD, trusting the CA to derive it server-side (see
        services/ad_connector/lookup.py). Computed before NameConstraints
        validation below, not after, so the constraint check sees the name
        that will actually land on the certificate rather than the raw
        CSR's own (empty) one — applying it later would let a CA's
        NameConstraints be silently bypassed by whatever subject was
        derived server-side.
        ``override_san``: replaces the CSR's SAN or the auto-synthesized one
        outright when given, instead of deriving it from ``override_subject``'s CN via
        ``_synthesize_san_from_subject``. Needed for AD-derived user
        subjects: a user's directory-path CN (e.g. "Roy Hagland") isn't a
        DNS name or email address, so synthesis would build a nonsensical
        DNSName SAN entry — real ADCS instead puts the user's UPN in SAN as
        a Microsoft OtherName, which the caller (wstep_service) builds and
        passes here directly.
        ``requester_sid``: the authenticated requester's AD SID (
        ``"S-1-5-21-..."`` string form), embedded as the SID security
        extension (KB5014754 strong certificate mapping). WSTEP passes it at
        Kerberos issuance, WSTEP and EST at renewal (the renewed certificate's
        own SID, never the CSR's), independent of ``override_subject``: it
        identifies who authenticated, not what subject was requested.
        ``extra_san``: names the operator adds to the request's own (admin
        Sign CSR only); with a request that names none, they join those its
        CN implies, a CN that is not a hostname giving no DNS name.
        ``policy_scope``: ``{ca_id, template_id, digest_explicit, subject_dns}`` of
        the issuance; the policies in that scope bind the key type and the digest
        (an implicit one yields to them). Every production caller passes it.
        ``subject_dns``: DNS names the subject requests (ACME CN, RFC 8555 §7.4),
        counted with the SAN's.
        ``san_template``: template whose SAN types bind the request's names;
        names implied by the subject alone are dropped instead of refused.
        ``qualification_template``: template whose qcStatements and policy OIDs
        land on a leaf (WSTEP passes its matched template; EST and mTLS pass none).
        ``notices``: list that receives what was granted otherwise than asked.
        ``custom_extensions``: validated ``{oid, critical, value}`` entries
        (utils.custom_extensions) added verbatim.
        ``no_expiry``: the caller asked for a certificate without expiry, the only way
        a ``not_after`` at 9999-12-31T23:59:59Z is signed.
        ``key_only``: the CSR gives its public key and nothing else; its subject, extensions and
        attributes are not read (ACME device attestation), and ``override_subject`` and
        ``override_san`` are the certificate's names."""
        if key_only and (override_subject is None or override_san is None):
            raise ValueError('key_only needs override_subject and override_san')
        from utils.eku_validation import normalize_extra_ekus, to_object_identifiers, merge_eku_lists

        # Load CSR
        csr = x509.load_pem_x509_csr(csr_pem, default_backend())
        csr_exts = x509.Extensions([]) if key_only else requested_extensions(csr)

        # Key-strength floor. Enforced here rather than at each caller so every
        # issuance path (admin sign-CSR, ACME finalize, EST/SCEP, renewal)
        # inherits it from the one place that actually applies a CA signature.
        # Before the signature check: a key pyca cannot load cannot be verified either.
        from utils.key_type import validate_enrollment_csr
        key_err = validate_enrollment_csr(csr)
        if key_err:
            raise RequestRejected(f"CSR public key rejected: {key_err}")
        from services.compromised_keys import refuse_compromised_csr
        refuse_compromised_csr(csr)
        # A CA in CA/Browser Forum mode reads the key as the CSR encodes it (an RSA-PSS key, BR 7.1.3.1)
        check_request = getattr(ca_private_key, 'cabf_check_request', None)
        if check_request is not None:
            check_request(csr)
        if require_pop and not csr_signature_valid(csr):
            from utils.csr_diagnostics import weak_csr_hash_error
            raise RequestRejected(weak_csr_hash_error(csr) or "CSR has invalid signature")
        related_a = None if key_only else _verified_related_certificate(csr, cert_type)

        names = certificate_names(csr, cert_type, csr_exts=csr_exts, override_subject=override_subject,
                                  override_san=override_san, renewal_of=renewal_of, extra_san=extra_san,
                                  san_template=san_template, notices=notices)
        subject, effective_sans, san_rebuilt = names.subject, names.sans, names.rebuilt
        has_csr_san, override_san = names.has_csr_san, names.override_san

        # The CA can only vouch inside its own validity window, and the leaf
        # never outlives it (RFC 5280 §6.1) -- checked here for every caller
        # of this trunk rather than by each of them
        check_issuer_window(ca_cert)
        # The no-expiry instant is signed only when asked for as such, never as a requested date
        if not_after is not None and is_no_expiry(not_after) and no_expiry is not True:
            raise ValidityOutOfRange(f'notAfter must be earlier than {NO_EXPIRY_TEXT}')

        # Issuance policies: key type and signature hash (#397)
        from services.policy_service import (DnsNameCountRefused, PolicyEvaluationService, PolicyViolation,
                                             RequestedValidityRefused, key_label_for_public_key)
        policies = []
        window_refused = count_refused = False
        if policy_scope is not None:
            policies = PolicyEvaluationService.applicable_policies(
                policy_scope.get('ca_id'), policy_scope.get('template_id'),
                common_names(subject),
                [n.value for n in (effective_sans or []) if isinstance(n, x509.DNSName)])
        policy_context = {'operation': 'issuance', 'ca_id': (policy_scope or {}).get('ca_id'),
                          'subject': most_specific_common_name(subject)}
        sign_hash, violations = PolicyEvaluationService.checked_signing_hash(
            policies, ca_private_key, digest,
            explicit=bool((policy_scope or {}).get('digest_explicit', policy_scope is None)),
            key_type=key_label_for_public_key(csr.public_key()), context=policy_context,
            pq_hybrid=related_a is not None)
        duration = (int(validity_seconds) if validity_seconds is not None
                    else int(validity_days) * SECONDS_PER_DAY)
        now = utc_now()  # one clock for the duration judged and both ends: the span is exact
        if not_after is not None:
            # A requested notAfter is issued as asked: its duration is what the policies judge,
            # less the skew UCM's own certificates carry beyond their duration
            duration = max(1, math.ceil(
                (not_after - (not_before or now) - CERT_NOT_BEFORE_SKEW).total_seconds()))
        if policy_scope is not None:
            # Name count, validity ceiling and key horizons, for the protocols as for the form
            # Every SAN dNSName, plus each requested subject name the SAN does not already carry
            san_dns = [n.value for n in (effective_sans or []) if isinstance(n, x509.DNSName)]
            landed = {d.lower().rstrip('.') for d in san_dns}
            dns_count = len(san_dns) + len({d.lower().rstrip('.') for d in policy_scope.get('subject_dns') or ()}
                                           - landed)
            limit_violations, capped, capped_by = PolicyEvaluationService.enforce_rules(
                policies, key_type=key_label_for_public_key(csr.public_key()),
                dns_name_count=dns_count, validity_seconds=duration,
                # Key horizons judge the notAfter actually issued, requested dates included
                not_after=not_after.date() if not_after is not None else None,
                not_before=not_before,
                context=policy_context, pq_hybrid=related_a is not None)
            violations = list(dict.fromkeys(list(violations) + limit_violations))
            count_refused = bool(PolicyEvaluationService.dns_name_count_violations(policies, dns_count))
            if capped_by and not_after is not None:
                window_refused = True
                violations.append(f"The requested validity exceeds the {_duration_words(capped)} "
                                  f"allowed by policy '{capped_by}'")
            elif capped_by:
                logger.info(f"Validity capped to {_duration_words(capped)} by policy '{capped_by}'")
                duration = capped
        if violations:
            if count_refused and not window_refused:
                raise DnsNameCountRefused('; '.join(violations), policies)
            raise (RequestedValidityRefused if window_refused else PolicyViolation)('; '.join(violations))
        from services.cabf import profile as cabf_profile
        cabf_leaf = cabf_profile.in_mode(ca_private_key) and cert_type != 'intermediate_ca'
        if cabf_leaf and not_after is None:
            duration = cabf_profile.configured_duration(
                ca_private_key, duration, int(CERT_NOT_BEFORE_SKEW.total_seconds()) if not_before is None else 0,
                notices)

        # Build certificate from CSR
        builder = x509.CertificateBuilder()
        builder = builder.subject_name(subject)
        builder = builder.issuer_name(ca_cert.subject)
        builder = builder.public_key(csr.public_key())
        builder = builder.serial_number(x509.random_serial_number())
        start = not_before or cert_not_before(now)
        if not_after is not None and clamp_not_after(not_after, ca_cert) != not_after:
            raise ValueError('The requested notAfter is later than the issuing CA certificate expires')
        builder = builder.not_valid_before(start)
        builder = builder.not_valid_after(not_after if not_after is not None else granted_not_after(
            (not_before or now), duration, ca_cert))

        # Copy only extensions appropriate for the requested certificate role.
        # CA-only constraints from an enrollee CSR must never reach a leaf.
        issuing_ca = cert_type == 'intermediate_ca'
        try:
            csr_basic_constraints = csr_exts.get_extension_for_oid(
                ExtensionOID.BASIC_CONSTRAINTS
            )
        except x509.ExtensionNotFound:
            csr_basic_constraints = None

        if (
            issuing_ca
            and csr_basic_constraints is not None
            and not csr_basic_constraints.value.ca
        ):
            raise RequestRejected(
                "Intermediate CA CSR BasicConstraints must set ca=True"
            )

        # A template bound to the issuance context (an ACME profile): its
        # KU/EKU replace the CSR's, the operator bound that policy to the
        # endpoint explicitly (same rule as SCEP profiles, #228). Leaves only.
        tpl_ku, tpl_ekus = (None, None)
        if not issuing_ca and template_ext:
            tpl_ku, tpl_ekus = _template_key_purposes(template_ext, allow_sensitive_ekus)

        # Never copy SKI/AKI from the CSR — always derive them from the keys.
        skip_from_csr = {
            ExtensionOID.SUBJECT_KEY_IDENTIFIER,
            ExtensionOID.AUTHORITY_KEY_IDENTIFIER,
        }
        # The operator's custom extensions win over the CSR's (sub-CA copy)
        skip_from_csr |= {x509.ObjectIdentifier(e['oid']) for e in custom_extensions or ()}
        # RFC 9608 section 2: noRevAvail MUST NOT be present in a CA certificate
        if issuing_ca:
            from utils.ca_pointer_extensions import NO_REV_AVAIL_OID
            skip_from_csr.add(NO_REV_AVAIL_OID)
        for extension in csr_exts:
            if extension.oid in skip_from_csr:
                continue
            if not issuing_ca and extension.oid not in _LEAF_CSR_COPYABLE_EXTENSION_OIDS:
                logger.info(
                    "sign_csr: ignoring CSR extension %s -- not one a leaf "
                    "request may set (issuer-controlled or unknown)",
                    extension.oid.dotted_string,
                )
                continue
            if extension.oid == ExtensionOID.BASIC_CONSTRAINTS:
                if issuing_ca:
                    constraints = _capped_basic_constraints(
                        extension.value, ca_cert
                    )
                else:
                    constraints = x509.BasicConstraints(ca=False, path_length=None)
                builder = builder.add_extension(constraints, critical=True)
                continue
            if extension.oid == ExtensionOID.KEY_USAGE:
                if tpl_ku is not None:
                    continue  # the bound template governs Key Usage
                usage = _key_usage_with_ca_signing(
                    extension.value, enabled=issuing_ca
                )
                # RFC 5280 §4.2.1.3: conforming CAs mark Key Usage critical;
                # the CSR's own flag is not what decides it on a leaf either.
                builder = builder.add_extension(usage, critical=True)
                continue
            if extension.oid == ExtensionOID.EXTENDED_KEY_USAGE and not issuing_ca:
                if tpl_ekus is not None:
                    continue  # the bound template governs Extended Key Usage
                safe_ekus, dropped_oids = _filter_csr_ekus(
                    extension.value, cert_type, allow_sensitive_ekus,
                    renewal_of=renewal_of,
                )
                if dropped_oids:
                    logger.warning(
                        "sign_csr: dropped EKU(s) %s from CSR, not permitted "
                        "for certificate type %r (the resolved certificate "
                        "type, not the CSR, decides leaf key purposes)",
                        [oid.dotted_string for oid in dropped_oids], cert_type,
                    )
                if safe_ekus:
                    builder = builder.add_extension(
                        x509.ExtendedKeyUsage(safe_ekus), extension.critical
                    )
                    builder = add_ocsp_nocheck_if_responder(builder, safe_ekus)
                continue
            if extension.oid == ExtensionOID.OCSP_NO_CHECK and any(
                e.oid == ExtensionOID.OCSP_NO_CHECK for e in builder._extensions
            ):
                # Already added next to the OCSPSigning EKU above: a request
                # built the right way carries it too (#347 review)
                continue
            if extension.oid == ExtensionOID.TLS_FEATURE:
                # A requested Must-Staple (status_request) joins whatever
                # TLS features the CSR asked for, instead of the CSR's own
                # feature list silently displacing it below.
                features = list(extension.value)
                if ocsp_must_staple and x509.TLSFeatureType.status_request not in features:
                    features.append(x509.TLSFeatureType.status_request)
                # RFC 7633 §4: never critical, clients unaware of it would
                # reject the certificate
                builder = builder.add_extension(x509.TLSFeature(features), critical=False)
                continue
            if extension.oid == ExtensionOID.SUBJECT_ALTERNATIVE_NAME:
                if override_san is not None:
                    continue  # replaced by the override, added below
                # RFC 5280 §4.2.1.6: SAN MUST be critical when the subject
                # is empty -- the CSR's flag cannot override that.
                san_value = (x509.SubjectAlternativeName(effective_sans)
                             if san_rebuilt else extension.value)
                builder = builder.add_extension(
                    san_value, extension.critical or len(subject) == 0
                )
                continue
            builder = builder.add_extension(extension.value, extension.critical)

        # Auto-add SAN from CN if the CSR had no SAN extension -- reuses
        # effective_sans, already computed above for NameConstraints, so
        # what got constraint-checked and what actually lands on the
        # certificate can't drift apart.
        if (not has_csr_san or override_san is not None) and effective_sans:
            builder = builder.add_extension(
                x509.SubjectAlternativeName(effective_sans),
                critical=len(subject) == 0,
            )

        # Add basic extensions if not in CSR
        try:
            csr_exts.get_extension_for_oid(ExtensionOID.BASIC_CONSTRAINTS)
        except x509.ExtensionNotFound:
            if cert_type == 'intermediate_ca':
                # Route the default through the same clamp as a CSR-supplied
                # BasicConstraints: UCM's own generate_csr emits no
                # BasicConstraints at all, so without this the pathLen-0
                # refusal above never fired on the default API path (the
                # clamp itself is a no-op for any parent that may issue a
                # sub-CA, since the requested 0 is always within budget).
                builder = builder.add_extension(
                    _capped_basic_constraints(
                        x509.BasicConstraints(ca=True, path_length=0), ca_cert
                    ),
                    critical=True,
                )
            else:
                builder = builder.add_extension(
                    x509.BasicConstraints(ca=False, path_length=None),
                    critical=True,
                )

        # Add key usage based on cert type, unless the CSR or the bound
        # template supplied one (the template's replaces the CSR's, skipped
        # in the copy loop above)
        if tpl_ku is not None:
            builder = builder.add_extension(tpl_ku, critical=True)
            has_key_usage = True
        else:
            try:
                csr_exts.get_extension_for_oid(ExtensionOID.KEY_USAGE)
                has_key_usage = True
            except x509.ExtensionNotFound:
                has_key_usage = False
        if not has_key_usage:
            if cert_type == 'intermediate_ca':
                builder = builder.add_extension(
                    x509.KeyUsage(
                        digital_signature=True, key_encipherment=False,
                        content_commitment=False, data_encipherment=False,
                        key_agreement=False, key_cert_sign=True, crl_sign=True,
                        encipher_only=False, decipher_only=False,
                    ),
                    critical=True,
                )
            elif cert_type in ('server_cert', 'device_cert'):
                # device_cert is the EST profile: before it existed, EST signed
                # under server_cert and its no-KeyUsage CSRs (the plain
                # `openssl req -new` shape) got this TLS pair. The profile
                # split must not silently drop the extension — a leaf with no
                # KeyUsage is unrestricted (RFC 5280 §4.2.1.3).
                builder = builder.add_extension(_default_tls_key_usage(cabf_leaf), critical=True)
            elif cert_type in _PROFILE_FOR_CERT_TYPE:
                # A client, code-signing or S/MIME leaf gets its type's usage too,
                # as from the issue form; the key's algorithm trims it below
                from utils.cert_profiles import profile_for
                builder = builder.add_extension(
                    x509.KeyUsage(**profile_for(_PROFILE_FOR_CERT_TYPE[cert_type])['ku']),
                    critical=True,
                )

        # Add Extended Key Usage if not in CSR
        extra_oid_strs, extra_err = normalize_extra_ekus(extra_ekus)
        if extra_err:
            raise ValueError(f'Invalid extra_ekus: {extra_err}')
        extra_oids = to_object_identifiers(extra_oid_strs)

        try:
            existing_eku = csr_exts.get_extension_for_oid(ExtensionOID.EXTENDED_KEY_USAGE)
            csr_has_eku = True
        except x509.ExtensionNotFound:
            existing_eku = None
            csr_has_eku = False

        if tpl_ekus is not None:
            # The bound template governs Extended Key Usage (the CSR's own
            # was skipped in the copy loop); operator extra_ekus still merge
            # on top, as on the issue form. Renewal at par does not apply:
            # the template is the policy, prior EKUs outside it are not
            # resurrected. A template whose every EKU was refused imposes
            # the cert_type default profile, never the CSR's request, unless
            # extra_ekus already give the leaf its purposes.
            if not tpl_ekus and not extra_oids:
                logger.warning(
                    "sign_csr: every template EKU was refused for certificate "
                    "type %r; issuing its default profile instead", cert_type,
                )
            merged = merge_eku_lists(
                tpl_ekus or ([] if extra_oids else _default_ekus_for_cert_type(cert_type)),
                extra_oids,
            )
            if merged:
                builder = builder.add_extension(
                    x509.ExtendedKeyUsage(merged), critical=False
                )
                builder = add_ocsp_nocheck_if_responder(builder, merged)
        elif not csr_has_eku:
            # Renewal at par applies to a CSR that requests nothing as well:
            # the type's default profile is not necessarily what the
            # certificate being renewed carries (an EST device_cert enrolment
            # gets serverAuth+clientAuth; scheduled auto-renewal re-signs the
            # stored no-EKU CSR under the default server_cert). Without this,
            # renewal silently narrows the leaf — the exact failure
            # renewal_of exists to prevent. The hard block-list still wins:
            # OCSPSigning, timeStamping, anyEKU and Smartcard Logon are never
            # resurrected from a prior certificate. Deliberately NOT routed
            # through _filter_csr_ekus: an all-blocked prior set on an
            # unprofiled type would hit its empty-kept fallback and raise,
            # turning a renewal into a hard failure.
            merged = merge_eku_lists(request_ekus(None, cert_type, renewal_of), extra_oids)
            if merged:
                builder = builder.add_extension(
                    x509.ExtendedKeyUsage(merged),
                    critical=False,
                )
                builder = add_ocsp_nocheck_if_responder(builder, merged)
        elif extra_oids:
            # Re-merging the CSR's original EKUs must not resurrect the
            # sensitive ones the copy loop above just dropped
            csr_ekus, _dropped = _filter_csr_ekus(
                existing_eku.value, cert_type, allow_sensitive_ekus,
                renewal_of=renewal_of,
            )
            merged = merge_eku_lists(csr_ekus, extra_oids)
            new_builder = x509.CertificateBuilder()
            new_builder = new_builder.subject_name(builder._subject_name)
            new_builder = new_builder.issuer_name(builder._issuer_name)
            new_builder = new_builder.public_key(builder._public_key)
            new_builder = new_builder.serial_number(builder._serial_number)
            new_builder = new_builder.not_valid_before(builder._not_valid_before)
            new_builder = new_builder.not_valid_after(builder._not_valid_after)
            for ext in builder._extensions:
                if ext.oid == ExtensionOID.EXTENDED_KEY_USAGE:
                    continue
                new_builder = new_builder.add_extension(ext.value, ext.critical)
            new_builder = new_builder.add_extension(
                x509.ExtendedKeyUsage(merged), critical=existing_eku.critical
            )
            new_builder = add_ocsp_nocheck_if_responder(new_builder, merged)
            builder = new_builder

        # Checked once the EKUs are settled: they decide whether the CN may name a host
        issued_ekus = next((e.value for e in builder._extensions
                            if e.oid == ExtensionOID.EXTENDED_KEY_USAGE), None)
        ConstraintsMixin._validate_name_constraints(
            ca_cert, subject, effective_sans if effective_sans else None, renewal_of=renewal_of,
            cn_may_name_host=cn_may_name_host(cert_type, list(issued_ekus or ())),
        )

        # Drops the bits the key cannot honour (#327, RFC 3279 §2.3.1), on a leaf or a
        # sub-CA. Applied once the EKU is settled: an S/MIME leaf on an EC key keeps
        # its encipherment intent as keyAgreement.
        asked_ku = builder_key_usage(builder)
        builder = constrain_builder_key_usage(builder)
        # A bit the template or CSR asked for is dropped out loud; the default's silently
        if notices is not None and has_key_usage and asked_ku is not None:
            notice = key_usage_notice(builder._public_key, asked_ku, builder_key_usage(builder))
            if notice:
                notices.append(notice)

        def _sub_ca_csr_supplied(oid) -> bool:
            # A leaf never gets these from its CSR (dropped by the allow-list
            # above), so the CA's own configuration always applies to it.
            if not issuing_ca:
                return False
            try:
                csr_exts.get_extension_for_oid(oid)
                return True
            except x509.ExtensionNotFound:
                return False

        # CRL Distribution Points
        all_cdp = cdp_urls or ([cdp_url] if cdp_url else [])
        if all_cdp:
            if not _sub_ca_csr_supplied(ExtensionOID.CRL_DISTRIBUTION_POINTS):
                dist_points = [
                    x509.DistributionPoint(
                        full_name=[x509.UniformResourceIdentifier(url)],
                        relative_name=None, reasons=None, crl_issuer=None
                    )
                    for url in all_cdp
                ]
                builder = builder.add_extension(
                    x509.CRLDistributionPoints(dist_points),
                    critical=False
                )

        # Authority Information Access
        all_ocsp = ocsp_urls or ([ocsp_url] if ocsp_url else [])
        all_aia = aia_ca_issuers_urls or ([aia_ca_issuers_url] if aia_ca_issuers_url else [])
        aia_descriptions = []
        for uri in all_ocsp:
            aia_descriptions.append(
                x509.AccessDescription(
                    x509.oid.AuthorityInformationAccessOID.OCSP,
                    x509.UniformResourceIdentifier(uri)
                )
            )
        for url in all_aia:
            aia_descriptions.append(
                x509.AccessDescription(
                    x509.oid.AuthorityInformationAccessOID.CA_ISSUERS,
                    x509.UniformResourceIdentifier(url)
                )
            )
        if aia_descriptions:
            if not _sub_ca_csr_supplied(ExtensionOID.AUTHORITY_INFORMATION_ACCESS):
                builder = builder.add_extension(
                    x509.AuthorityInformationAccess(aia_descriptions),
                    critical=False
                )

        # Certificate Policies: a reserved CA/B Forum OID first, then the CA's CPS
        # policy and the template's OIDs (leaves only); qcStatements from the same template
        qc_tpl_ext = {}
        if not issuing_ca:
            from services.template_service import template_extensions
            qc_tpl_ext = template_extensions(qualification_template) \
                if qualification_template is not None else {}
        policy_oids = template_policy_oids(qc_tpl_ext)
        if cabf_leaf:  # the reserved policy of the CA's type, with or without a CPS URI
            policy_oids = cabf_profile.subscriber_policy_oids(
                getattr(ca_private_key, 'cabf_validation_type', None), policy_oids)
        if cps_uri or policy_oids:
            if not _sub_ca_csr_supplied(ExtensionOID.CERTIFICATE_POLICIES):
                builder = add_certificate_policies(builder, cps_uri, cps_oid, policy_oids)
        builder = add_qc_statements(builder, qc_tpl_ext)
        builder = add_custom_extensions(builder, custom_extensions)

        # SubjectKeyIdentifier from the CSR subject public key; none on a subscriber certificate
        # of a CA in CA/Browser Forum mode (BR 7.1.2.7.6: NOT RECOMMENDED)
        if not cabf_leaf:
            builder = builder.add_extension(
                x509.SubjectKeyIdentifier.from_public_key(csr.public_key()),
                critical=False
            )

        # AuthorityKeyIdentifier — always from the issuing CA's SKI
        builder = builder.add_extension(
            authority_key_identifier_from_issuer(ca_cert),
            critical=False
        )

        # OCSP Must-Staple (a CSR carrying TLSFeature had status_request
        # merged into it in the copy loop above)
        if ocsp_must_staple and not any(
            e.oid == ExtensionOID.TLS_FEATURE for e in builder._extensions
        ):
            builder = builder.add_extension(
                x509.TLSFeature([x509.TLSFeatureType.status_request]),
                critical=False,
            )

        # RFC 9763 §4.1: B asserts nothing A does not carry, and names A by its hash
        if related_a is not None:
            from services.cert.related_pair import linked_builder
            builder = linked_builder(builder, related_a)

        # Microsoft Certificate Template extension (szOID_CERTIFICATE_TEMPLATE,
        # 1.3.6.1.4.1.311.21.7) — only WSTEP passes this. Real Windows clients
        # read this back off the issued cert to confirm it matches the policy
        # they selected via XCEP; a cert with no template property at all was
        # observed failing CX509Enrollment::Enroll with CERTSRV_E_PROPERTY_EMPTY
        # ("the requested property value is empty") during real-client interop
        # testing. `cryptography` has no built-in type for this MS-CRTD
        # extension, so it's hand-built and added as UnrecognizedExtension.
        if ms_certificate_template_oid:
            builder = builder.add_extension(
                _certificate_template_extension(ms_certificate_template_oid),
                critical=False,
            )

        # Microsoft SID security extension (szOID_NTDS_CA_SECURITY_EXT,
        # 1.3.6.1.4.1.311.25.2) for KB5014754 strong certificate mapping —
        # WSTEP passes it at Kerberos issuance (SID resolved by the AD Connector),
        # WSTEP and EST at renewal (the renewed certificate's SID). Non-critical,
        # matching real ADCS's own issuance (confirmed against a captured
        # real cert — see _ad_security_extension's docstring).
        if requester_sid:
            builder = builder.add_extension(
                _ad_security_extension(requester_sid),
                critical=False,
            )

        if policy_scope is not None and any(
                isinstance(e.value, x509.ExtendedKeyUsage)
                and x509.ExtendedKeyUsageOID.TIME_STAMPING in e.value
                for e in builder._extensions):
            tsa_violations = PolicyEvaluationService.tsa_signer_violations(
                policy_scope.get('ca_id'), csr.public_key())
            if tsa_violations:
                raise PolicyViolation('; '.join(tsa_violations))

        # RFC 9608 on the window actually signed; a sub-CA never carries it (skipped from its CSR above)
        if not issuing_ca:
            from models import CA, db
            from utils.ca_pointer_extensions import apply_short_lived
            scope_ca_id = (policy_scope or {}).get('ca_id')
            builder = apply_short_lived(builder, db.session.get(CA, scope_ca_id) if scope_ca_id else None)

        # Sign; a CA in CA/Browser Forum mode adds its SHOULD-level findings to the notices
        from services.cabf import collect_notices
        with collect_notices(notices):
            certificate = builder.sign(
                private_key=ca_private_key,
                algorithm=sign_hash,
                backend=default_backend(),
                rsa_padding=rsa_padding_for(ca_private_key, sign_hash),
            )

        # Apply the Certificate Transparency policy (embed SCTs, enforce
        # ct_required) for leaf certs. This is the shared issuance path for
        # ACME finalize, EST and the API sign-CSR endpoint — previously only
        # the web create-certificate path honored CT, so ct_required silently
        # did nothing for ACME. Never applied to intermediate CAs.
        if not issuing_ca:
            if before_publication is not None:
                before_publication(certificate)
            from utils.ct_client import apply_ct_policy
            certificate, _ = apply_ct_policy(certificate, ca_cert, ca_private_key)

        return certificate.public_bytes(serialization.Encoding.PEM)
