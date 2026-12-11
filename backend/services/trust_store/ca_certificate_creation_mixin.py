"""
CA certificate creation mixin for TrustStoreService
"""
import ipaddress
from datetime import datetime
from typing import List, Optional, Tuple

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.backends import default_backend

from utils.datetime_utils import CERT_NOT_BEFORE_SKEW, utc_now, to_naive_utc
from utils.x509_aki import authority_key_identifier_from_issuer
from utils.ca_profile import (
    build_extended_key_usage_extension,
    build_key_usage_extension,
    default_eku_for_ca,
    default_key_usage_for_ca,
)
from .constants import hash_algorithm
from .constraints_mixin import ConstraintsMixin
from utils.key_codec import private_key_to_pem


from utils.signing_hash import signing_hash_for, rsa_padding_for


def _spki_der(key) -> bytes:
    return key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


class CACertificateCreationMixin:
    """CA X.509 certificate creation mixin"""

    @staticmethod
    def create_ca_certificate(
        subject: x509.Name,
        private_key,
        issuer: Optional[x509.Name] = None,
        issuer_private_key = None,
        issuer_cert: Optional[x509.Certificate] = None,
        validity_days: int = 825,
        digest: Optional[str] = None,
        ocsp_uri: Optional[str] = None,
        ocsp_uris: Optional[List[str]] = None,
        cdp_url: Optional[str] = None,
        cdp_urls: Optional[List[str]] = None,
        aia_ca_issuers_url: Optional[str] = None,
        aia_ca_issuers_urls: Optional[List[str]] = None,
        cps_uri: Optional[str] = None,
        cps_oid: Optional[str] = None,
        serial: Optional[int] = None,
        path_length: Optional[int] = None,
        name_constraints_permitted: Optional[List[dict]] = None,
        name_constraints_excluded: Optional[List[dict]] = None,
        policy_constraints_require: Optional[int] = None,
        policy_constraints_inhibit: Optional[int] = None,
        inhibit_any_policy: Optional[int] = None,
        sia_urls: Optional[List[str]] = None,
        key_usage: Optional[List[str]] = None,
        extended_key_usage: Optional[List[str]] = None,
        not_valid_after_max: Optional[datetime] = None,
        subject_public_key=None,
        subject_key_identifier: Optional[x509.SubjectKeyIdentifier] = None,
        copied_extensions: Optional[List[x509.Extension]] = None,
        policy_oids: Optional[List[str]] = None,
        no_expiry: bool = False,
        now: Optional[datetime] = None,
    ) -> Tuple[bytes, bytes]:
        """Create a CA certificate; *subject_public_key* certifies a key this call does not hold.
        *now*: the instant of the issuance, for a caller that reports on it after."""
        public_key = subject_public_key or private_key.public_key()
        # Normalize URL params: merge singular into list
        all_cdp_urls = cdp_urls or ([cdp_url] if cdp_url else [])
        all_ocsp_uris = ocsp_uris or ([ocsp_uri] if ocsp_uri else [])
        all_aia_issuers = aia_ca_issuers_urls or (
            [aia_ca_issuers_url] if aia_ca_issuers_url else []
        )

        # For self-signed, issuer is subject
        if issuer is None:
            issuer = subject
            issuer_private_key = private_key

        # Build certificate
        builder = x509.CertificateBuilder()
        builder = builder.subject_name(subject)
        builder = builder.issuer_name(issuer)
        builder = builder.public_key(public_key)
        builder = builder.serial_number(
            serial if serial else x509.random_serial_number()
        )
        now = now or utc_now()
        builder = builder.not_valid_before(now - CERT_NOT_BEFORE_SKEW)
        # Without expiry: 99991231235959Z (RFC 5280 §4.1.2.5), a parent ending sooner refused upstream
        from utils.validity import (NO_EXPIRY_NOT_AFTER, NO_EXPIRY_TEXT, SECONDS_PER_DAY, ValidityOutOfRange,
                                    bounded_end, is_no_expiry)
        not_after = (NO_EXPIRY_NOT_AFTER if no_expiry
                     else bounded_end(now, int(validity_days) * SECONDS_PER_DAY))
        max_end = to_naive_utc(not_valid_after_max)
        if max_end is not None and not_after > max_end:
            not_after = max_end
        # A finite duration ends before the no-expiry instant at the clock of the signature too
        if not no_expiry and is_no_expiry(not_after):
            raise ValidityOutOfRange(f'The validity must end before {NO_EXPIRY_TEXT}')
        builder = builder.not_valid_after(not_after)

        # CA extensions — BasicConstraints with configurable pathLenConstraint,
        # clamped to what the issuing CA permits (RFC 5280 §4.2.1.9). Enforced
        # here as well as in create_internal_ca so no caller of this mixin can
        # mint a child asserting a deeper (or unlimited) path than its issuer,
        # or any sub-CA at all under a pathLen-0 parent.
        if issuer_cert is not None:
            from .csr_operations_mixin import capped_path_length
            path_length = capped_path_length(path_length, issuer_cert)
        builder = builder.add_extension(
            x509.BasicConstraints(ca=True, path_length=path_length),
            critical=True,
        )

        # Root means signed by its own key: a same-name certificate under another key is not
        self_signed = issuer == subject and (issuer_cert is None or _spki_der(issuer_cert.public_key()) == _spki_der(public_key))
        is_root = self_signed
        copied = list(copied_extensions or [])
        ku_names = key_usage if key_usage is not None else default_key_usage_for_ca(is_root, public_key)
        builder = builder.add_extension(
            build_key_usage_extension(ku_names),
            critical=True,
        )

        eku_names = (
            default_eku_for_ca(is_root)
            if extended_key_usage is None
            else extended_key_usage
        )
        eku_ext = build_extended_key_usage_extension(eku_names)
        if eku_ext is not None and not any(e.oid == x509.oid.ExtensionOID.EXTENDED_KEY_USAGE for e in copied):
            builder = builder.add_extension(eku_ext, critical=False)

        # Subject Key Identifier
        builder = builder.add_extension(
            subject_key_identifier or x509.SubjectKeyIdentifier.from_public_key(public_key),
            critical=False,
        )

        # Authority Key Identifier (for intermediate CAs)
        if not self_signed:
            if issuer_cert is not None:
                aki = authority_key_identifier_from_issuer(issuer_cert)
            else:
                aki = x509.AuthorityKeyIdentifier.from_issuer_public_key(
                    issuer_private_key.public_key()
                )
            builder = builder.add_extension(aki, critical=False)

        # Authority Information Access — OCSP + caIssuers (RFC 5280 §4.2.2.1)
        aia_descriptions = []
        for uri in all_ocsp_uris:
            aia_descriptions.append(
                x509.AccessDescription(
                    x509.oid.AuthorityInformationAccessOID.OCSP,
                    x509.UniformResourceIdentifier(uri)
                )
            )
        for url in all_aia_issuers:
            aia_descriptions.append(
                x509.AccessDescription(
                    x509.oid.AuthorityInformationAccessOID.CA_ISSUERS,
                    x509.UniformResourceIdentifier(url)
                )
            )
        if aia_descriptions:
            builder = builder.add_extension(
                x509.AuthorityInformationAccess(aia_descriptions),
                critical=False,
            )

        # CRL Distribution Points
        if all_cdp_urls:
            dist_points = [
                x509.DistributionPoint(
                    full_name=[x509.UniformResourceIdentifier(url)],
                    relative_name=None,
                    crl_issuer=None,
                    reasons=None,
                )
                for url in all_cdp_urls
            ]
            builder = builder.add_extension(
                x509.CRLDistributionPoints(dist_points),
                critical=False,
            )

        # Certificate Policies / CPS; *policy_oids* without qualifier when there is no CPS URI
        if not cps_uri and policy_oids:
            builder = builder.add_extension(x509.CertificatePolicies([
                x509.PolicyInformation(x509.ObjectIdentifier(oid), None) for oid in policy_oids]), critical=False)
        if cps_uri:
            policy_oid = x509.ObjectIdentifier(cps_oid or '2.5.29.32.0')
            builder = builder.add_extension(
                x509.CertificatePolicies([
                    x509.PolicyInformation(
                        policy_identifier=policy_oid,
                        policy_qualifiers=[cps_uri]
                    )
                ]),
                critical=False,
            )

        # NameConstraints
        nc_permitted = ConstraintsMixin._build_general_subtrees(name_constraints_permitted)
        nc_excluded = ConstraintsMixin._build_general_subtrees(name_constraints_excluded)
        if nc_permitted or nc_excluded:
            builder = builder.add_extension(
                x509.NameConstraints(
                    permitted_subtrees=nc_permitted or None,
                    excluded_subtrees=nc_excluded or None,
                ),
                critical=True,
            )

        # PolicyConstraints
        if policy_constraints_require is not None or policy_constraints_inhibit is not None:
            builder = builder.add_extension(
                x509.PolicyConstraints(
                    require_explicit_policy=policy_constraints_require,
                    inhibit_policy_mapping=policy_constraints_inhibit,
                ),
                critical=True,
            )

        # InhibitAnyPolicy
        if inhibit_any_policy is not None:
            builder = builder.add_extension(
                x509.InhibitAnyPolicy(skip_certs=inhibit_any_policy),
                critical=True,
            )

        # Subject Information Access — caRepository
        if sia_urls:
            sia_descriptions = [
                x509.AccessDescription(
                    x509.oid.SubjectInformationAccessOID.CA_REPOSITORY,
                    x509.UniformResourceIdentifier(url)
                )
                for url in sia_urls
            ]
            builder = builder.add_extension(
                x509.SubjectInformationAccess(sia_descriptions),
                critical=False,
            )

        for ext in copied:
            builder = builder.add_extension(ext.value, critical=ext.critical)

        # Sign certificate
        sign_hash = signing_hash_for(issuer_private_key, hash_algorithm(digest))
        certificate = builder.sign(
            private_key=issuer_private_key,
            algorithm=sign_hash,
            backend=default_backend(),
            rsa_padding=rsa_padding_for(issuer_private_key, sign_hash),
        )

        # Serialize certificate
        cert_pem = certificate.public_bytes(serialization.Encoding.PEM)

        # Serialize private key — HSM-backed keys cannot be exported
        try:
            from services.hsm.hsm_private_key import is_hsm_private_key
        except ImportError:
            is_hsm_private_key = lambda _k: False  # noqa: E731

        if private_key is None or is_hsm_private_key(private_key):
            key_pem = None
        else:
            key_pem = private_key_to_pem(private_key)

        return cert_pem, key_pem
