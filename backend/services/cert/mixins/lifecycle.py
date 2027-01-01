"""Certificate lifecycle mixin — create, revoke, delete, list, get"""
import base64
import uuid
import json
import logging
from datetime import timedelta
from types import SimpleNamespace
from typing import Dict, List, Optional

from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization

from models import db, CA, CertificateTemplate, Certificate, SystemConfig
from models.ca import cached_scope
from services.cert.unique_subject import SubjectTaken, refuse_taken_subject
from utils.ca_serial_counter import (
    log_commit_failure, next_ca_serial, retry_on_serial_collision,
    rollback_unless_serial_collision)
from models.compromised_key import remember_if_compromised
from utils.signing_ca import chain_refusal
from utils.validity import DEFAULT_CERTIFICATE_VALIDITY_DAYS, SECONDS_PER_DAY, stored_validity
from utils.key_type import issue_key_type_from_template
from services.file_regen_service import mirror_private_key
from services.ocsp_service import OCSPService
from services.trust_store import TrustStoreService
from utils.ct_client import embed_scts_in_certificate
from utils.file_naming import cert_cert_path, cert_key_path, cert_csr_path, cleanup_old_files
from utils.datetime_utils import utc_now, to_naive_utc
from utils.issuance_defaults import default_issue_key_id, template_digest
from utils.spki_digest import certificate_key_sha256
from utils.serial_format import canonical_serial
from utils.revocation_reasons import HOLD_REASONS, revocable
from utils.db_transaction import deadlock_savepoint, is_deadlock
from services.cert.issued_lookup import effective_revocation, record_reason_replaceable

logger = logging.getLogger(__name__)

from security.encryption import decrypt_private_key, encrypt_private_key

_REVOCATION_FIELDS = ('revoked', 'revoked_at', 'revoke_reason', 'invalidity_at')


class _AlreadyRevoked(ValueError):
    """The refusal met under the lock: answered to the caller, not an error to log."""


class NotDue(_AlreadyRevoked):
    """A planned revocation cancelled, or carried out by another node, meanwhile."""


def _request_user_id(username):
    """Id of the request's user when it is the one named, else None."""
    from flask import g, has_request_context
    user = getattr(g, 'current_user', None) if has_request_context() else None
    if user is not None and getattr(user, 'username', None) == username:
        return getattr(user, 'id', None)
    return None


def _audit_actor(username):
    """None inside an operator's request (the ledger names that operator), else ``username``."""
    from flask import g, has_request_context
    if has_request_context() and getattr(g, 'current_user', None):
        return None
    return username


def _restore_revocation_state(cert_id, previous):
    """Write back the revocation columns as they were before a failed commit."""
    try:
        certificate = db.session.get(Certificate, cert_id)
        if certificate is None:
            return
        for field, value in previous.items():
            setattr(certificate, field, value)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error(f"Certificate {cert_id}: previous revocation state not restored: {e}")


REVOKED_THEN_DELETED = ('Certificate {id} was revoked, then deleted: automatic renewal is off. '
                        'Turn it back on to obtain a new certificate for these names.')


def _propagate_to_acme_ca(partner, reason):
    """The related member obtained over ACME is revoked at its CA too; ``(outcome, detail)``
    of :func:`propagate_acme_revocation`, logged when the CA was not told."""
    from services.acme.upstream_revocation import (
        HOLD, NOT_ACME, REVOKED, local_only_message, propagate_acme_revocation)
    outcome, detail = propagate_acme_revocation(partner, reason)
    # A hold is never sent: nothing to warn about
    if outcome not in (NOT_ACME, REVOKED, HOLD):
        logger.warning("Related certificate %s: %s", partner.id, local_only_message(outcome, detail))
    return outcome, detail


class LifecycleMixin:

    @staticmethod
    @cached_scope
    @retry_on_serial_collision
    def create_certificate(
        descr: str,
        caref: str,
        dn: Dict[str, str],
        cert_type: str = 'server_cert',
        key_type: Optional[str] = None,
        validity_days: Optional[int] = None,
        digest: Optional[str] = None,
        san_dns: Optional[List[str]] = None,
        san_ip: Optional[List[str]] = None,
        san_uri: Optional[List[str]] = None,
        san_email: Optional[List[str]] = None,
        ocsp_uri: Optional[str] = None,
        private_key_location: str = 'stored',
        template_id: Optional[int] = None,
        username: str = 'system',
        ocsp_must_staple: bool = False,
        subject_holder: Optional[str] = None,
        validity_seconds: Optional[int] = None,
        notices: Optional[list] = None,
    ) -> Certificate:
        """
        Create a certificate signed by a CA

        Args:
            descr: Description
            caref: CA refid
            dn: Distinguished Name
            cert_type: usr_cert, server_cert, combined_server_client, ca_cert
            key_type: Key type
            validity_days: Validity in days
            digest: Hash algorithm
            san_dns: DNS SANs
            san_ip: IP SANs
            san_uri: URI SANs
            san_email: Email SANs
            ocsp_uri: OCSP responder URI
            private_key_location: 'stored' or 'download_only'
            template_id: Certificate template ID (optional)
            username: User creating certificate
            ocsp_must_staple: Enable OCSP Must-Staple extension
            subject_holder: who the subject is certified to (mTLS: 'user:<id>')
            validity_seconds: the exact duration (#477), which wins over validity_days
            notices: list that receives what was granted otherwise than asked

        Returns:
            Certificate model instance
        """
        # Apply template if provided.
        #
        # These three used to default to a real value and then treat that
        # value as "the caller said nothing" -- `validity_days != 397`,
        # `key_type != '2048'`, `digest != 'sha256'`. So asking for exactly
        # the published TLS maximum, or for RSA-2048, or for SHA-256, was
        # indistinguishable from asking for nothing and was silently
        # replaced by the template's value. `None` is the only thing that
        # can mean "nothing said" without also being an answer.
        template = None
        if template_id:
            template = db.session.get(CertificateTemplate, template_id)
            if template:
                if key_type is None:
                    key_type = (issue_key_type_from_template(template.key_type)
                                or key_type)
                if validity_days is None and validity_seconds is None:
                    from utils.no_expiry import protocol_seconds  # never without expiry here (#497)
                    validity_seconds = protocol_seconds(template)
                from services.template_service import bucket_san_refusal
                san_refusal = bucket_san_refusal(template, {
                    'san_dns': san_dns, 'san_ip': san_ip, 'san_uri': san_uri, 'san_email': san_email})
                if san_refusal:
                    from services.policy_service import PolicyViolation
                    raise PolicyViolation(san_refusal)

        if key_type is None:
            ca_row = CA.query.filter_by(refid=caref).first()
            key_type = default_issue_key_id(ca_row.id if ca_row else None, template_id=template.id if template else None)
        if validity_seconds is None:
            validity_seconds = int(validity_days or DEFAULT_CERTIFICATE_VALIDITY_DAYS) * SECONDS_PER_DAY
        # A digest asked for is checked; the template's (floored at the CA key's) and the default yield
        digest_explicit = digest is not None
        if digest is None:
            # Only the divergence check reads it: signing takes the template's, floored at the CA key's
            digest = template.digest if template is not None else None

        # Record divergences from the template on the final effective values
        # (#258) — inherited-as-default values compare equal and are not
        # flagged; an explicit override is.
        from services.template_service import compute_template_overrides
        template_overrides = compute_template_overrides(
            template, key_type=key_type, validity_seconds=validity_seconds, digest=digest)

        # Validate SAN emails if provided
        if san_email:
            from services.cert.mixins.inspection import InspectionMixin
            invalid_emails = [email for email in san_email if not InspectionMixin.validate_email(email)]
            if invalid_emails:
                raise ValueError(f"Invalid email address(es) in SAN: {', '.join(invalid_emails)}")

        # Get CA
        ca = CA.query.filter_by(refid=caref).first()
        if not ca:
            raise ValueError(f"CA not found: {caref}")

        if not ca.has_private_key:
            raise ValueError("CA has no private key - cannot sign certificates")

        if not ca.crt:
            raise ValueError("CA is awaiting its certificate - cannot sign certificates")
        if ca.offline:
            raise ValueError("CA is offline; restore it before issuing")
        refusal = chain_refusal(ca, "CA is revoked and can no longer sign")
        if refusal:
            raise ValueError(refusal)

        # Load CA certificate
        ca_cert_pem = base64.b64decode(ca.crt)
        ca_cert = x509.load_pem_x509_certificate(ca_cert_pem, default_backend())
        from utils.ca_signing_window import check_issuer_window
        check_issuer_window(ca_cert)

        # Load CA signing key (local or HSM-backed)
        from services.hsm.ca_key_loader import get_ca_signing_key
        from fips_mode import FipsRestricted
        try:
            ca_private_key = get_ca_signing_key(ca)
        except FipsRestricted:
            raise
        except Exception as e:
            raise ValueError(f"Failed to load CA signing key: {e}")

        # Issuance policies (#397): key type and signature hash
        from services.policy_service import PolicyEvaluationService, PolicyViolation
        from services.template_service import _normalize_key_type_label
        # The policies' validity cap binds this path too: the capped duration is the one issued
        capped = {}
        sign_hash, violations = PolicyEvaluationService.checked_signing_hash(
            PolicyEvaluationService.applicable_policies(
                ca.id, template_id, (dn or {}).get('CN'), san_dns),
            ca_private_key,
            digest if digest_explicit else template_digest(template, ca_private_key),
            explicit=digest_explicit,
            context={'operation': 'issuance', 'subject': (dn or {}).get('CN'), 'ca_id': ca.id},
            key_type=_normalize_key_type_label(key_type) or key_type, validity_seconds=validity_seconds,
            capped=capped)
        if violations:
            raise PolicyViolation('Policy violation: ' + '; '.join(violations))
        if capped.get('policy') and capped['validity'] < validity_seconds:
            from utils import notices as notices_mod
            if notices is not None:
                notices.append(notices_mod.duration_shortened(
                    validity_seconds, capped['validity'],
                    notices_mod.policy_duration_reason(capped['policy'], capped['validity'])))
            validity_seconds = capped['validity']
        if sign_hash is not None:
            digest = sign_hash.name
        elif template_overrides:
            # A CA key that fixes its own hash ignored the digest: nothing diverged there
            template_overrides = compute_template_overrides(
                template, key_type=key_type, validity_seconds=validity_seconds)

        # Build subject
        subject = TrustStoreService.build_subject(dn)

        # Prepare CDP URLs if CA has it enabled
        cdp_urls = None
        if ca.cdp_enabled:
            cdp_urls = [url.replace('{ca_refid}', ca.url_ref) for url in ca.get_cdp_urls()]
            if not cdp_urls:
                cdp_urls = None

        # Prepare OCSP URLs if CA has it enabled
        ocsp_urls = None
        if ca.ocsp_enabled:
            ocsp_urls = ca.get_ocsp_urls()
            if not ocsp_urls:
                ocsp_urls = None

        # Prepare AIA CA Issuers URLs if CA has it enabled
        aia_ca_issuers_urls = None
        if ca.aia_ca_issuers_enabled:
            aia_ca_issuers_urls = [url.replace('{ca_refid}', ca.url_ref) for url in ca.get_aia_urls()]
            if not aia_ca_issuers_urls:
                aia_ca_issuers_urls = None

        # CPS
        cps_uri = ca.cps_uri if ca.cps_enabled and ca.cps_uri else None
        cps_oid = ca.cps_oid if cps_uri else None

        # The leaf's expiry is clamped to the CA's own by
        # TrustStoreService.create_certificate (to the instant, not the day)

        # Create certificate
        cert_pem, key_pem = TrustStoreService.create_certificate(
            subject=subject,
            ca_cert=ca_cert,
            ca_private_key=ca_private_key,
            cert_type=cert_type,
            validity_seconds=validity_seconds,
            digest=digest,
            key_type=key_type,
            san_dns=san_dns,
            san_ip=san_ip,
            san_uri=san_uri,
            san_email=san_email,
            ocsp_uris=ocsp_urls,
            cdp_urls=cdp_urls,
            aia_ca_issuers_urls=aia_ca_issuers_urls,
            cps_uri=cps_uri,
            cps_oid=cps_oid,
            ocsp_must_staple=ocsp_must_staple,
            issuer_ca=ca,
        )

        # Parse certificate
        cert = x509.load_pem_x509_certificate(cert_pem, default_backend())

        # RFC 6962 pre-certificate flow. The first signature above is an
        # internal template: when enabled it is replaced by a CA-signed
        # pre-certificate for CT submission, then by the final SCT-bearing
        # certificate before anything is persisted or returned.
        # Refused before the CT logs see a pre-certificate, and again under the CA row lock
        refuse_taken_subject(ca, cert, holder=subject_holder, source='mtls', requester=username,
                             locked=False)
        from utils.ct_client import apply_ct_policy
        signed_cert, embedded_scts = apply_ct_policy(cert, ca_cert, ca_private_key)
        if signed_cert is not cert:
            cert = signed_cert
            cert_pem = cert.public_bytes(serialization.Encoding.PEM)

        # Increment CA serial
        next_ca_serial(ca)

        # Encrypt private key if encryption is enabled and key is stored
        prv_encoded = None
        if private_key_location == 'stored':
            prv_encoded = base64.b64encode(key_pem).decode('utf-8')
            prv_encoded = encrypt_private_key(prv_encoded)

        # Create certificate record
        certificate = Certificate(
            refid=str(uuid.uuid4()),
            descr=descr,
            caref=caref,
            crt=base64.b64encode(cert_pem).decode('utf-8'),
            prv=prv_encoded,
            cert_type=cert_type,
            subject=cert.subject.rfc4514_string(),
            issuer=cert.issuer.rfc4514_string(),
            serial_number=str(cert.serial_number),
            valid_from=cert.not_valid_before_utc,
            valid_to=cert.not_valid_after_utc,
            # SANs
            san_dns=json.dumps(san_dns) if san_dns else None,
            san_ip=json.dumps(san_ip) if san_ip else None,
            san_email=json.dumps(san_email) if san_email else None,
            san_uri=json.dumps(san_uri) if san_uri else None,
            # OCSP and key location
            ocsp_uri=ocsp_uri,
            ocsp_must_staple=ocsp_must_staple,
            private_key_location=private_key_location,
            # Template reference
            template_id=template_id,
            template_overrides=template_overrides,
            # Other fields
            revoked=False,
            imported_from='generated',
            created_by=username,
            subject_holder=subject_holder,
        )

        db.session.add(certificate)
        try:
            # The CA row was locked by next_ca_serial above; the pre-certificate is never stored
            refuse_taken_subject(ca, cert, own=[certificate], holder=subject_holder,
                                 source='mtls', requester=username)
            db.session.commit()
        except SubjectTaken:
            raise
        except Exception as _commit_err:
            rollback_unless_serial_collision(_commit_err)
            log_commit_failure(logger, "Certificate creation not committed", _commit_err)
            raise

        # Audit log
        from services.audit_service import AuditService
        AuditService.log_certificate('cert_created', certificate, f'Created certificate: {descr}')

        # Persist the SCTs that apply_ct_policy embedded or submitted.
        try:
            scts_to_store = embedded_scts
            if scts_to_store:
                config = SystemConfig(
                    key=f'cert_scts_{certificate.id}',
                    value=json.dumps(scts_to_store),
                )
                db.session.add(config)
                try:
                    db.session.commit()
                except Exception as e:
                    db.session.rollback()
                    logger.warning(
                        f"Failed to store SCT metadata for cert "
                        f"{certificate.id}: {e}"
                    )
                else:
                    logger.info(
                        f"Certificate {certificate.id} recorded "
                        f"{len(scts_to_store)} SCT(s)"
                    )
        except Exception as e:
            logger.warning(f"CT metadata handling failed for cert {certificate.id}: {e}")

        # Save files
        cert_path = cert_cert_path(certificate)
        with open(cert_path, 'wb') as f:
            f.write(cert_pem)

        mirror_private_key(
            cert_key_path(certificate),
            key_pem,
            context=f"certificate {certificate.id}",
        )

        from services.webhook_service import emit_cert_issued
        emit_cert_issued(certificate.to_dict(), ca_refid=certificate.caref, actor=username)

        return certificate

    @staticmethod
    def revoke_certificate(
        cert_id: int,
        reason: str = 'unspecified',
        username: str = 'system',
        invalidity_at=None,
        revoke_related: bool = True,
        related_acme: Optional[list] = None,
        close_revocation_requests: bool = True,
        revoke_previous: bool = True,
        due=None,
        publish_crl: bool = True,
        previous_outcome: Optional[list] = None,
    ) -> Certificate:
        """
        Revoke a certificate, and the other member of its related pair unless
        *revoke_related* is False

        Args:
            cert_id: Certificate ID
            reason: Revocation reason
            username: User revoking
            invalidity_at: Optional RFC 5280 §5.3.2 invalidityDate (datetime)
            related_acme: When given, receives ``(partner_id, outcome, detail)`` of the
                related member's propagation to its ACME CA
            close_revocation_requests: False leaves its pending revocation requests open, for a
                caller that deletes the certificate and closes them then (#490)
            revoke_previous: Also revoke the earlier certificates of the record still valid, and those
                of the related member revoked with it
            due: Asked of the row under its lock; :class:`NotDue` when it answers False
            publish_crl: False for a batch that publishes one CRL per CA at its end
            previous_outcome: When given, receives what became of each earlier certificate
                (``revoke_earlier``)

        Returns:
            Updated certificate
        """
        from models import RevokedSerial
        from models.revoked_serial import NO_KNOWN_EXPIRY
        from services.approval_gate import close_answered_revocations, resolve_moot_requests, request_snapshots

        certificate = db.session.get(Certificate, cert_id)
        if not certificate:
            raise ValueError("Certificate not found")
        if not revocable(certificate, reason):
            raise (NotDue if due is not None else ValueError)("Certificate already revoked")

        ca = CA.query.filter_by(refid=certificate.caref).first() if certificate.caref else None
        # BR 7.2.2: a CA in CA/Browser Forum mode neither suspends nor revokes outside its table
        from services.cabf.revocation import refuse_reason
        refuse_reason(ca, reason)
        is_hold = reason in HOLD_REASONS
        now = utc_now()
        # Staged in a savepoint (PostgreSQL): a deadlock (40P01, a key import taking the CA rows the
        # other way) rolls back only it, releasing its locks, the caller's writes kept, and it is
        # staged once more; a second one, or any other error, rolls the whole transaction back
        for attempt in (1, 2):
            rejected_renewals = []
            savepoint = None
            try:
                savepoint = deadlock_savepoint()
                # The record is locked before the row is written, the order unholds and the hourly
                # pass follow (PostgreSQL), so none of them deadlocks; the CA rows come last, share
                # locked by note_publication. A row the upgrade step 144 left pending keeps its
                # spelling; records never do
                record = RevokedSerial.query.filter_by(
                    caref=certificate.caref, serial_number=canonical_serial(certificate.serial_number)
                ).with_for_update().first() if ca is not None else None
                # The row as it stands under its own lock: an unhold or a revocation committed
                # while this one waited is seen, and only changed columns are sent
                db.session.refresh(certificate, with_for_update=True)
                # RFC 9608: a noRevAvail certificate gets no record for a CRL to list; read under the
                # lock, so a row renewed in place into a long certificate meanwhile is recorded
                local_only = bool(certificate.no_rev_avail)
                if due is not None and not (revocable(certificate, reason) and due(certificate)):
                    raise NotDue("Revocation no longer planned")
                if not revocable(certificate, reason):
                    raise _AlreadyRevoked("Certificate already revoked")
                # A hold made final: dated now, so the delta lists the change; invalid since the hold
                # (the row's, or its record's when only the record holds it)
                held = effective_revocation(certificate)
                held_since = held.revoked_at if held is not None else None
                previous = {field: getattr(certificate, field) for field in _REVOCATION_FIELDS}
                certificate.revoked = True
                certificate.revoked_at = now
                certificate.revoke_reason = reason
                if invalidity_at is not None:
                    certificate.invalidity_at = invalidity_at
                elif held_since is not None and certificate.invalidity_at is None:
                    certificate.invalidity_at = held_since

                # A Microsoft certificate has no caref: nothing for a UCM CRL to publish
                if local_only:
                    pass
                elif ca is not None:
                    valid_to = to_naive_utc(certificate.valid_to) or NO_KNOWN_EXPIRY
                    fresh = record is None
                    if fresh:
                        record = RevokedSerial(caref=certificate.caref,
                                               serial_number=certificate.serial_number)
                        db.session.add(record)
                    if fresh or record_reason_replaceable(record, reason):
                        record.revoked_at = now
                        record.revoke_reason = reason
                        record.invalidity_at = certificate.invalidity_at
                    record.valid_to = valid_to
                    record.certificate_id = certificate.id
                    record.public_key_sha256 = certificate_key_sha256(certificate.crt)  # None, never raises
                    from services.cert.local_revocation import note_publication
                    note_publication(record, ca, fresh, hold=True)
                elif certificate.caref:
                    logger.warning("Certificate %s: CA %s not found, no revocation record written",
                                   cert_id, certificate.caref)

                # A hold is temporary: the requests about the certificate stay open, and what is planned
                if not is_hold:
                    certificate.planned_revocation_at = None
                    rejected_renewals = resolve_moot_requests(
                        'renewal', 'certificate_id', certificate.id, outcome='rejected',
                        username=username, user_id=_request_user_id(username),
                        reason='Certificate revoked', commit=False)
                    if close_revocation_requests:
                        records = {certificate.id} | ({certificate.related_certificate_id} if revoke_related else set())
                        close_answered_revocations(
                            certificate, lambda row: revoke_previous and row.version_of_id in records,
                            username=username, user_id=_request_user_id(username))
                db.session.flush()
                remember_if_compromised(certificate)
                if savepoint is not None:
                    savepoint.commit()
                break
            except Exception as e:
                if attempt == 1 and savepoint is not None and is_deadlock(e):
                    savepoint.rollback()
                    logger.warning("Revocation of certificate %s met a deadlock, staged again", cert_id)
                    continue
                db.session.rollback()
                if not isinstance(e, _AlreadyRevoked):
                    logger.error("Revocation of certificate %s not staged", cert_id, exc_info=True)
                raise
        rejected_snapshots = request_snapshots(rejected_renewals)

        try:
            db.session.commit()
        except Exception as commit_err:
            db.session.rollback()
            _restore_revocation_state(cert_id, previous)
            logger.error(f"Revocation failed for cert {cert_id}: {commit_err}", exc_info=True)
            raise RuntimeError(
                f"Revocation failed for cert {cert_id}: unable to persist revocation "
                f"record: {commit_err}") from commit_err

        # Snapshot before any audit or emit: their commits expire the instance
        cert_dict = certificate.to_dict()
        ca_id = ca.id if ca is not None else None
        name = certificate.descr or certificate.subject or f'Cert #{cert_id}'
        serial = certificate.serial_number

        from services.audit_service import AuditService
        from services.approval_gate import record_cancellations, notify_rejected
        AuditService.log_certificate(
            'cert_revoked', certificate, f'Revoked certificate: {name} - Reason: {reason}, serial: {serial}'
            f"{f', CA: {ca_id}' if ca_id is not None else ''}",
            username=_audit_actor(username))
        record_cancellations()

        if publish_crl and ca is not None and ca.cdp_enabled and not local_only:
            try:
                from services.crl_service import CRLService
                CRLService.generate_crl(ca_id, username=username)
            except Exception as e:
                logger.warning(f"CRL of CA {ca_id} not regenerated after revoking cert {cert_id}: {e}")
                AuditService.log_ca(
                    'crl_auto_generation_failed', ca,
                    f'Failed to auto-generate CRL after revoking certificate {name}: {e}',
                    success=False)

        if serial:
            OCSPService.invalidate_cached_responses(serial, ca_id=ca_id)
        if publish_crl:  # a batch's CRL comes at its end: versions.publish_crls audits then
            from services.revocation_publication import audit_revocation
            audit_revocation(cert_id, name, _audit_actor(username))
        # A revoked delegated responder must stop vouching for its CA's answers
        for responder_ca_id in OCSPService.responder_cas_for_certificate(cert_id):
            OCSPService.invalidate_ca_cache(responder_ca_id)

        # A client certificate revoked opens nothing more, and the sessions it opened end now
        try:
            from auth.certificate_sessions import close_certificate_sessions
            from services.mtls_enrollment import enrolments_for_certificate
            close_certificate_sessions(enrolments_for_certificate(db.session.get(Certificate, cert_id)),
                                       f'certificate revoked ({reason})', username=_audit_actor(username))
        except Exception as e:  # noqa: BLE001 - the revocation stands
            db.session.rollback()
            logger.error(f"Sessions of revoked certificate {cert_id} not looked up: {e}")

        from services.webhook_service import emit_cert_revoked
        emit_cert_revoked(cert_dict, reason=reason, ca_refid=cert_dict.get('caref'), actor=username)
        notify_rejected(rejected_snapshots, reason='Certificate revoked', actor=username)

        if revoke_related:
            from services.cert.related_pair import revocation_partner
            partner = revocation_partner(db.session.get(Certificate, cert_id))
            if partner is not None and revocable(partner, reason):
                partner_id = partner.id
                try:
                    partner = LifecycleMixin.revoke_certificate(
                        partner_id, reason=reason, username=username,
                        invalidity_at=invalidity_at, revoke_related=False,
                        revoke_previous=revoke_previous, previous_outcome=previous_outcome)
                except Exception:
                    # The member asked for stays revoked; the other one is said, not hidden
                    logger.error("Certificate %s revoked, its related certificate %s was not",
                                 cert_id, partner_id, exc_info=True)
                else:
                    outcome, detail = _propagate_to_acme_ca(partner, reason)
                    if related_acme is not None:
                        related_acme.append((partner_id, outcome, detail))
        else:
            from services.cert.related_pair import hand_over_link
            try:
                if hand_over_link(db.session.get(Certificate, cert_id)) is not None:
                    db.session.commit()
            except Exception:
                db.session.rollback()
                logger.error("Related link of revoked certificate %s not handed over", cert_id, exc_info=True)

        if revoke_previous:
            from services.cert.versions import live_versions
            LifecycleMixin.revoke_earlier(cert_id, live_versions(cert_id), reason, username, invalidity_at,
                                          previous_outcome)
        return db.session.get(Certificate, cert_id)

    @staticmethod
    def revoke_earlier(cert_id, rows, reason, username, invalidity_at=None, outcome=None) -> None:
        """*rows*, earlier certificates still valid, fall with the certificate *cert_id*: the service is
        withdrawn, or its key is out. *outcome* receives ``(id, serial, revoked)`` of each; one that fails is
        planned, so the scheduled pass takes it again."""
        from services.audit_service import AuditService
        from services.cert.versions import owe_revocation, reason_with, tell_issuer
        cert = db.session.get(Certificate, cert_id)
        planned = [(v.id, v.serial_number, reason_with(cert, v, reason)) for v in rows if revocable(v, reason)]
        for version_id, serial, version_reason in planned:
            try:
                version = LifecycleMixin.revoke_certificate(
                    version_id, reason=version_reason, username=username, revoke_related=False,
                    invalidity_at=invalidity_at if version_reason == reason else None)
            except Exception:
                logger.error("Certificate %s revoked, its earlier certificate %s was not",
                             cert_id, version_id, exc_info=True)
                db.session.rollback()
                version = db.session.get(Certificate, version_id, populate_existing=True)
                revoked = version is None or not revocable(version, version_reason)
                if not revoked:
                    owe_revocation(version_id, version_reason)
                    AuditService.log_action(
                        action='cert_revoked', resource_type='certificate', resource_id=str(version_id),
                        resource_name=version.descr or version.subject, success=False, username=_audit_actor(username),
                        details=f'Earlier certificate not revoked with certificate #{cert_id}: serial {serial}')
            else:
                revoked = True
                tell_issuer(version, version_reason)
            if outcome is not None:
                outcome.append((version_id, serial, revoked))

    @staticmethod
    def delete_certificate(cert_id: int, username: str = 'system') -> bool:
        """
        Delete a certificate

        Args:
            cert_id: Certificate ID
            username: User deleting

        Returns:
            True if deleted
        """
        from services.audit_service import AuditService

        certificate = db.session.get(Certificate, cert_id)
        if not certificate:
            return False
        # The purges and enrolment removals come here without asking the deletion blockers
        from models.code_signing import CodeSigningProfile
        if CodeSigningProfile.query.filter_by(certificate_refid=certificate.refid).first() is not None:
            logger.warning("Certificate %s kept: a code signing profile signs with it", cert_id)
            return False

        staged = LifecycleMixin.stage_certificate_deletion(certificate, username)
        if staged is None:
            return False
        try:
            LifecycleMixin.stage_certificate_row_removal(certificate, staged)
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to delete certificate {cert_id}: {e}", exc_info=True)
            # The exception (often SQL) stays in the log, never in the ledger
            AuditService.log_action(
                action='cert_deleted', resource_type='certificate', resource_id=str(cert_id),
                resource_name=staged.name,
                details=f'Failed to delete certificate {staged.name}: the database refused the deletion',
                success=False, username=_audit_actor(username))
            return False

        LifecycleMixin.finish_certificate_deletion(staged, username)
        return True

    @staticmethod
    def stage_certificate_deletion(certificate, username: str = 'system', strict: bool = False):
        """Stage what references ``certificate`` before its row goes; returns what the row removal
        and ``finish_certificate_deletion`` need. ``strict`` (one transaction for many rows, #490):
        any failure raises and the caller rolls back; otherwise None when detaching fails."""
        from models import RevokedSerial, DeployBinding, DeployDelivery
        from models.acme_models import AcmeOrder, AcmeClientOrder
        from models.msca import MSCARequest
        from services.approval_evidence import release_certificates
        from services.approval_gate import resolve_moot_requests, request_snapshots

        cert_id = certificate.id
        snapshot = certificate.to_dict()
        name = certificate.descr or certificate.subject or f'Cert #{cert_id}'
        ca_refid = certificate.caref
        actor_id = _request_user_id(username)

        # Approvals and deploy bindings go in the same transaction as the row
        try:
            closed_csr = resolve_moot_requests(
                'csr', 'csr_id', cert_id, outcome='rejected', username=username,
                user_id=actor_id, reason='Request deleted', commit=False)
            closed_cert = []
            for request_type in ('renewal', 'revocation'):
                closed_cert += resolve_moot_requests(
                    request_type, 'certificate_id', cert_id, outcome='rejected',
                    username=username, user_id=actor_id, reason='Certificate deleted',
                    commit=False)
            csr_snapshots = request_snapshots(closed_csr)
            cert_snapshots = request_snapshots(closed_cert)
            release_certificates([cert_id])
            # SQLite runs no ON DELETE CASCADE: the EST key generator and SCEP RA pointers go explicitly
            from models.est_signer_cert import EstSignerCert
            from models.scep_ra_cert import ScepRaCert
            EstSignerCert.query.filter_by(certificate_id=cert_id).delete(synchronize_session='fetch')
            ScepRaCert.query.filter_by(certificate_id=cert_id).delete(synchronize_session='fetch')

            from services.binding_attention import forget_successor
            forget_successor(certificate)
            binding_ids = [row.id for row in DeployBinding.query.filter_by(certificate_id=cert_id)]
            if binding_ids:
                DeployDelivery.query.filter(
                    DeployDelivery.binding_id.in_(binding_ids),
                    DeployDelivery.binding_type == DeployDelivery.BINDING_CERTIFICATE,
                ).delete(synchronize_session='fetch')
                DeployBinding.query.filter(DeployBinding.id.in_(binding_ids)).delete(
                    synchronize_session='fetch')
        except Exception as e:
            if strict:
                raise
            db.session.rollback()
            logger.error(f"Certificate {cert_id} not deleted: detaching its requests failed: {e}",
                         exc_info=True)
            return None

        # The revocation record outlives the certificate: unlinked, never cascaded
        try:
            digest = certificate_key_sha256(certificate.crt)
            remember_if_compromised(certificate, digest)  # revoked before the table existed
            if digest:  # a record older than the column learns the key before the row goes
                # Only the row's own serial: an earlier one, renewed in place, had another key
                RevokedSerial.query.filter(RevokedSerial.certificate_id == cert_id,
                                           RevokedSerial.serial_number == canonical_serial(certificate.serial_number),
                                           RevokedSerial.public_key_sha256.is_(None)).update(
                    {RevokedSerial.public_key_sha256: digest}, synchronize_session='fetch')
            RevokedSerial.query.filter(RevokedSerial.certificate_id == cert_id).update(
                {RevokedSerial.certificate_id: None}, synchronize_session='fetch')
        except Exception as e:
            if strict:
                raise
            logger.error(f"Certificate {cert_id}: revocation records not unlinked: {e}")

        # PostgreSQL refuses the delete while an ACME order points at the row
        try:
            unlinked = {AcmeClientOrder.certificate_id: None}
            if certificate.revoked:  # revoked then deleted: never issued again unasked
                unlinked.update({AcmeClientOrder.renewal_enabled: False,
                                 AcmeClientOrder.error_message: REVOKED_THEN_DELETED.format(id=cert_id)})
            AcmeClientOrder.query.filter(AcmeClientOrder.certificate_id == cert_id).update(
                unlinked, synchronize_session='fetch')
            AcmeClientOrder.query.filter(AcmeClientOrder.source_certificate_id == cert_id).update(
                {AcmeClientOrder.source_certificate_id: None}, synchronize_session='fetch')
            AcmeOrder.query.filter(AcmeOrder.certificate_id == cert_id).update(
                {AcmeOrder.certificate_id: None}, synchronize_session='fetch')
        except Exception as e:
            if strict:
                raise
            logger.error(f"Certificate {cert_id}: ACME order references not cleared: {e}")

        # Same for the Microsoft CA requests that name it as CSR or certificate
        try:
            MSCARequest.query.filter(MSCARequest.cert_id == cert_id).update(
                {MSCARequest.cert_id: None}, synchronize_session='fetch')
            MSCARequest.query.filter(MSCARequest.csr_id == cert_id).update(
                {MSCARequest.csr_id: None}, synchronize_session='fetch')
        except Exception as e:
            if strict:
                raise
            logger.error(f"Certificate {cert_id}: Microsoft CA request references not cleared: {e}")

        # A related pair loses its link with the row (SQLite may hand the id out again)
        try:
            from services.cert.related_pair import unlink_rows_naming
            unlink_rows_naming(cert_id)
            # Its earlier certificates stay, archived, on their own: no deployment proves anything any more
            Certificate.query.filter(Certificate.version_of_id == cert_id).update(
                {Certificate.version_of_id: None}, synchronize_session='fetch')
        except Exception as e:
            if strict:
                raise
            logger.error(f"Certificate {cert_id}: related certificate links not cleared: {e}")

        # The disk is touched only once the row is gone: a failed commit keeps both
        file_paths = (cert_cert_path(certificate), cert_csr_path(certificate),
                      cert_key_path(certificate))
        legacy_files = SimpleNamespace(refid=certificate.refid)

        return SimpleNamespace(id=cert_id, name=name, snapshot=snapshot, ca_refid=ca_refid,
                               csr_snapshots=csr_snapshots, cert_snapshots=cert_snapshots,
                               file_paths=file_paths, legacy_files=legacy_files,
                               responder_cas=OCSPService.responder_cas_for_certificate(cert_id))

    @staticmethod
    def stage_certificate_row_removal(certificate, staged) -> None:
        """The settings named after the row, then the row itself, staged; the caller commits."""
        for responder_ca_id in staged.responder_cas:
            SystemConfig.query.filter_by(key=f'ocsp_responder_cert_{responder_ca_id}').delete(
                synchronize_session='fetch')
        # Kept under the number, the SCTs would belong to the next certificate given it
        SystemConfig.query.filter_by(key=f'cert_scts_{staged.id}').delete(synchronize_session='fetch')
        db.session.delete(certificate)

    @staticmethod
    def finish_certificate_deletion(staged, username: str = 'system') -> None:
        """After the commit: files, audit, OCSP caches, webhook and notices."""
        from services.audit_service import AuditService
        cert_id, name = staged.id, staged.name
        try:
            cleanup_old_files(certificate=staged.legacy_files)
            for path in staged.file_paths:
                if path.exists():
                    path.unlink()
        except Exception as e:
            logger.error(f"Certificate {cert_id}: files not removed: {e}")

        AuditService.log_action(
            action='cert_deleted', resource_type='certificate', resource_id=str(cert_id),
            resource_name=name, details=f'Deleted certificate: {name}', success=True,
            username=_audit_actor(username))
        for responder_ca_id in staged.responder_cas:
            OCSPService.invalidate_ca_cache(responder_ca_id)

        from services.webhook_service import emit_cert_deleted
        from services.approval_gate import notify_rejected
        emit_cert_deleted(staged.snapshot, ca_refid=staged.ca_refid, actor=username)
        notify_rejected(staged.csr_snapshots, reason='Request deleted', actor=username)
        notify_rejected(staged.cert_snapshots, reason='Certificate deleted', actor=username)
