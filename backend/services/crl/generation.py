import base64
import logging
from datetime import timedelta
from typing import Optional
from urllib.parse import urlparse

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.backends import default_backend

from models import db, CA, Certificate
from models.crl import CRLMetadata
from utils import notices
from utils.datetime_utils import utc_now
from services.cert.serial_resolution import resolve_record_serial
from utils.x509_aki import authority_key_identifier_from_issuer
from ._constants import REASON_MAP
from .failures import clear_failure, note_failure
from .numbering import allocate_crl_number
from .query import CRLQueryMixin
from .kept import take_back
from .register import record_pending_crls
from services.cabf import revocation as cabf_revocation

logger = logging.getLogger(__name__)


from utils.signing_hash import signing_hash_for, rsa_padding_for


def _refuse_offline_ca(ca) -> None:
    """An offline CA signs nothing here, CRL included.

    Its CRL is signed next to the key and uploaded (#302). Every other
    signing path refuses already; these two served the CDP without asking.
    """
    if ca.offline:
        raise ValueError(
            f"CA {ca.descr} is offline - its CRL is signed externally and uploaded"
        )


class CRLSigningKeyMismatch(ValueError):
    """The CA's signing key is not the key of its certificate: nobody could verify the CRL."""


def _signing_key_for(ca, ca_cert):
    """The CA's signing key, read once, refused when it is not its certificate's key."""
    from services.hsm.ca_key_loader import get_ca_signing_key
    from utils.cert_issuer import private_key_matches
    from services.hsm.base_provider import HsmWrongKey
    try:
        key = get_ca_signing_key(ca, allow_revoked=True)
    except HsmWrongKey as e:
        raise CRLSigningKeyMismatch(str(e)) from e
    if not private_key_matches(key, ca_cert):
        message = f"CA {ca.descr}: its key is not the key of its certificate - no CRL signed"
        logger.error(message)
        raise CRLSigningKeyMismatch(message)
    return key


def _authority_key_identifier_for_crl(ca_cert: x509.Certificate) -> x509.AuthorityKeyIdentifier:
    """RFC 5280 §5.2.1 — CRL AKI must identify the signing CA key (its SKI)."""
    return authority_key_identifier_from_issuer(ca_cert)


def _apply_invalidity_date(
    revoked_builder: x509.RevokedCertificateBuilder,
    cert: Certificate,
) -> x509.RevokedCertificateBuilder:
    """RFC 5280 §5.3.2 — emit invalidityDate when known (optional)."""
    invalidity_at = getattr(cert, 'invalidity_at', None)
    if not invalidity_at:
        return revoked_builder
    try:
        return revoked_builder.add_extension(
            x509.InvalidityDate(invalidity_at),
            critical=False,
        )
    except Exception as e:
        logger.warning(
            f"CRL: omitting invalidityDate for cert {cert.id}: {e}"
        )
        return revoked_builder


def _apply_revoke_reason(
    revoked_builder: x509.RevokedCertificateBuilder,
    revoke_reason: Optional[str],
    *,
    is_delta: bool,
) -> x509.RevokedCertificateBuilder:
    """Attach CRLReason when RFC-conformant.

    RFC 5280 §5.3.1:
    - omit the extension instead of emitting ``unspecified``
    - ``removeFromCRL`` may only appear on delta CRLs
    """
    if not revoke_reason:
        return revoked_builder

    if revoke_reason == 'unspecified':
        return revoked_builder

    if revoke_reason == 'removeFromCRL' and not is_delta:
        logger.warning(
            "CRL: omitting removeFromCRL reason on full CRL (RFC 5280 §5.3.1, delta only)"
        )
        return revoked_builder

    reason = REASON_MAP.get(revoke_reason)
    if reason is None or reason is x509.ReasonFlags.unspecified:
        logger.warning(f"CRL: omitting unknown/unspecified revoke_reason={revoke_reason!r}")
        return revoked_builder

    return revoked_builder.add_extension(x509.CRLReason(reason), critical=False)


def _entry_reason(entry: x509.RevokedCertificate) -> Optional[x509.ReasonFlags]:
    try:
        return entry.extensions.get_extension_for_class(x509.CRLReason).value.reason
    except x509.ExtensionNotFound:
        return None


def _add_freshest_crl(builder: x509.CertificateRevocationListBuilder, ca: CA):
    """RFC 5280 §5.2.6 — non-critical pointer to the delta CRL (complete CRLs only).
    A CA in CA/Browser Forum mode publishes no delta (#483)."""
    if not ca.delta_crl_enabled or cabf_revocation.in_mode(ca):
        return builder

    primary_cdp = ca.get_primary_cdp_url()
    if not primary_cdp:
        return builder

    try:
        parsed = urlparse(primary_cdp.replace('{ca_refid}', ca.url_ref))
        delta_url = f"{parsed.scheme}://{parsed.netloc}/cdp/{ca.url_ref}-delta.crl"
        return builder.add_extension(
            x509.FreshestCRL([
                x509.DistributionPoint(
                    full_name=[x509.UniformResourceIdentifier(delta_url)],
                    relative_name=None,
                    reasons=None,
                    crl_issuer=None,
                )
            ]),
            critical=False,
        )
    except Exception as e:
        logger.warning(f"Could not add FreshestCRL extension: {e}")
        return builder


def _parse_revoked_serial(cert: Certificate, *, context: str) -> Optional[int]:
    # From the stored certificate, not from the column: three writers fill
    # that column (decimal, lower hex, upper hex) and an all-digit value is
    # ambiguous between them, so reading it as decimal published one
    # certificate's serial in place of another's.
    #
    # The column being empty is not a reason to stop either. A sub-CA
    # imported before 2.226 has none, and revoking it dropped it from the
    # CRL without a word while the responder, which resolves such a record
    # against its certificate, went on answering revoked for it.
    serial_int = resolve_record_serial(cert)
    if serial_int is None or serial_int <= 0:
        logger.warning(
            f"{context}: skipping cert {cert.id} with unparseable serial {cert.serial_number!r}"
        )
        return None
    if serial_int.bit_length() > 159:
        # RFC 5280 §4.1.2.2 caps serials at 20 octets (≤159 bits effective).
        logger.error(
            f"{context}: cert {cert.id} serial exceeds 159 bits "
            f"({serial_int.bit_length()} bits); skipping: revocation NOT in CRL"
        )
        return None
    return serial_int


def _run_housekeeping(ca_id: int) -> None:
    """Opt-in purges run before a full CRL is enumerated; a failure never
    blocks the generation."""
    purges = (
        (CRLQueryMixin.is_purge_stale_serials_enabled, 'purge_stale_revoked_serials'),
        (CRLQueryMixin.is_auto_delete_enabled, 'purge_expired_revoked_certificates'),
    )
    # Each purge on its own: one failing never skips the other
    for enabled, name in purges:
        try:
            if enabled():
                getattr(CRLQueryMixin, name)(ca_id)
        except Exception as e:
            db.session.rollback()
            logger.error(f"CRL: {name} failed for CA {ca_id}: {e}", exc_info=True)


CRL_DIGESTS = {
    'sha256': hashes.SHA256,
    'sha384': hashes.SHA384,
    'sha512': hashes.SHA512,
}


def _crl_signature_hash(ca: CA) -> Optional[hashes.HashAlgorithm]:
    """Signature digest for this CA's CRLs (#207): the configured one, else its key's registry
    default; None when the CA key signs without a separate digest, a configured one being ignored."""
    name = ca.effective_crl_digest()
    if name is None:
        if ca.crl_digest:
            logger.debug(f"CRL: CA {ca.id}: {notices.digest_ignored(ca.crl_digest, ca.key_type)}")
        return None
    name = name.lower().strip()
    if name not in CRL_DIGESTS:
        # The API only stores allowed digests: an older row must not stop CRL publication
        logger.warning(f"CRL: CA {ca.id} has unsupported crl_digest {name!r}, signing with SHA-256")
    return CRL_DIGESTS.get(name, hashes.SHA256)()


class CRLGenerationMixin:

    DEFAULT_VALIDITY_DAYS = 7

    @staticmethod
    def generate_crl(
        ca_id: int,
        validity_days: int | None = None,
        username: str = 'system'
    ) -> CRLMetadata:
        """Sign and serve the complete CRL of a CA; a failure is kept with its cause (services/crl/failures.py)."""
        try:
            return CRLGenerationMixin._sign_crl(ca_id, validity_days, username)
        except Exception as e:
            note_failure(ca_id, e)
            raise

    @staticmethod
    def _sign_crl(ca_id, validity_days, username) -> CRLMetadata:
        ca = db.session.get(CA, ca_id)
        if not ca:
            raise ValueError(f"CA with id {ca_id} not found")

        if validity_days is None:
            validity_days = ca.crl_validity_days or CRLGenerationMixin.DEFAULT_VALIDITY_DAYS
        validity_days = cabf_revocation.crl_validity_days(ca, validity_days)

        if not ca.has_private_key:
            raise ValueError(f"CA {ca.descr} does not have a private key - cannot sign CRL")

        _refuse_offline_ca(ca)

        if not ca.crt:
            raise ValueError(f"CA {ca.descr} is awaiting its certificate - cannot generate CRL")

        ca_cert_pem = base64.b64decode(ca.crt).decode('utf-8')
        ca_cert = x509.load_pem_x509_certificate(ca_cert_pem.encode(), default_backend())

        ca_private_key = _signing_key_for(ca, ca_cert)

        # What an uploaded CRL revoked for this CA goes on the ones UCM signs (RFC 5280 §3.3)
        take_back(ca)
        record_pending_crls(ca, username)
        _run_housekeeping(ca_id)

        # Number and list under the lock, committed before signing: a higher number
        # lists what a lower one did (RFC 5280 §5.2.3) and a slow HSM holds no lock.
        try:
            crl_number = allocate_crl_number(ca, ca_cert)
            revoked_certs = CRLQueryMixin.get_revoked_certificates(ca_id)

            now = utc_now()
            revoked = []
            with cabf_revocation.serials_read_once():  # one read of the CA serials per CRL
                for cert in revoked_certs:
                    serial_int = _parse_revoked_serial(cert, context='CRL')
                    if serial_int is None:
                        continue

                    revoked_at, reason, invalidity_at = cabf_revocation.published_entry(
                        ca, cert.revoked_at or now, cert.revoke_reason, getattr(cert, 'invalidity_at', None),
                        serial=serial_int)
                    revoked_builder = x509.RevokedCertificateBuilder()
                    revoked_builder = revoked_builder.serial_number(serial_int)
                    revoked_builder = revoked_builder.revocation_date(revoked_at)
                    revoked_builder = _apply_revoke_reason(
                        revoked_builder, reason, is_delta=False
                    )
                    if invalidity_at is not None:
                        revoked_builder = _apply_invalidity_date(revoked_builder, cert)
                    revoked.append(revoked_builder.build())
            entries = len(revoked)

            # The entries at once: added one by one, the builder copies its list each time
            builder = x509.CertificateRevocationListBuilder(revoked_certificates=revoked)
            builder = builder.issuer_name(ca_cert.subject)
            builder = builder.last_update(now)
            builder = builder.next_update(now + timedelta(days=validity_days))
            builder = builder.add_extension(x509.CRLNumber(crl_number), critical=False)
            builder = builder.add_extension(
                _authority_key_identifier_for_crl(ca_cert), critical=False
            )
            # RFC 5280 §5.2.4: base and delta MUST both omit IDP or carry identical IDP.
            # UCM issues unpartitioned CRLs — omit IDP on both full and delta.
            builder = _add_freshest_crl(builder, ca)
            crl_hash = signing_hash_for(ca_private_key, _crl_signature_hash(ca))
            db.session.commit()  # a failed signature leaves a gap, as §5.2.3 allows
            crl = builder.sign(ca_private_key, crl_hash, default_backend(),
                               rsa_padding=rsa_padding_for(ca_private_key, crl_hash))

            crl_metadata = CRLMetadata(
                ca_id=ca_id,
                crl_number=crl_number,
                this_update=now,
                next_update=now + timedelta(days=validity_days),
                crl_pem=crl.public_bytes(serialization.Encoding.PEM).decode('utf-8'),
                crl_der=crl.public_bytes(serialization.Encoding.DER),
                revoked_count=entries,
                generated_by=username,
                is_delta=False,
                base_crl_number=None
            )
            db.session.add(crl_metadata)
            clear_failure(ca)
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(
                f"CRL generation failed for CA {ca_id}: {_commit_err}",
                exc_info=True,
            )
            raise

        # Recorded once the row is committed. Written before it, this call
        # decided the outcome: it commits the session it is given and rolls
        # all of it back when its own entry cannot be written, so an audit
        # failure undid the CRL's metadata, the commit that followed committed
        # nothing, and the caller was handed a CRL describing a generation
        # that left no trace.
        from services.audit_service import AuditService
        AuditService.log_ca(
            'generate_crl', ca,
            f"Generated CRL #{crl_number} for CA {ca.descr} with "
            f"{entries} revoked certificates",
            username=username,
        )

        # Publish only after the CRL row exists durably. SSH deployment is a
        # subscriber that merely queues work, so CRL generation never waits
        # on a remote host.
        from services.events import event_bus
        event_bus.emit(
            'crl.updated',
            {'crl': {
                'id': crl_metadata.id,
                'ca_id': ca.id,
                'crl_number': crl_number,
                'is_external': False,
            }},
            ca_refid=ca.refid,
            meta={'actor': username},
        )

        # A delta on the new base right away: the one served must never be older than it
        if ca.delta_crl_enabled and ca.cdp_enabled and not cabf_revocation.in_mode(ca):
            try:
                CRLGenerationMixin.generate_delta_crl(
                    ca_id, validity_hours=min(720, (ca.delta_crl_interval or 4) * 2),
                    username=username)
            except Exception as e:
                logger.warning(f"Delta CRL of CA {ca_id} not regenerated after its base: {e}")

        return crl_metadata

    @staticmethod
    def generate_delta_crl(
        ca_id: int,
        validity_hours: int = 24,
        username: str = 'system'
    ) -> CRLMetadata:
        """Sign and serve the delta CRL of a CA; a refusal (ValueError) is not a failure to sign."""
        try:
            return CRLGenerationMixin._sign_delta_crl(ca_id, validity_hours, username)
        except ValueError:
            raise
        except Exception as e:
            note_failure(ca_id, e, delta=True)
            raise

    @staticmethod
    def _sign_delta_crl(ca_id, validity_hours, username) -> CRLMetadata:
        ca = db.session.get(CA, ca_id)
        if not ca:
            raise ValueError(f"CA with id {ca_id} not found")
        if not ca.has_private_key:
            raise ValueError(f"CA {ca.descr} does not have a private key")

        _refuse_offline_ca(ca)
        if not ca.cdp_enabled:
            raise ValueError("CDP is not enabled for this CA")
        if not ca.delta_crl_enabled:
            raise ValueError("Delta CRL is not enabled for this CA")
        if cabf_revocation.in_mode(ca):
            from services.cabf import CabfRefused
            raise CabfRefused(cabf_revocation.crl_setting_violations(ca, None, None, True))
        if validity_hours < 1 or validity_hours > 720:
            raise ValueError("validity_hours must be between 1 and 720")

        if not ca.crt:
            raise ValueError(f"CA {ca.descr} is awaiting its certificate - cannot generate CRL")

        ca_cert_pem = base64.b64decode(ca.crt).decode('utf-8')
        ca_cert = x509.load_pem_x509_certificate(ca_cert_pem.encode(), default_backend())

        ca_private_key = _signing_key_for(ca, ca_cert)

        # Number, base and list under one lock, released before signing as in generate_crl
        try:
            crl_number = allocate_crl_number(ca, ca_cert)
            base_crl = CRLMetadata.query.filter_by(
                ca_id=ca_id, is_delta=False
            ).order_by(CRLMetadata.crl_number.desc()).first()
            if not base_crl:
                raise ValueError(
                    f"No base CRL exists for CA {ca.descr}: generate a full CRL first")

            now = utc_now()
            # RFC 5280 §5.2.4: what changed since the base, read from the base itself,
            # so a revocation dated before it but committed after it is not lost
            on_base = {entry.serial_number: _entry_reason(entry)
                       for entry in x509.load_der_x509_crl(base_crl.crl_der)}
            revoked_certs = CRLQueryMixin.get_revoked_certificates(ca_id, delta=True)

            builder = x509.CertificateRevocationListBuilder()
            builder = builder.issuer_name(ca_cert.subject)
            builder = builder.last_update(now)
            builder = builder.next_update(now + timedelta(hours=validity_hours))

            entries = 0
            for cert in revoked_certs:
                serial_int = _parse_revoked_serial(cert, context='Delta CRL')
                if serial_int is None:
                    continue

                revoked_builder = x509.RevokedCertificateBuilder()
                revoked_builder = revoked_builder.serial_number(serial_int)
                revoked_builder = revoked_builder.revocation_date(cert.revoked_at or now)
                revoked_builder = _apply_revoke_reason(
                    revoked_builder, cert.revoke_reason, is_delta=True
                )
                revoked_builder = _apply_invalidity_date(revoked_builder, cert)
                entry = revoked_builder.build()
                if serial_int in on_base and on_base[serial_int] == _entry_reason(entry):
                    continue
                builder = builder.add_revoked_certificate(entry)
                entries += 1

            builder = builder.add_extension(x509.CRLNumber(crl_number), critical=False)
            builder = builder.add_extension(
                x509.DeltaCRLIndicator(base_crl.crl_number), critical=True
            )
            # No IssuingDistributionPoint — must match the base CRL (both omit).
            builder = builder.add_extension(
                _authority_key_identifier_for_crl(ca_cert), critical=False
            )
            crl_hash = signing_hash_for(ca_private_key, _crl_signature_hash(ca))
            base_number = base_crl.crl_number
            db.session.commit()
            crl = builder.sign(ca_private_key, crl_hash, default_backend(),
                               rsa_padding=rsa_padding_for(ca_private_key, crl_hash))

            crl_metadata = CRLMetadata(
                ca_id=ca_id,
                crl_number=crl_number,
                this_update=now,
                next_update=now + timedelta(hours=validity_hours),
                crl_pem=crl.public_bytes(serialization.Encoding.PEM).decode('utf-8'),
                crl_der=crl.public_bytes(serialization.Encoding.DER),
                revoked_count=entries,
                generated_by=username,
                is_delta=True,
                base_crl_number=base_number
            )

            db.session.add(crl_metadata)
            clear_failure(ca, delta=True)
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        # After the commit, for the reason written in generate_crl above.
        from services.audit_service import AuditService
        AuditService.log_ca(
            'generate_delta_crl', ca,
            f"Generated delta CRL #{crl_number} (base #{base_number}) "
            f"with {entries} new revocations",
            username=username,
        )

        logger.info(
            f"Generated delta CRL #{crl_number} for CA {ca.descr} "
            f"(base #{base_number}, {entries} entries)"
        )

        return crl_metadata
