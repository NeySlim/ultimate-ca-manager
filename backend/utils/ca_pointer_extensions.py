"""The issuer-controlled pointer extensions of a leaf: CRL Distribution
Points, Authority Information Access (OCSP, caIssuers) and the CPS policy,
built from the CA's configuration the same way on every path (the CSR
trunk, the issue form, the timestamp signer, in-place renewal); and what a
short-lived leaf carries instead of revocation pointers (RFC 9608)."""
import copy

from cryptography import x509
from cryptography.x509.oid import AuthorityInformationAccessOID, ExtendedKeyUsageOID, ExtensionOID

from utils.validity import SHORT_LIVED_MAX_SECONDS

# RFC 9608 §2: id-ce-noRevAvail, NULL, never critical
NO_REV_AVAIL_OID = x509.ObjectIdentifier('2.5.29.56')
_NULL = b'\x05\x00'
_QC_STATEMENTS_OID = x509.ObjectIdentifier('1.3.6.1.5.5.7.1.3')
_DOCUMENT_SIGNING_EKU = x509.ObjectIdentifier('1.3.6.1.5.5.7.3.36')  # RFC 9336
# RFC 9608 §1: revoking a long-lived signature still says when the compromise was found
_DURABLE_SIGNATURE_EKUS = frozenset({
    ExtendedKeyUsageOID.TIME_STAMPING, ExtendedKeyUsageOID.CODE_SIGNING,
    ExtendedKeyUsageOID.EMAIL_PROTECTION, _DOCUMENT_SIGNING_EKU,
})
_STAPLED = frozenset({x509.TLSFeatureType.status_request, x509.TLSFeatureType.status_request_v2})


class ShortLivedMustStaple(ValueError):
    """OCSP Must-Staple asked on a leaf that no OCSP response will ever cover."""


def add_ca_pointer_extensions(builder: x509.CertificateBuilder, ca,
                              extra_policy_oids=()) -> x509.CertificateBuilder:
    """Embed the CA's CDP / AIA / CPS URLs when it publishes them, and any
    *extra_policy_oids* after the CPS policy, a CA/B Forum reserved OID first."""
    if ca.cdp_enabled:
        cdp_urls = [u.replace('{ca_refid}', ca.url_ref) for u in ca.get_cdp_urls()]
        if cdp_urls:
            builder = builder.add_extension(
                x509.CRLDistributionPoints([
                    x509.DistributionPoint(
                        full_name=[x509.UniformResourceIdentifier(u)],
                        relative_name=None, reasons=None, crl_issuer=None,
                    ) for u in cdp_urls
                ]),
                critical=False,
            )
    aia = []
    if ca.ocsp_enabled:
        for uri in ca.get_ocsp_urls():
            aia.append(x509.AccessDescription(
                x509.oid.AuthorityInformationAccessOID.OCSP,
                x509.UniformResourceIdentifier(uri)))
    if ca.aia_ca_issuers_enabled:
        for url in ca.get_aia_urls():
            aia.append(x509.AccessDescription(
                x509.oid.AuthorityInformationAccessOID.CA_ISSUERS,
                x509.UniformResourceIdentifier(url.replace('{ca_refid}', ca.url_ref))))
    if aia:
        builder = builder.add_extension(
            x509.AuthorityInformationAccess(aia), critical=False)
    from utils.qc_statements import add_certificate_policies
    return add_certificate_policies(
        builder, ca.cps_uri if ca.cps_enabled else None, ca.cps_oid, extra_policy_oids)


def short_lived_window(not_before, not_after) -> bool:
    """BR 1.6.1: notBefore through notAfter inclusive, to the second, at most 604 800 s."""
    span = not_after.replace(microsecond=0) - not_before.replace(microsecond=0)
    return span.total_seconds() + 1 <= SHORT_LIVED_MAX_SECONDS


def _durable_or_ca(extensions) -> bool:
    for ext in extensions:
        value = ext.value
        if ext.oid == ExtensionOID.BASIC_CONSTRAINTS and value.ca:
            return True
        if ext.oid == ExtensionOID.EXTENDED_KEY_USAGE and _DURABLE_SIGNATURE_EKUS.intersection(value):
            return True
        if ext.oid == ExtensionOID.KEY_USAGE and value.content_commitment:
            return True
        if ext.oid == _QC_STATEMENTS_OID:
            return True
    return False


def short_lived_unrevocable(builder: x509.CertificateBuilder, ca) -> bool:
    """Whether the leaf *builder* signs gets noRevAvail: short-lived, neither a CA nor a durable
    signature, under a CA that does not publish revocation for such leaves too."""
    # A CA in CA/Browser Forum mode keeps the pointers and never sets noRevAvail (decision D3)
    if ca is not None and (getattr(ca, 'short_lived_revocation', False) or getattr(ca, 'cabf_mode', False) is True):
        return False
    return (short_lived_window(builder._not_valid_before, builder._not_valid_after)
            and not _durable_or_ca(builder._extensions))


def _with_extensions(builder, extensions):
    rebuilt = copy.copy(builder)
    rebuilt._extensions = extensions
    return rebuilt


def apply_short_lived(builder: x509.CertificateBuilder, ca) -> x509.CertificateBuilder:
    """The builder of a leaf, made ready to sign under *ca* (a CA row, None for no exemption).

    Short-lived (``short_lived_unrevocable``): noRevAvail added last, CRL Distribution Points and
    Freshest CRL dropped, id-ad-ocsp dropped from the AIA (caIssuers kept, the AIA dropped once
    empty) (RFC 9608 §3); OCSP Must-Staple refused, no OCSP response being published for it
    (RFC 7633, decision D6). Otherwise unchanged, a noRevAvail removed."""
    extensions = list(builder._extensions)
    if not short_lived_unrevocable(builder, ca):
        if any(e.oid == NO_REV_AVAIL_OID for e in extensions):
            return _with_extensions(builder, [e for e in extensions if e.oid != NO_REV_AVAIL_OID])
        return builder
    kept = []
    for ext in extensions:
        if ext.oid in (ExtensionOID.CRL_DISTRIBUTION_POINTS, ExtensionOID.FRESHEST_CRL, NO_REV_AVAIL_OID):
            continue
        if ext.oid == ExtensionOID.TLS_FEATURE and _STAPLED.intersection(ext.value):
            raise ShortLivedMustStaple(
                'OCSP Must-Staple cannot be set on a short-lived certificate (7 days or less): '
                'no OCSP response is published for it (RFC 9608)')
        if ext.oid == ExtensionOID.AUTHORITY_INFORMATION_ACCESS:
            issuers = [d for d in ext.value if d.access_method != AuthorityInformationAccessOID.OCSP]
            if not issuers:
                continue
            ext = x509.Extension(ext.oid, ext.critical, x509.AuthorityInformationAccess(issuers))
        kept.append(ext)
    kept.append(x509.Extension(NO_REV_AVAIL_OID, False, x509.UnrecognizedExtension(NO_REV_AVAIL_OID, _NULL)))
    return _with_extensions(builder, kept)


def carries_no_rev_avail(cert: x509.Certificate) -> bool:
    """Whether *cert* says no revocation information is published for it (RFC 9608)."""
    try:
        cert.extensions.get_extension_for_oid(NO_REV_AVAIL_OID)
        return True
    except x509.ExtensionNotFound:
        return False
