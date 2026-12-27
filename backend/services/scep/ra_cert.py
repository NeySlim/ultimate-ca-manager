"""The registration authority (RA) certificate of a SCEP profile (#481).

A profile with ``ra_enabled`` has clients encrypt to, and verify CertRep against, an RA
certificate its CA issues (RFC 8894 §7.2 deems one CA key for both undesirable; Windows needs
it when the profile names the root). One RSA certificate, digitalSignature and keyEncipherment
(Apple takes a single RA carrying both), EKU Certificate Request Agent (Windows wants an EKU),
CA:FALSE. Like the EST key generator it is an ordinary Certificate row, issued on use and
replaced, with a new key, when it nears its end, its CA certificate changes or it is revoked;
the replaced one stays the profile's ``previous`` RA, accepted for decryption until it expires.
"""
import base64
import hashlib
import logging
import uuid
from collections import namedtuple
from datetime import timedelta

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ObjectIdentifier
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError

from models import CA, Certificate, db
from models.scep_ra_cert import CURRENT, PREVIOUS, ScepRaCert
from utils import key_algorithms
from utils.datetime_utils import cert_not_before, utc_now

logger = logging.getLogger(__name__)

SOURCE = 'scep_ra'
ACTOR = 'system:scep-ra'
KEY_LABEL = 'RSA-3072'
LIFETIME_DAYS = 365
RENEW_DAYS = 30
# Microsoft's Certificate Request Agent, the EKU of the NDES RA certificates
CERTIFICATE_REQUEST_AGENT = ObjectIdentifier('1.3.6.1.4.1.311.20.2.1')
# RFC 5280 §5.3.1: the profile the RA served is gone
REMOVAL_REASON = 'cessationOfOperation'
# RFC 5280 §5.3.1: a second rotation replaced the previous RA, no pointer names it any more
DROPPED_REASON = 'superseded'

# Why a current RA is replaced, as the audit entry names it
REASONS = {
    'requested': 'rotation requested',
    'gone': 'its certificate is gone',
    'ca_changed': 'the CA certificate changed',
    'revoked': 'it was revoked',
    'expiring': f'less than {RENEW_DAYS} days remain',
    'expired': 'it has expired',
    'not_yet_valid': 'it is not yet valid',
    'unreadable': 'its key cannot be read',
}

# A key that may decrypt a request: role is 'current' or 'previous' (an RA), or 'ca'
Candidate = namedtuple('Candidate', 'key certificate role')


class RaUnavailable(RuntimeError):
    """No RA certificate can serve the profile: none valid and none could be issued."""


def subject_cn(profile):
    return f'SCEP RA {profile.name}'[:64]


def _fingerprint(ca_cert):
    return hashlib.sha256(ca_cert.public_bytes(serialization.Encoding.DER)).hexdigest()


def _profile_ca(profile):
    ca = CA.query.filter_by(refid=profile.ca_refid).first()
    if ca is None or not ca.crt:
        raise RaUnavailable(f"SCEP profile '{profile.name}': its CA has no certificate")
    return ca, x509.load_pem_x509_certificate(base64.b64decode(ca.crt))


def _signer(ca, ca_cert):
    """The signing key of *ca*, once it is known to be able to sign now."""
    from services.ca.ca_signing import CASigningMixin
    from services.hsm.ca_key_loader import get_ca_signing_key
    from utils.ca_signing_window import check_issuer_window

    CASigningMixin._check_ca_offline(ca)
    check_issuer_window(ca_cert)
    return get_ca_signing_key(ca)


def _issue(ca, ca_cert, key, common_name, ca_key=None):
    """An RA certificate for *key* signed by *ca* through its signing key, HSM included."""
    from services.est_key_generator import delegate_subject
    from services.policy_service import PolicyEvaluationService, PolicyViolation
    from utils.ca_pointer_extensions import add_ca_pointer_extensions
    from utils.ca_signing_window import clamp_not_after
    from utils.signing_hash import rsa_padding_for
    from utils.x509_aki import authority_key_identifier_from_issuer

    if ca_key is None:
        ca_key = _signer(ca, ca_cert)
    now = utc_now()  # one clock for both ends: the span is exact
    not_after = clamp_not_after(now + timedelta(days=LIFETIME_DAYS), ca_cert)
    builder = (
        x509.CertificateBuilder()
        .subject_name(delegate_subject(ca_cert.subject, common_name))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(cert_not_before(now))
        .not_valid_after(not_after)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(
            digital_signature=True, content_commitment=False, key_encipherment=True,
            data_encipherment=False, key_agreement=False, key_cert_sign=False, crl_sign=False,
            encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([CERTIFICATE_REQUEST_AGENT]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(authority_key_identifier_from_issuer(ca_cert), critical=False)
    )
    # CDP, AIA and CPS as on every certificate the CA issues: a client checks the RA's status
    builder = add_ca_pointer_extensions(builder, ca)
    # The CA key's own digest and signature rules; no issuance policy scopes an internal signer
    sign_hash, violations = PolicyEvaluationService.checked_signing_hash(
        [], ca_key, None, explicit=True, key_type=KEY_LABEL,
        context={'operation': 'issuance', 'ca_id': ca.id, 'subject': common_name})
    if violations:
        raise PolicyViolation('; '.join(violations))
    cert = builder.sign(ca_key, sign_hash, rsa_padding=rsa_padding_for(ca_key, sign_hash))
    return cert, not_after


def _certificate_row(ca, cert, key, not_after, common_name):
    from utils.key_codec import store_pem_bytes
    pem = cert.public_bytes(serialization.Encoding.PEM)
    return Certificate(
        refid=str(uuid.uuid4())[:8],
        descr=common_name,
        caref=ca.refid,
        crt=base64.b64encode(pem).decode(),
        prv=store_pem_bytes(key.private_bytes(serialization.Encoding.PEM,
                                              serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption())),
        cert_type='usr_cert',
        subject=cert.subject.rfc4514_string(),
        subject_cn=common_name,
        issuer=cert.issuer.rfc4514_string(),
        serial_number=str(cert.serial_number),
        valid_from=cert.not_valid_before_utc.replace(tzinfo=None),
        valid_to=not_after,
        source=SOURCE,
        created_by=ACTOR,
    )


def _named_row(link):
    """The Certificate row a pointer names, or None: the id alone may name another
    certificate on SQLite, so the row must be an RA holding the pointer's serial."""
    if link is None:
        return None
    row = db.session.get(Certificate, link.certificate_id)
    if row is None or row.source != SOURCE or row.serial_number != link.serial_number:
        return None
    return row


def _load(row):
    from utils.key_codec import load_pem_bytes
    key = serialization.load_pem_private_key(
        load_pem_bytes(row.prv, context=f'SCEP RA certificate {row.id}'), password=None)
    return key, x509.load_pem_x509_certificate(base64.b64decode(row.crt))


def _in_service(row):
    """(key, certificate) of an RA that may still decrypt and sign: not revoked (by its row
    or its serial's record), inside its validity, its key readable; else None."""
    from services.cert.issued_lookup import row_revoked
    now = utc_now()
    if row is None or row_revoked(row) or not row.crt or not row.prv:
        return None
    if row.valid_to is None or row.valid_to <= now or (row.valid_from and row.valid_from > now):
        return None
    try:
        return _load(row)
    except Exception as e:  # e.g. the master key changed without rotation
        logger.warning('SCEP RA certificate %s unreadable: %s', row.id, e)
        return None


def _current(link, ca, fingerprint, ca_cert):
    """((key, certificate), None) when the current RA serves as is, else (None, reason)."""
    from services.cert.issued_lookup import row_revoked
    from utils.ca_signing_window import clamp_not_after
    row = _named_row(link)
    if row is None:
        return None, 'gone'
    if link.issuer_fingerprint != fingerprint or row.caref != ca.refid:
        return None, 'ca_changed'
    if row_revoked(row):
        return None, 'revoked'
    now = utc_now()
    if row.valid_to is not None and row.valid_to <= now:
        return None, 'expired'
    if row.valid_from is not None and row.valid_from > now:
        return None, 'not_yet_valid'
    if row.valid_to is None or row.valid_to - now < timedelta(days=RENEW_DAYS):
        # Replaced only if a new one would outlive it: not under a CA ending as soon
        if row.valid_to is None or \
                clamp_not_after(now + timedelta(days=LIFETIME_DAYS), ca_cert) > row.valid_to:
            return None, 'expiring'
    pair = _in_service(row)
    return (pair, None) if pair is not None else (None, 'unreadable')


def _archive(row, serial) -> bool:
    """Archive the replaced RA if it still holds *serial* (still valid until it expires)."""
    from sqlalchemy.orm.attributes import set_committed_value
    done = db.session.execute(
        update(Certificate).where(Certificate.id == row.id, Certificate.serial_number == serial)
        .values(archived=True).execution_options(synchronize_session=False)).rowcount == 1
    if done:
        set_committed_value(row, 'archived', True)
    return done


def _demote(profile_id, link):
    """The current pointer becomes the previous one, replacing it (that RA is revoked once the
    rotation commits). A concurrent rotation's current fails the unique (profile, role) at the
    insert that follows, and its savepoint goes."""
    db.session.execute(delete(ScepRaCert).where(
        ScepRaCert.profile_id == profile_id, ScepRaCert.role == PREVIOUS)
        .execution_options(synchronize_session=False))
    db.session.execute(update(ScepRaCert).where(ScepRaCert.id == link.id)
                       .values(role=PREVIOUS).execution_options(synchronize_session=False))


def _stage_entry(action, profile, details, success=True, username=ACTOR):
    """Stage the audit entry in the caller's transaction: it commits or rolls back with the
    change it describes (named apart from the committing `_audit` helpers of the routes)."""
    from services.audit.staging import stage_audit_entry
    stage_audit_entry(action=action, resource_type='scep', resource_id=str(profile.id),
                      resource_name=profile.name, details=details, success=success,
                      username=username)


def ra_for_profile(profile, *, force=False, username=None):
    """(private key, certificate) of the profile's current RA, issued or replaced as needed.

    *force* replaces a usable one too (an administrator's rotation, audited under
    *username*). When a replacement cannot be issued, the current RA keeps serving while it
    is valid, with a warning; with none left, RaUnavailable. Two requests replacing it at once
    leave one current pointer: the loser reads the winner's.
    """
    ca, ca_cert = _profile_ca(profile)
    fingerprint = _fingerprint(ca_cert)
    link = ScepRaCert.query.filter_by(profile_id=profile.id, role=CURRENT).first()
    if force:
        reason = 'requested'
    else:
        pair, reason = _current(link, ca, fingerprint, ca_cert) if link is not None else (None, None)
        if pair is not None:
            return pair
    common_name = subject_cn(profile)
    try:
        # A CA that cannot sign, or whose subject cannot be copied, costs no RSA-3072 key generation
        from utils.request_names import refuse_copied_subject
        refuse_copied_subject(ca_cert.subject, 'The CA subject')
        ca_key = _signer(ca, ca_cert)
        key = key_algorithms.generate(KEY_LABEL)
        cert, not_after = _issue(ca, ca_cert, key, common_name, ca_key=ca_key)
    except Exception as e:
        return _keep_serving(profile, link, reason, e, force, username)
    from services.ca.ca_signing import IssuerWithdrawn
    previous = _named_row(link)
    previous_serial = previous.serial_number if previous is not None else None
    dropped = _named_row(ScepRaCert.query.filter_by(profile_id=profile.id, role=PREVIOUS).first()) \
        if link is not None else None
    try:
        with db.session.begin_nested():
            row = _certificate_row(ca, cert, key, not_after, common_name)
            db.session.add(row)
            db.session.flush()
            # A key pair UCM generated (BR 6.1.1.3); a lost race rolls it back with its row
            from models.generated_key import remember_generated_key
            remember_generated_key(key.public_key())
            if link is not None:
                _demote(profile.id, link)
            db.session.add(ScepRaCert(profile_id=profile.id, certificate_id=row.id,
                                      serial_number=row.serial_number, role=CURRENT,
                                      issuer_fingerprint=fingerprint, created_at=utc_now()))
            if previous is not None and not previous.revoked:
                _archive(previous, previous_serial)
            db.session.flush()  # a concurrent pointer fails here, before the audit entry is staged
            # The RA is an issuance of the CA; a lost race rolls the count back with it
            from utils.ca_serial_counter import next_ca_serial
            next_ca_serial(ca)
            details = (f'SCEP RA certificate {row.id} (serial {cert.serial_number}) issued, '
                       f'valid to {not_after}')
            if link is None:
                _stage_entry('scep_ra.issued', profile, details)
            else:
                details += f', replacing certificate {link.certificate_id}: {REASONS[reason]}'
                _stage_entry('scep_ra.rotate_now' if force else 'scep_ra.rotated', profile, details,
                             username=(username or ACTOR) if force else ACTOR)
        db.session.commit()
    except IssuerWithdrawn as e:  # while it signed: as a CA that could not sign at all
        return _keep_serving(profile, link, reason, e, force, username)
    except IntegrityError:  # the savepoint goes, the caller's transaction stays
        logger.info('SCEP RA of profile %s replaced by a concurrent request', profile.id)
        winner = ScepRaCert.query.filter_by(profile_id=profile.id, role=CURRENT).first()
        pair = _in_service(_named_row(winner)) if winner is not None else None
        if pair is None:
            raise RaUnavailable(f"SCEP profile '{profile.name}': the concurrent RA is not usable")
        return pair
    if dropped is not None:
        _revoke_dropped(profile, dropped)
    from services.webhook_service import emit_cert_issued, emit_cert_renewed
    announce = emit_cert_renewed if link is not None else emit_cert_issued
    announce(row.to_dict(), ca_refid=ca.refid, actor=ACTOR)
    logger.info('SCEP RA of profile %s issued, valid until %s', profile.id, not_after)
    return key, cert


def _revoke_dropped(profile, row):
    """No pointer names *row* any more: revoked while it is valid, so no RA of a profile stays
    valid out of its reach (a failure is logged, the new RA serves anyway)."""
    from services.cert.issued_lookup import row_revoked
    from services.cert_service import CertificateService
    if row_revoked(row) or (row.valid_to is not None and row.valid_to <= utc_now()):
        return
    try:
        CertificateService.revoke_certificate(cert_id=row.id, reason=DROPPED_REASON,
                                              username=ACTOR, revoke_related=False)
    except Exception:
        db.session.rollback()
        logger.warning('SCEP RA certificate %s of profile %s, replaced, was not revoked',
                       row.id, profile.id, exc_info=True)


def _keep_serving(profile, link, reason, error, force, username):
    """The current RA while it is valid, after a failed replacement; else RaUnavailable.
    A rotation asked for, or one forced by a revoked or unreadable RA, serves nothing old."""
    pair = None
    if link is not None and not force and reason in ('expiring', 'ca_changed'):
        pair = _in_service(_named_row(link))
    what = f"SCEP RA of profile '{profile.name}' could not be issued: {error}"
    kept = '; the current one keeps serving' if pair is not None else ''
    logger.warning('%s%s', what, kept)
    action = 'scep_ra.issued' if link is None else 'scep_ra.rotate_now' if force else 'scep_ra.rotated'
    try:
        if force or not _failure_audited_lately(profile, action):
            _stage_entry(action, profile, what + kept, success=False,
                         username=(username or ACTOR) if force else ACTOR)
            db.session.commit()
    except Exception:
        db.session.rollback()
        logger.warning('The failed SCEP RA issuance of profile %s was not audited', profile.id, exc_info=True)
    if pair is None:
        raise RaUnavailable(what) from error
    return pair


def _failure_audited_lately(profile, action):
    """An automatic failure is audited once an hour per profile, not on every request."""
    from models import AuditLog
    return db.session.query(AuditLog.id).filter(
        AuditLog.action == action, AuditLog.resource_type == 'scep',
        AuditLog.resource_id == str(profile.id), AuditLog.success.is_(False),
        AuditLog.timestamp >= utc_now() - timedelta(hours=1)).first() is not None


def decrypt_candidates(profile, ca=None):
    """The keys a request to this profile may be encrypted for, in the order to try them:
    the current RA, the previous one while it is valid and not revoked, then the CA when its
    key is local and RSA. A profile without RA has the CA alone. Nothing is issued here."""
    candidates = []
    if profile.ra_enabled:
        for role in (CURRENT, PREVIOUS):
            link = ScepRaCert.query.filter_by(profile_id=profile.id, role=role).first()
            pair = _in_service(_named_row(link))
            if pair is not None:
                candidates.append(Candidate(pair[0], pair[1], role))
    ca = ca or CA.query.filter_by(refid=profile.ca_refid).first()
    ca_pair = _ca_decrypting(ca)
    if ca_pair is not None:
        candidates.append(Candidate(ca_pair[0], ca_pair[1], 'ca'))
    return candidates


def _ca_decrypting(ca):
    """(key, certificate) of a CA whose key is held here and is RSA, else None."""
    if ca is None or not ca.crt or not ca.prv or getattr(ca, 'hsm_key_id', None):
        return None
    from services.hsm.ca_key_loader import bind_signature_scheme
    from utils.key_codec import load_pem_bytes
    try:
        key = serialization.load_pem_private_key(
            load_pem_bytes(ca.prv, context=f'SCEP CA {ca.id}'), password=None)
    except Exception as e:
        logger.warning('SCEP: the key of CA %s cannot be read: %s', ca.id, e)
        return None
    if not isinstance(key, rsa.RSAPrivateKey):
        return None
    return (bind_signature_scheme(key, ca.signature_scheme),
            x509.load_pem_x509_certificate(base64.b64decode(ca.crt)))


def revoke_for_removal(profile, username):
    """Revoke the RA certificates *profile* points at that are still valid (cessationOfOperation),
    before the profile goes; raises on the first that cannot be, the profile then stays. An RA
    no pointer names is normally revoked by the rotation that dropped it, but not always (a failed
    revocation there is only logged, a restore can leave rows unnamed): this does not reach it."""
    from services.cert.issued_lookup import row_revoked
    from services.cert_service import CertificateService
    now = utc_now()
    for link in ScepRaCert.query.filter_by(profile_id=profile.id).all():
        row = _named_row(link)
        if row is None or row_revoked(row) or (row.valid_to is not None and row.valid_to <= now):
            continue
        CertificateService.revoke_certificate(cert_id=row.id, reason=REMOVAL_REASON,
                                              username=username, revoke_related=False)
