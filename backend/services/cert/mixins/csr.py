"""CSR generation and signing mixin"""
import base64
import uuid
import json
import logging
from typing import Dict, List, Optional

from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization

from models import db, CA, Certificate
from models.ca import cached_scope
from services.ca.ca_signing import CAOfflineError
from services.cert.unique_subject import (SubjectTaken, audit_override, refuse_taken_subject,
                                          successor_holder)
from utils.ca_serial_counter import (
    log_commit_failure, next_ca_serial, retry_on_serial_collision,
    rollback_unless_serial_collision)
from services.file_regen_service import mirror_private_key
from services.trust_store import TrustStoreService
from utils.dn_parse import most_specific_common_name
from utils.request_names import RequestRejected
from utils.file_naming import cert_cert_path, cert_key_path, cert_csr_path, ca_cert_path, ca_key_path
from utils.signature_check import csr_signature_valid

logger = logging.getLogger(__name__)


# CSRs generated before 2.225 were described as "CSR for <CN>"
_LEGACY_CSR_DESCR_PREFIX = 'CSR for '


def settle_csr_descr(descr, cn):
    """The name a CSR record keeps once it holds a certificate.

    The certificate pickers show a record by its description, so a CSR
    described as "CSR for <CN>" appeared under that wording once signed
    (#342). Drop the prefix; fall back to the CN when nothing is left."""
    if descr and descr.startswith(_LEGACY_CSR_DESCR_PREFIX):
        descr = descr[len(_LEGACY_CSR_DESCR_PREFIX):].strip()
    return descr or cn or 'Certificate'


def _spki_der(public_key) -> bytes:
    from cryptography.hazmat.primitives import serialization
    return public_key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _csr_pem_bytes(stored: str) -> bytes:
    """A stored CSR column holds base64 PEM, or raw PEM on old records."""
    if stored.startswith('-----BEGIN'):
        return stored.encode('utf-8')
    return base64.b64decode(stored)


from security.encryption import decrypt_private_key, encrypt_private_key
from utils.key_codec import load_pem_bytes
from utils.signing_ca import chain_refusal


def _supersede_msca_requests(csr_id, username, commit):
    """Close the Microsoft CA requests a certificate from another source made moot.
    With ``commit`` the action is already stored: a failure is logged, never raised."""
    from services.msca.requests import supersede_for_csr
    if not commit:
        return supersede_for_csr(csr_id, username=username, commit=False)
    try:
        return supersede_for_csr(csr_id, username=username, commit=True)
    except Exception:
        db.session.rollback()
        logger.exception("Failed to close the Microsoft CA requests of CSR %s", csr_id)
        return 0


class RelatedSignerError(ValueError):
    """The certificate A named by ``related_to`` cannot sign a relatedCertRequest."""


def _related_signer(cert_id):
    """``(row, certificate, private key)`` of the certificate A a relatedCertRequest names."""
    row = db.session.get(Certificate, cert_id)
    if row is None or not row.crt:
        raise RelatedSignerError('Related certificate not found')
    if row.revoked:
        raise RelatedSignerError('The related certificate is revoked')
    if not row.prv:
        raise RelatedSignerError('The server does not hold the key of the related certificate')
    from utils.kept_keys import RELATED, kept_message
    kept = kept_message(row, RELATED)
    if kept:
        raise RelatedSignerError(kept)
    cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
    key = serialization.load_pem_private_key(
        load_pem_bytes(row.prv, context=f'certificate {row.id}'), password=None)
    return row, cert, key


class CSRGone(ValueError):
    """The CSR was deleted while it was being signed."""


class CSRMixin:

    @staticmethod
    def generate_csr(
        descr: str,
        dn: Dict[str, str],
        key_type: Optional[str] = None,
        digest: Optional[str] = None,
        san_dns: Optional[List[str]] = None,
        san_ip: Optional[List[str]] = None,
        san_email: Optional[List[str]] = None,
        san_uri: Optional[List[str]] = None,
        san_upn: Optional[List[str]] = None,
        username: str = 'system',
        related_to: Optional[int] = None,
    ) -> Certificate:
        """
        Generate a Certificate Signing Request

        Args:
            descr: Description
            dn: Distinguished Name
            key_type: Key type
            digest: Hash algorithm
            san_dns: DNS SANs
            san_ip: IP SANs
            san_email: Email SANs
            san_uri: URI SANs
            san_upn: UPN SANs (Microsoft User Principal Name, OID 1.3.6.1.4.1.311.20.2.3)
            username: User generating CSR
            related_to: id of a certificate A whose stored key signs an RFC 9763
                relatedCertRequest in the CSR

        Returns:
            Certificate record with CSR
        """
        # Build subject
        subject = TrustStoreService.build_subject(dn)
        related_row, related_certificate, related_key = (
            _related_signer(related_to) if related_to is not None else (None, None, None))

        # Generate CSR; the default key is the one the global policies allow
        from utils.issuance_defaults import default_issue_key_id
        csr_pem, key_pem = TrustStoreService.generate_csr(
            subject=subject,
            key_type=key_type or default_issue_key_id(),
            digest=digest,
            san_dns=san_dns,
            san_ip=san_ip,
            san_email=san_email,
            san_uri=san_uri,
            san_upn=san_upn,
            related_certificate=related_certificate,
            related_private_key=related_key,
        )

        # Parse CSR
        csr = x509.load_pem_x509_csr(csr_pem, default_backend())

        # Encrypt private key at rest if encryption is enabled.
        # Without this, generated CSR keys (and any future intermediate CA
        # promoted from this record) sit base64-only in the DB.
        from security.encryption import key_encryption

        prv_encoded = base64.b64encode(key_pem).decode('utf-8')
        if key_encryption.is_enabled:
            prv_encoded = key_encryption.encrypt(prv_encoded)

        # Create certificate record (CSR only, no cert yet)
        certificate = Certificate(
            refid=str(uuid.uuid4()),
            descr=descr,
            caref=None,  # Not signed yet
            csr=base64.b64encode(csr_pem).decode('utf-8'),
            prv=prv_encoded,
            subject=csr.subject.rfc4514_string(),
            san_dns=json.dumps(san_dns) if san_dns else None,
            san_ip=json.dumps(san_ip) if san_ip else None,
            san_email=json.dumps(san_email) if san_email else None,
            san_uri=json.dumps(san_uri) if san_uri else None,
            san_upn=json.dumps(san_upn) if san_upn else None,
            imported_from='csr_generated',
            created_by=username
        )

        db.session.add(certificate)
        # Kept beyond the row: no CA in CA/Browser Forum mode certifies this key for TLS (BR 6.1.1.3)
        from models.generated_key import remember_generated_key
        remember_generated_key(csr.public_key())
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/cert/mixins/csr.py:103: {_commit_err}", exc_info=True)
            raise

        # Audit log
        from services.audit_service import AuditService
        AuditService.log_csr('csr_generated', certificate, f'Generated CSR: {descr}')
        if related_row is not None:
            AuditService.log_certificate(
                'certificate_key_used', related_row,
                f'Private key signed the RFC 9763 relatedCertRequest of CSR #{certificate.id}',
                username=username)

        # Save files
        csr_path = cert_csr_path(certificate)
        with open(csr_path, 'wb') as f:
            f.write(csr_pem)

        mirror_private_key(
            cert_key_path(certificate),
            key_pem,
            context=f"CSR certificate {certificate.id}",
        )

        return certificate

    @staticmethod
    @cached_scope
    @retry_on_serial_collision
    def sign_csr(
        cert_id: Optional[int],
        caref: str,
        cert_type: str = 'server_cert',
        validity_days: int = 397,
        digest: str = None,
        username: str = 'system',
        extra_ekus: list = None,
        allow_sensitive_ekus: bool = False,
        template_id: int = None,
        extra_san: list = None,
        digest_explicit: bool = False,
        policy_template_id: int = None,
        notices: list = None,
        custom_extensions: list = None,
        not_before=None,
        not_after=None,
        subject_holder: str = None,
        override_unique_subject: bool = False,
        source: str = 'csr',
        subject_dns: list = None,
        validity_seconds: int = None,
        no_expiry: bool = False,
        posed_names=None,
        new_row=None,
    ) -> Certificate:
        """
        Sign a CSR with a CA

        Args:
            cert_id: Certificate ID (with CSR)
            caref: CA refid to sign with
            cert_type: Certificate type
            validity_days: Validity in days
            digest: Hash algorithm; None: the policy template's, else the CA key's
            username: User signing
            extra_ekus: Additional EKU OIDs
            template_id: Certificate template bound to the issuance context
                (an ACME profile): its KU/EKU govern the leaf and the
                certificate records the link, as on the issue form
            extra_san: x509 GeneralName entries added to the request's names
            digest_explicit: *digest* was chosen (ACME profile); otherwise it
                yields to the digests the issuance policies allow
            policy_template_id: template that scopes the policies when it is
                not bound to the issuance (Sign CSR form), else *template_id*
            notices: list that receives what was granted otherwise than asked
            custom_extensions: the request's own extensions (#437), which win
                over the template's for the same OID; the template's apply to leaves only
            not_before, not_after: dates the requester asked for (naive UTC), issued
                exactly or refused (ACME notBefore/notAfter)
            subject_holder: who the subject is certified to (ACME: 'acme:<account>')
            override_unique_subject: an operator issues although the CA's unique subject
                is taken (audited); never set by a protocol
            source: the issuance path its refusal audit names
            subject_dns: DNS names the subject requests (ACME CN), counted by the policies
            validity_seconds: the exact duration (#477), which wins over validity_days
            posed_names: ``(subject, SAN entries)`` UCM sets itself: the CSR then gives its
                public key and nothing else (ACME device attestation)
            new_row: with *cert_id* None, makes the row that holds the CSR; it is stored once
                signed only, so nothing written keeps the database during the signature

        Returns:
            Updated Certificate with signed cert (or new CA record for intermediate_ca)
        """
        # Get certificate with CSR
        certificate = new_row() if new_row is not None else db.session.get(Certificate, cert_id)
        if not certificate:
            raise ValueError("Certificate not found")

        if not certificate.csr:
            raise ValueError("Certificate has no CSR")

        if certificate.crt:
            raise ValueError("Certificate already signed")

        # Get CA
        ca = CA.query.filter_by(refid=caref).first()
        if not ca:
            raise ValueError(f"CA not found: {caref}")

        if not ca.has_private_key:
            raise ValueError("CA has no private key")

        if not ca.crt:
            raise ValueError("CA is awaiting its certificate")

        if ca.offline:
            raise ValueError("CA is offline")

        refusal = chain_refusal(ca, "CA is revoked and can no longer sign")
        if refusal:
            raise ValueError(refusal)
        # For an approval replayed too, a CA is issued in whole days
        if cert_type == 'intermediate_ca' and validity_seconds and validity_seconds % 86400:
            raise ValueError("An intermediate CA is issued for a whole number of days")

        # Load CA cert and key
        ca_cert_pem = base64.b64decode(ca.crt)
        ca_cert = x509.load_pem_x509_certificate(ca_cert_pem, default_backend())

        from services.hsm.ca_key_loader import get_ca_signing_key
        ca_private_key = get_ca_signing_key(ca)

        # Load CSR - handle both raw PEM and base64-encoded PEM
        csr_data = certificate.csr
        if csr_data.startswith('-----BEGIN'):
            csr_pem = csr_data.encode('utf-8')
        else:
            csr_pem = base64.b64decode(csr_data)

        # RFC 2986 §4.2 — validate the CSR's self-signature before signing.
        # cryptography.load_pem_x509_csr does NOT verify the signature, so a
        # tampered/forged CSR (POP failure) would otherwise be silently signed.
        try:
            csr_obj = x509.load_pem_x509_csr(csr_pem, default_backend())
            from utils.key_type import unsignable_csr_key
            unsignable = unsignable_csr_key(csr_obj)
            if unsignable:
                raise RequestRejected(f"CSR public key rejected: {unsignable}")
            if not csr_signature_valid(csr_obj):
                from utils.csr_diagnostics import weak_csr_hash_error
                raise RequestRejected(weak_csr_hash_error(csr_obj)
                                      or "CSR signature is invalid (proof-of-possession failed)")
        except ValueError:
            raise
        except Exception as e:
            raise ValueError(f"Failed to verify CSR signature: {e}")

        if cert_type == 'intermediate_ca' and ca.cabf_mode:
            # BR 1.1: refused before the signature as POST /cas refuses a TLS subordinate it cannot publish
            from services.cabf import activation as cabf_activation
            try:
                csr_ekus = [o.dotted_string for o in
                            csr_obj.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value]
            except x509.ExtensionNotFound:
                csr_ekus = []
            cabf_activation.refuse_unpublished_subordinate(ca, csr_ekus + list(extra_ekus or ()))

        # RFC 9763: A is found before signing; linking refuses only an A renewed since
        from services.cert.related_pair import link_issued, named_by, record_request_key, requested_by_csr
        related_a = None if posed_names is not None else requested_by_csr(
            csr_obj.public_bytes(serialization.Encoding.DER))

        # Sign CSR
        cdp_urls = [url.replace('{ca_refid}', ca.url_ref) for url in ca.get_cdp_urls()] if ca.cdp_enabled else None
        ocsp_urls = ca.get_ocsp_urls() if ca.ocsp_enabled else None
        aia_ca_issuers_urls = [url.replace('{ca_refid}', ca.url_ref) for url in ca.get_aia_urls()] if ca.aia_ca_issuers_enabled else None
        cps_uri = ca.cps_uri if ca.cps_enabled and ca.cps_uri else None
        cps_oid = ca.cps_oid if cps_uri else None

        # A template bound to the issuance context (ACME profile, #327
        # follow-up). A template deleted after being bound must not break
        # issuance: it is simply not applied, like a removed ACME profile.
        template = None
        template_ext = None
        if template_id:
            from models.certificate_template import CertificateTemplate
            from services.template_service import template_extensions
            template = db.session.get(CertificateTemplate, template_id)
            if template is None:
                logger.warning(
                    "sign_csr: template %s no longer exists, signing without it",
                    template_id,
                )
            else:
                template_ext = template_extensions(template)
        # The template that scopes the policies also binds the SAN types (Sign CSR form)
        san_template = template
        if san_template is None and policy_template_id:
            from models.certificate_template import CertificateTemplate
            san_template = db.session.get(CertificateTemplate, policy_template_id)
        if digest is None and template is None:
            # The Sign CSR form's template (issuance_defaults.template_digest)
            from utils.issuance_defaults import template_digest
            digest = template_digest(san_template, ca_private_key)
        from utils.custom_extensions import issuance_custom_extensions
        custom_ext = issuance_custom_extensions(
            san_template if cert_type != 'intermediate_ca' else None, custom_extensions)

        # A CSR whose key UCM generated: a CA in CA/Browser Forum mode refuses it for TLS (BR 6.1.1.3)
        from services.cabf import ucm_generated_keys
        with ucm_generated_keys(*((csr_obj.public_key(),) if certificate.imported_from == 'csr_generated' else ())):
            cert_pem = TrustStoreService.sign_csr(
                csr_pem=csr_pem,
                ca_cert=ca_cert,
                ca_private_key=ca_private_key,
                validity_days=validity_days,
                validity_seconds=validity_seconds,
                digest=digest,
                cert_type=cert_type,
                cdp_urls=cdp_urls,
                ocsp_urls=ocsp_urls,
                aia_ca_issuers_urls=aia_ca_issuers_urls,
                cps_uri=cps_uri,
                cps_oid=cps_oid,
                ocsp_must_staple=getattr(certificate, 'ocsp_must_staple', False) or False,
                extra_ekus=extra_ekus,
                allow_sensitive_ekus=allow_sensitive_ekus,
                template_ext=template_ext,
                san_template=san_template,
                qualification_template=san_template,
                custom_extensions=custom_ext,
                extra_san=extra_san,
                policy_scope={
                    'ca_id': ca.id,
                    'template_id': policy_template_id if policy_template_id is not None else template_id,
                    'digest_explicit': digest_explicit,
                    'subject_dns': list(subject_dns or ()),
                },
                notices=notices,
                not_before=not_before,
                not_after=not_after,
                no_expiry=no_expiry,
                key_only=posed_names is not None,
                override_subject=posed_names[0] if posed_names is not None else None,
                override_san=list(posed_names[1]) if posed_names is not None else None,
                # Without the lock, before the CT logs see a pre-certificate; checked again under it
                before_publication=None if override_unique_subject else (lambda leaf: refuse_taken_subject(
                    ca, leaf, own=[certificate], renews=[named_by(leaf, related_a)],
                    holder=subject_holder, source=source, requester=username, locked=False)),
            )

        # Parse signed certificate
        cert = x509.load_pem_x509_certificate(cert_pem, default_backend())

        # Extract subject and SANs
        subject_str = cert.subject.rfc4514_string() if cert.subject else None

        cn_value = most_specific_common_name(cert.subject)

        # Extract SANs
        san_dns_list = []
        san_ip_list = []
        san_email_list = []
        try:
            san_ext = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
            for name in san_ext.value:
                if isinstance(name, x509.DNSName):
                    san_dns_list.append(name.value)
                elif isinstance(name, x509.IPAddress):
                    san_ip_list.append(str(name.value))
                elif isinstance(name, x509.RFC822Name):
                    san_email_list.append(name.value)
        except x509.ExtensionNotFound:
            pass

        # Fallback: use first SAN DNS as CN for sorting if no CN in subject
        if not cn_value and san_dns_list:
            cn_value = san_dns_list[0]
        if not cn_value and certificate.descr:
            cn_value = certificate.descr

        if new_row is not None:
            db.session.add(certificate)
            db.session.flush()
            cert_id = certificate.id
        # Only the request that still sees the row unsigned may store the
        # certificate: two workers signing the same CSR would otherwise both
        # issue, the second overwriting the first's certificate
        claimed = db.session.query(Certificate).filter(
            Certificate.id == certificate.id,
            (Certificate.crt.is_(None)) | (Certificate.crt == ''),
        ).update({Certificate.crt: base64.b64encode(cert_pem).decode('utf-8')},
                 synchronize_session=False)
        if claimed != 1:
            db.session.rollback()
            if db.session.query(Certificate.id).filter(Certificate.id == cert_id).first() is None:
                raise CSRGone('The CSR was deleted meanwhile')
            raise ValueError('CSR was signed by another request')
        certificate.caref = caref
        certificate.crt = base64.b64encode(cert_pem).decode('utf-8')
        certificate.cert_type = cert_type
        certificate.descr = settle_csr_descr(certificate.descr, cn_value)
        certificate.subject = subject_str if subject_str else None
        certificate.subject_cn = cn_value
        certificate.issuer = cert.issuer.rfc4514_string()
        certificate.serial_number = str(cert.serial_number)
        certificate.valid_from = cert.not_valid_before
        certificate.valid_to = cert.not_valid_after
        if subject_holder:
            certificate.subject_holder = subject_holder

        # Keep the template link and record the divergences from its
        # defaults (#258), as the issue form and approval paths do. The key
        # is the requester's own, so it diverges whenever it is not the
        # template's declared type.
        if template is not None:
            from services.policy_service import key_label_for_public_key
            from services.template_service import compute_template_overrides
            certificate.template_id = template.id
            certificate.template_overrides = compute_template_overrides(
                template,
                key_type=key_label_for_public_key(csr_obj.public_key()),
                validity_days=validity_days, validity_seconds=validity_seconds,
                # A CA key that fixes its own hash ignored the digest
                digest=digest if cert.signature_hash_algorithm is not None else None,
            )

        # RFC 9763: the A the request named and the certificate now names, refused if renewed since
        try:
            a_row = link_issued(certificate, cert, related_a)
        except Exception:
            db.session.rollback()
            raise
        # A verified relatedCertRequest proves A's key: B is A's entity (RFC 9763 pair)
        if a_row is not None:
            certificate.subject_holder = successor_holder(subject_holder, [a_row])

        # Store SANs
        if san_dns_list:
            certificate.san_dns = json.dumps(san_dns_list)
        if san_ip_list:
            certificate.san_ip = json.dumps(san_ip_list)
        if san_email_list:
            certificate.san_email = json.dumps(san_email_list)

        # If signing as intermediate CA, create a CA record
        new_ca = None
        if cert_type == 'intermediate_ca':
            # Get private key from the CSR certificate record (if it was generated in UCM)
            prv = certificate.prv if certificate.prv else None

            # Extract SKI from signed cert
            ski_hex = None
            try:
                ski_ext = cert.extensions.get_extension_for_oid(x509.oid.ExtensionOID.SUBJECT_KEY_IDENTIFIER)
                ski_hex = ski_ext.value.digest.hex(':').upper()
            except x509.ExtensionNotFound:
                pass

            # Extract pathLength from BasicConstraints
            path_length = None
            try:
                bc_ext = cert.extensions.get_extension_for_oid(x509.oid.ExtensionOID.BASIC_CONSTRAINTS)
                path_length = bc_ext.value.path_length
            except x509.ExtensionNotFound:
                pass

            new_ca = CA(
                refid=str(uuid.uuid4()),
                descr=certificate.descr or cn_value or 'Intermediate CA',
                crt=base64.b64encode(cert_pem).decode('utf-8'),
                prv=prv,
                serial=0,
                caref=caref,
                subject=subject_str,
                issuer=cert.issuer.rfc4514_string(),
                serial_number=str(cert.serial_number),
                ski=ski_hex,
                valid_from=cert.not_valid_before,
                valid_to=cert.not_valid_after,
                path_length=path_length,
                imported_from='csr_signed',
                created_by=username,
            )
            db.session.add(new_ca)
            # BR 1.1: a TLS subordinate of a CA in the mode is in it, published as a creation is
            from services.cabf import activation as cabf_activation
            try:
                cabf_activation.flow_down(ca, new_ca, cert)
            except Exception:
                db.session.rollback()
                raise

            # Remove the certificate record — it's now a CA
            db.session.delete(certificate)

        try:
            # RFC 9763: the request binds to this key B in the commit that stores B
            record_request_key(csr_obj.public_bytes(serialization.Encoding.DER), related_a)
            # Every row written (A's link included) is locked before the CA row, last
            db.session.flush()
            next_ca_serial(ca)
            overridden = None
            if new_ca is None:  # a CA certificate is out of the subject rule's scope
                overridden = refuse_taken_subject(
                    ca, cert, own=[certificate], renews=[a_row], holder=subject_holder,
                    override=override_unique_subject, source=source,
                    requester=username)
            db.session.commit()
        except SubjectTaken:
            raise
        except CAOfflineError as e:
            db.session.rollback()
            logger.warning(f"Signed CSR {cert_id} not stored: {e}")
            raise
        except Exception as _commit_err:
            rollback_unless_serial_collision(_commit_err)
            log_commit_failure(logger, "Storing the signed CSR failed", _commit_err)
            raise
        if overridden is not None:
            audit_override(ca, certificate, overridden, username)

        # A request queued for approval and then signed directly is closed
        # as approved by the signer (no other approver could do more)
        from services.approval_gate import resolve_moot_requests
        resolve_moot_requests('csr', 'csr_id', cert_id, outcome='approved', username=username,
                              certificate_id=None if new_ca else certificate.id,
                              reason='Signed directly')
        _supersede_msca_requests(cert_id, username, commit=True)
        # Audit log with centralized service
        from services.audit_service import AuditService
        if new_ca:
            AuditService.log_ca('ca_created', new_ca, f'Intermediate CA created from signed CSR: {new_ca.descr}, '
                                f'CA: {ca.id} ({ca.descr}), serial: {new_ca.serial_number}')
            # Save CA cert file
            ca_path = ca_cert_path(new_ca)
            with open(ca_path, 'wb') as f:
                f.write(cert_pem)
            if new_ca.prv:
                key_data = load_pem_bytes(new_ca.prv, context=f"CA {new_ca.id}")
                mirror_private_key(
                    ca_key_path(new_ca), key_data, context=f"CA {new_ca.id}"
                )
            from services.webhook_service import emit_ca_created
            emit_ca_created(new_ca.to_dict(), actor=username)
            return new_ca
        else:
            AuditService.log_certificate('csr_signed', certificate, f'Signed CSR: {certificate.descr}, '
                                         f'CA: {ca.id}, serial: {certificate.serial_number}')
            # Save signed certificate
            cert_path = cert_cert_path(certificate)
            with open(cert_path, 'wb') as f:
                f.write(cert_pem)
            from services.webhook_service import emit_cert_issued
            emit_cert_issued(certificate.to_dict(), ca_refid=certificate.caref)
            return certificate

    @staticmethod
    def complete_external_csr(
        certificate: Certificate,
        cert: x509.Certificate,
        cert_pem: bytes,
        caref: Optional[str] = None,
        descr: Optional[str] = None,
        key_pem: Optional[bytes] = None,
        username: str = 'system',
        commit: bool = True,
    ) -> Certificate:
        """Attach a certificate issued elsewhere to the pending CSR it answers.

        A CSR generated here and signed by an external CA came back as a
        separate, keyless record when the certificate was imported, since
        nothing tied the two together (#341). The certificate's public key
        must be the CSR's; the record then holds the certificate and keeps
        its private key, so the certificate exports with it. A key that
        arrives with the certificate is kept only when the record has none.

        Raises ValueError when the record is not a pending CSR or the keys
        differ. With commit=False the caller owns the transaction (smart
        import commits once for the whole bundle).
        """
        if not certificate.csr or certificate.crt:
            raise ValueError("Not a pending CSR")

        csr_obj = x509.load_pem_x509_csr(_csr_pem_bytes(certificate.csr), default_backend())
        if _spki_der(csr_obj.public_key()) != _spki_der(cert.public_key()):
            raise ValueError("Certificate public key does not match the CSR")

        cn_value = most_specific_common_name(cert.subject)

        san_dns_list, san_ip_list, san_email_list, san_uri_list = [], [], [], []
        try:
            san_ext = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
            for name in san_ext.value:
                if isinstance(name, x509.DNSName):
                    san_dns_list.append(name.value)
                elif isinstance(name, x509.IPAddress):
                    san_ip_list.append(str(name.value))
                elif isinstance(name, x509.RFC822Name):
                    san_email_list.append(name.value)
                elif isinstance(name, x509.UniformResourceIdentifier):
                    san_uri_list.append(name.value)
        except x509.ExtensionNotFound:
            pass
        if not cn_value and san_dns_list:
            cn_value = san_dns_list[0]

        ski_hex = aki_hex = None
        try:
            ski_hex = cert.extensions.get_extension_for_class(
                x509.SubjectKeyIdentifier).value.key_identifier.hex(':').upper()
        except x509.ExtensionNotFound:
            pass
        try:
            aki = cert.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier).value
            if aki.key_identifier:
                aki_hex = aki.key_identifier.hex(':').upper()
        except x509.ExtensionNotFound:
            pass

        # Only the request that still sees the row unsigned may store the
        # certificate: two workers signing the same CSR would otherwise both
        # issue, the second overwriting the first's certificate
        claimed = db.session.query(Certificate).filter(
            Certificate.id == certificate.id,
            (Certificate.crt.is_(None)) | (Certificate.crt == ''),
        ).update({Certificate.crt: base64.b64encode(cert_pem).decode('utf-8')},
                 synchronize_session=False)
        if claimed != 1:
            db.session.rollback()
            raise ValueError('CSR was signed by another request')
        certificate.crt = base64.b64encode(cert_pem).decode('utf-8')
        certificate.caref = caref
        from services.cert.issued_lookup import apply_persisted_revocation
        apply_persisted_revocation(certificate)
        certificate.descr = descr or settle_csr_descr(certificate.descr, cn_value)
        certificate.subject = cert.subject.rfc4514_string() or None
        certificate.subject_cn = cn_value or certificate.descr
        certificate.issuer = cert.issuer.rfc4514_string()
        certificate.serial_number = str(cert.serial_number)
        certificate.aki = aki_hex
        certificate.ski = ski_hex
        certificate.valid_from = cert.not_valid_before_utc.replace(tzinfo=None)
        certificate.valid_to = cert.not_valid_after_utc.replace(tzinfo=None)
        certificate.san_dns = json.dumps(san_dns_list) if san_dns_list else None
        certificate.san_ip = json.dumps(san_ip_list) if san_ip_list else None
        certificate.san_email = json.dumps(san_email_list) if san_email_list else None
        certificate.san_uri = json.dumps(san_uri_list) if san_uri_list else None
        certificate.source = 'import'
        if key_pem and not certificate.prv:
            certificate.prv = encrypt_private_key(base64.b64encode(key_pem).decode('utf-8'))
            mirror_private_key(
                cert_key_path(certificate), key_pem,
                context=f"CSR certificate {certificate.id}",
            )

        if commit:
            try:
                db.session.commit()
            except Exception as _commit_err:
                db.session.rollback()
                logger.error(
                    f"Commit failed completing CSR {certificate.id}: {_commit_err}",
                    exc_info=True,
                )
                raise

        # A request queued for approval and answered by a certificate issued
        # elsewhere is closed as approved by the import
        from services.approval_gate import resolve_moot_requests
        resolve_moot_requests('csr', 'csr_id', certificate.id, outcome='approved', username=username,
                              certificate_id=certificate.id, reason='Certificate imported', commit=commit)
        _supersede_msca_requests(certificate.id, username, commit=commit)

        with open(cert_cert_path(certificate), 'wb') as f:
            f.write(cert_pem)

        if commit:
            # Only when this function owns the transaction. `log_certificate`
            # commits the session it is given, so called on the `commit=False`
            # path it committed the caller's whole bundle -- which is exactly
            # what that path exists not to do -- and rolled all of it back
            # when its own entry could not be written. The bundle importer
            # stages its audit rows instead, so they ride its own commit.
            from services.audit_service import AuditService
            AuditService.log_certificate(
                'certificate_imported', certificate,
                f'Certificate issued externally attached to its pending CSR '
                f'(private key {"kept" if certificate.prv else "absent"})',
                username=username,
            )
            # The Smart Import (commit=False) fires it after its own commit
            from services.webhook_service import emit_cert_imported
            emit_cert_imported(certificate.to_dict(), ca_refid=certificate.caref, actor=username)
        return certificate
