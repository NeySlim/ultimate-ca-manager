"""
CA certificate operations (chain, serial).

CRL generation lives in ``services/crl/generation.py`` (``CRLService``);
this mixin no longer carries a local CRL implementation.
"""
import logging
from typing import List

from models import CA, db
from utils.ca_serial_counter import next_ca_serial

logger = logging.getLogger(__name__)


class CAOperationsMixin:

    @staticmethod
    def apply_persisted_revocation(ca: CA) -> bool:
        """Mark *ca* revoked from the record its parent still holds (#343).

        Called when a CA row is created from an imported certificate: a CA
        deleted after its revocation and imported again keeps its revoked
        state instead of coming back as active. No commit; returns whether
        a record applied."""
        record = ca.persisted_revocation()
        if record is None:
            # The issuer's uploaded CRL revoked it before it was imported (#494)
            from services.crl.external import revoke_from_served_crl
            return revoke_from_served_crl(ca)
        ca.revoked = True
        ca.revoked_at = record.revoked_at
        ca.revoke_reason = record.revoke_reason
        ca.invalidity_at = record.invalidity_at
        return True

    @staticmethod
    def revocation_issuer(ca, reason=None):
        """The CA whose CRL will carry ``ca``'s revocation; ValueError when
        ``ca`` cannot be revoked here (hold, pending, root, issuer not held)."""
        if reason in ('certificateHold', 'certificate_hold'):
            # No route lifts a hold on a CA, and the parent's CRL would carry
            # a "hold" that never ends: CA revocation is permanent
            raise ValueError("A CA cannot be put on hold: CA revocation is permanent")
        if ca.is_pending or not ca.crt:
            raise ValueError("CA is awaiting its certificate")
        # The issuer whose key actually signed the certificate the CA holds
        # now: caref can point at the CA that signed a previous certificate
        # (renewal, cross-sign), and the revocation must reach the issuer
        # whose CRL and OCSP answer for this certificate (#343 review)
        parent = ca.issuing_ca()
        if parent is None:
            if ca.is_root:
                raise ValueError(
                    "A root CA cannot be revoked: relying parties remove it from their trust stores"
                )
            recorded = CA.query.filter_by(refid=ca.caref).first() if ca.caref else None
            if recorded is not None:
                raise ValueError(
                    f"The recorded issuing CA '{recorded.descr}' did not sign the certificate "
                    f"this CA holds now (the issuer was re-keyed or replaced): import the "
                    f"issuer's current certificate, or revoke this CA at that issuer"
                )
            raise ValueError(
                "The issuing CA is not held in UCM: revoke this CA at that root "
                "(its CRL can then be served from UCM)"
            )
        from services.cabf.revocation import refuse_reason
        refuse_reason(parent, reason, ca_certificate=True)  # CabfRefused, a ValueError, for a reason its mode refuses
        return parent

    @staticmethod
    def revocation_reason_record(ca, reason: str):
        """(issuer, record) of revoked *ca* whose entry has no reason the mode publishes, *reason*
        being one (BR 7.2.2, 7.3); ValueError for any other CA, CabfRefused for the reason."""
        from models import RevokedSerial
        from services.cabf.revocation import reason_to_publish
        if not ca or not ca.revoked:
            raise ValueError('CA is not revoked')
        from utils.cert_issuer import same_key_refids
        # A serial is unique per issuer only: the record is the parent's (any record of its key)
        parent = CA.query.filter_by(refid=ca.caref).first() if ca.caref else None
        record = RevokedSerial.query.filter(RevokedSerial.caref.in_(same_key_refids(parent)),
                                            RevokedSerial.serial_number == ca.serial_number,
                                            RevokedSerial.certificate_id.is_(None)).first() if parent else None
        issuer = CA.query.filter_by(refid=record.caref).first() if record else None
        if issuer is None:
            raise ValueError('CA is already revoked')
        reason_to_publish(issuer, record, reason)
        return issuer, record

    @staticmethod
    def give_revocation_reason(ca_id: int, reason: str, username: str = 'system'):
        """Gives revoked CA *ca_id* the *reason* its entry will carry; its revocation date stays
        (revocation_reason_record refuses any other)."""
        ca = db.session.get(CA, ca_id)
        issuer, record = CAOperationsMixin.revocation_reason_record(ca, reason)
        ca.revoke_reason = record.revoke_reason = reason
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        from services.audit_service import AuditService
        AuditService.log_ca('ca_revocation_reason_set', ca,
                            f'Revocation reason of CA {ca.descr} set to {reason} (issuer: {issuer.descr})',
                            username=username)
        if issuer.cdp_enabled:
            from services.crl_service import CRLService
            try:
                CRLService.generate_crl(issuer.id, username=username)
            except Exception as e:  # noqa: BLE001 - the next scheduled CRL carries it
                logger.warning(f"CRL of CA {issuer.descr} not regenerated after the reason of {ca.descr}: {e}")
        from services.ocsp_service import OCSPService
        OCSPService.invalidate_cached_responses(record.serial_number, ca_id=issuer.id)
        return ca

    @staticmethod
    def revoke_ca(
        ca_id: int,
        reason: str = 'unspecified',
        username: str = 'system',
        invalidity_at=None,
        certificates=None,
        tolerant: bool = False,
    ):
        """Revoke an intermediate CA from its parent (#343).

        The serial goes to the parent's revoked_serials, which its CRL and
        OCSP responder already consult, so relying parties see the
        revocation through the parent; the CA itself is marked revoked and
        every issuance path refuses it (get_ca_signing_key). Permanent, as
        for certificates. A root CA is not revocable here (self-signed:
        relying parties drop it from their trust stores), nor is a CA whose
        issuer is not held in UCM (revoke it at that root).

        ``certificates`` names, by SHA-256 fingerprint, the other certificates of its key revoked in the
        same transaction (RFC 5280 §3.3: each by its number); None revokes every one UCM can for a
        compromise, none for another reason. ``tolerant`` leaves out a named one no longer held.
        ``ca.key_certificates`` tells what became of them.

        Returns (ca, warnings), the codes of the warnings being left on
        ``ca.revocation_warning_codes``: the revocation is recorded even when the
        parent's CRL could not be regenerated (offline or key-less parent),
        and the caller must surface that, since the CRL served until the
        next successful generation does not carry the serial yet.
        """
        import base64
        from datetime import timedelta
        from cryptography import x509
        from models import RevokedSerial
        from services.ca import cross_certs, key_certificates
        from services.import_service import lock_ca_row
        from utils.datetime_utils import utc_now

        # Locked as a replacement locks it: a certificate installed meanwhile is read here, or waits
        ca = lock_ca_row(ca_id)
        if not ca:
            raise ValueError("CA not found")
        key_certificates.lock_records(ca)
        if ca.is_revoked or ca.listed_revoked:
            # The parent's record, or its served CRL (#494), is authoritative: a row whose flag was lost
            # (restore, import before its parent) gets it back rather than a
            # second revocation with a later date (RFC 5280 §5.3)
            if not ca.revoked and CAOperationsMixin.apply_persisted_revocation(ca):
                try:
                    db.session.commit()
                except Exception:
                    db.session.rollback()
            raise ValueError("CA is already revoked")
        parent = CAOperationsMixin.revocation_issuer(ca, reason)
        chosen, left = key_certificates.choose(ca, reason, certificates, tolerant=tolerant)

        # The serial of the certificate the CA holds now, never the stored
        # column: after a renewal that column can still name the previous
        # certificate, and publishing that serial revokes the wrong one
        cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
        serial_decimal = str(cert.serial_number)
        ca.serial_number = serial_decimal
        if ca.caref != parent.refid:
            logger.info(
                "CA %s is signed by %s, not by its recorded parent; revoking under the signer",
                ca.descr, parent.descr,
            )

        now = utc_now()
        ca.revoked = True
        ca.revoked_at = now
        ca.revoke_reason = reason
        ca.invalidity_at = invalidity_at
        # From the certificate itself, as the serial is: the column can lag
        # behind it, and the CRL keeps the entry until this date
        valid_to = cert.not_valid_after_utc.replace(tzinfo=None)
        ca.valid_to = valid_to

        existing = RevokedSerial.query.filter_by(
            caref=parent.refid, serial_number=serial_decimal
        ).first()
        from services.cert.local_revocation import note_publication
        if existing:
            existing.revoked_at = now
            existing.revoke_reason = reason
            existing.invalidity_at = invalidity_at
            existing.valid_to = valid_to
            note_publication(existing, parent, False, hold=True)
        else:
            record = RevokedSerial(
                caref=parent.refid,
                serial_number=serial_decimal,
                revoked_at=now,
                revoke_reason=reason,
                invalidity_at=invalidity_at,
                valid_to=valid_to,
                certificate_id=None,
            )
            note_publication(record, parent, True, hold=True)
            db.session.add(record)
        cross_certs.stop_serving(ca)
        for entry in chosen:
            key_certificates.stage(entry, reason, now, invalidity_at, username)
        # A revocation of this CA waiting for approval is closed by this one
        from services.approval_gate import nothing_left_to_revoke, resolve_moot_requests
        resolve_moot_requests('ca_revocation', 'target_ca_id', ca.id, outcome='approved',
                              username=username, reason='Revoked directly', commit=False,
                              naming=nothing_left_to_revoke(left))

        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Revocation failed for CA {ca_id}: {_commit_err}", exc_info=True)
            raise RuntimeError(f"Revocation failed for CA {ca_id}: {_commit_err}") from _commit_err

        from models.ca import clear_request_caches
        clear_request_caches()
        from services.audit_service import AuditService
        AuditService.log_ca(
            'ca_revoked', ca,
            f'Revoked CA: {ca.descr} - Reason: {reason} (issuer: {parent.descr})'
            + key_certificates.audit_suffix(chosen, left),
            username=username,
        )
        from services.approval_gate import record_cancellations
        record_cancellations()
        # The certificates under a revoked CA sign no one in, and the sessions they opened end now
        from auth.certificate_sessions import close_sessions_under_ca
        close_sessions_under_ca(ca, f'their CA {ca.descr} was revoked ({reason})', username=username)

        # The parent publishes the revocation: CRL now, OCSP on next answer.
        # Each warning comes with a code the UI can translate
        warnings = []
        warning_codes = []
        if parent.cdp_enabled:
            from services.crl_service import CRLService
            try:
                CRLService.generate_crl(parent.id, username=username)
            except Exception as e:
                logger.warning(
                    f"CRL of CA {parent.descr} not regenerated after revoking CA {ca.descr}: {e}"
                )
                AuditService.log_ca(
                    'crl_auto_generation_failed', parent,
                    f'Failed to auto-generate CRL after revoking CA {ca.descr}: {e}',
                    success=False,
                )
                # No exception text here: it reaches the API and the UI
                # toasts, and an OS error carries server paths
                warnings.append(
                    f"The CRL of the parent CA '{parent.descr}' could not be regenerated: "
                    f"the CRL currently served does not list this CA yet. Check the parent "
                    f"CA (offline, key unavailable) and regenerate its CRL; details are in "
                    f"the server log."
                )
                warning_codes.append('parent_crl_not_regenerated')
        else:
            warnings.append(
                f"CDP is disabled on the parent CA '{parent.descr}': no CRL publishes this "
                f"revocation; relying parties learn it through OCSP only."
            )
            warning_codes.append('parent_cdp_disabled')
        from services.ocsp_service import OCSPService
        OCSPService.invalidate_cached_responses(serial_decimal, ca_id=parent.id)
        from services.revocation_publication import audit_unpublished, publication_of
        audit_unpublished(publication_of(parent, cert.serial_number, reason), 'ca', ca.id, ca.descr, username)
        for code, text in key_certificates.publish(chosen, username, published=parent):
            warning_codes.append(code)
            warnings.append(text)
        ca.revocation_warning_codes = warning_codes
        ca.key_certificates = key_certificates.outcome(chosen, left)
        return ca, warnings

    @staticmethod
    def revoke_key_certificates(ca_id: int, certificates, reason: str = 'unspecified', username: str = 'system',
                                invalidity_at=None, tolerant: bool = False):
        """Revoke certificates of the key of a CA beside the one it holds, named by fingerprint: those left
        valid when it was revoked, or replaced ones. One already revoked without a reason its issuer
        publishes is given *reason* (BR 7.2.2). Returns (ca, warnings) as ``revoke_ca``."""
        from services.ca import key_certificates
        from services.import_service import lock_ca_row
        from utils.datetime_utils import utc_now
        ca = lock_ca_row(ca_id)
        if not ca:
            raise ValueError("CA not found")
        key_certificates.lock_records(ca)
        chosen, left = key_certificates.choose(ca, reason, certificates, tolerant=tolerant)
        reasoned = key_certificates.missing_reasons(ca, reason, certificates)
        if not chosen and not reasoned:
            db.session.rollback()
            raise ValueError("These certificates are already revoked or expired")
        now = utc_now()
        for entry in chosen:
            key_certificates.stage(entry, reason, now, invalidity_at, username)
        for entry in reasoned:
            key_certificates.give_reason(entry, reason)
        from services.approval_gate import nothing_left_to_revoke, resolve_moot_requests
        resolve_moot_requests('ca_revocation', 'target_ca_id', ca.id, outcome='approved',
                              username=username, reason='Revoked directly', commit=False,
                              naming=nothing_left_to_revoke(left, ca_revoked=bool(ca.revoked)))
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        from models.ca import clear_request_caches
        clear_request_caches()
        from services.approval_gate import record_cancellations
        record_cancellations()
        warnings = key_certificates.publish(chosen, username, reasoned=reasoned)
        ca.revocation_warning_codes = [code for code, _text in warnings]
        ca.key_certificates = key_certificates.outcome(chosen + reasoned, left)
        return ca, [text for _code, text in warnings]
    """CA certificate operations"""

    @staticmethod
    def increment_serial(ca_id: int) -> int:
        """
        Increment CA serial number.

        Args:
            ca_id: CA ID

        Returns:
            New serial number

        Raises:
            ValueError: If CA not found
        """
        ca = db.session.get(CA, ca_id)
        if not ca:
            raise ValueError("CA not found")

        # This call's count: ca.serial reloaded after the commit may hold another worker's
        count = next_ca_serial(ca)
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/ca/ca_operations.py:41: {_commit_err}", exc_info=True)
            raise

        return count

    @staticmethod
    def get_ca_chain(ca_id: int, variant: str = 'auto', include_root: bool = True) -> List[bytes]:
        """Certificate PEMs of the chain from CA *ca_id* up, as ``issuer_chain`` builds it."""
        from utils.ca_chain import issuer_chain

        return [link.pem for link in issuer_chain(db.session.get(CA, ca_id), variant, include_root)]

    @staticmethod
    def get_certificate_chain(refid: str, variant: str = 'auto', include_root: bool = True) -> List[str]:
        """
        Get CA certificate chain by refid (wrapper returning strings).

        Args:
            refid: CA reference ID

        Returns:
            List of PEM strings (leaf to root)

        Raises:
            ValueError: If CA not found
        """
        ca = CA.query.filter_by(refid=refid).first()
        if not ca:
            raise ValueError(f"CA not found: {refid}")

        chain_bytes = CAOperationsMixin.get_ca_chain(ca.id, variant, include_root)
        return [pem.decode('utf-8') if isinstance(pem, bytes) else pem
                for pem in chain_bytes]
