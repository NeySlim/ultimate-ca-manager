"""Reissue a root whose serial is not positive under the same key (RFC 5280 §4.1.2.2).

The new certificate keeps the subject, the key (so the SKI) and the extensions of the old one
under a positive random serial; the old one is kept in ca_previous_certificates. What the key
signed before still verifies, except a certificate whose AKI names the old serial.
"""
import base64
import hashlib
import logging
import math
from typing import Optional

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from sqlalchemy.exc import IntegrityError

from models import CA, Certificate, db
from models.ca_previous_certificate import CAPreviousCertificate
from utils.dn_parse import common_names
from utils.datetime_utils import cert_not_before, to_naive_utc, utc_now

logger = logging.getLogger(__name__)

# What the preview names at most of the certificates citing the old serial; the count covers all of them
BOUND_NAMED = 100

class ReissueRefused(Exception):
    def __init__(self, message, status=409, details=None):
        super().__init__(message)
        self.message, self.status, self.details = message, status, details


def _load(der: bytes) -> x509.Certificate:
    # The process-wide filter of utils.ca_serial already quiets these serials
    return x509.load_der_x509_certificate(der)


def _current(ca: CA):
    """``(certificate, serial)`` of a CA this action applies to; ReissueRefused otherwise."""
    from utils.ca_serial import der_of_stored, serial_of_der
    from utils.cert_issuer import is_self_signed
    if not ca.crt:
        raise ReissueRefused('The CA has no certificate yet')
    der = der_of_stored(ca.crt)
    serial = serial_of_der(der) if der else None
    if serial is None or serial > 0:
        raise ReissueRefused('The CA certificate has a positive serial number: there is nothing to reissue')
    try:
        cert = _load(der)
    except ValueError:
        raise ReissueRefused('This version of UCM cannot read the CA certificate, so it cannot reissue it')
    if not ca.is_root or not is_self_signed(cert):
        raise ReissueRefused('This CA is not a self-signed root: it must be reissued by its parent CA')
    if not ca.has_private_key:
        raise ReissueRefused('UCM does not hold the key of this CA, so it cannot reissue its certificate')
    if ca.offline:
        raise ReissueRefused('The CA is offline; restore it before reissuing its certificate')
    if ca.revoked_in_chain:
        raise ReissueRefused('The CA is revoked; a revoked CA is not reissued')
    return cert, serial


def _cites_serial(crt, serial: int) -> bool:
    from utils.ca_serial import der_of_stored
    der = der_of_stored(crt)
    if not der:
        return False
    try:
        aki = _load(der).extensions.get_extension_for_class(x509.AuthorityKeyIdentifier).value
    except (ValueError, x509.ExtensionNotFound):
        return False
    return aki.authority_cert_serial_number == serial


def _bound_to_serial(ca: CA, serial: int):
    """``(kind, id, name)`` of the CAs, cross-certificates (id and name of the CA they certify) and
    certificates *ca* signed whose AKI names it by issuer and the old serial (RFC 5280 §4.2.1.1).
    A relying party that matches authorityCertSerialNumber chains them to the old certificate only."""
    from models.ca_cross_certificate import CACrossCertificate
    cas = CA.query.with_entities(CA.id, CA.descr, CA.crt).filter(CA.caref == ca.refid, CA.id != ca.id)
    crosses = (CACrossCertificate.query.join(CA, CA.id == CACrossCertificate.ca_id)
               .with_entities(CA.id, CA.descr, CACrossCertificate.crt)
               .filter(CACrossCertificate.issuer_caref == ca.refid))
    for kind, query in (('ca', cas.order_by(CA.id)), ('cross_certificate', crosses.order_by(CACrossCertificate.id))):
        for row_id, name, crt in query.all():
            if _cites_serial(crt, serial):
                yield kind, row_id, name
    rows = (Certificate.query.with_entities(Certificate.id, Certificate.descr, Certificate.subject_cn, Certificate.crt)
            .filter(Certificate.caref == ca.refid, Certificate.crt.isnot(None))
            .order_by(Certificate.id).yield_per(500))
    for row_id, descr, subject_cn, crt in rows:
        if _cites_serial(crt, serial):
            yield 'certificate', row_id, subject_cn or descr


def aki_serial_bound(ca: CA, serial: int) -> int:
    return sum(1 for _ in _bound_to_serial(ca, serial))


def _bound_preview(ca: CA, serial: int, name_certificates: bool) -> dict:
    """How many name the old serial, and the first of them; certificates only when the caller reads them."""
    count, named = 0, []
    for kind, row_id, name in _bound_to_serial(ca, serial):
        count += 1
        if len(named) < BOUND_NAMED and (name_certificates or kind != 'certificate'):
            named.append({'kind': kind, 'id': row_id, 'name': name})
    return {'aki_serial_bound': count, 'aki_serial_bound_items': named}


def _signing_hash(ca: CA, old: x509.Certificate, key, *, days=None, not_after=None, notify=True):
    """The hash the other signing paths take for this CA and key (policies, compliance profile):
    the old one while it is a SHA-2 they allow, never below the key's own; a SHA-1 or MD5
    is never kept. ReissueRefused (400) when the policies refuse the signature, or a validity of
    *days* ending at *not_after* (their cap, the key type horizons); a cap is never applied silently."""
    from services.policy_service import PolicyEvaluationService, key_label_for_public_key, normalize_digest
    from utils.issuance_defaults import digest_for_key, stronger_digest
    # Read as for a root creation: unscoped policies and the CA's own profile; the policies
    # scoped to this root bind the certificates it signs, not its own certificate
    import compliance_profiles
    policies = PolicyEvaluationService.applicable_policies(None, None, common_names(old.subject) or ca.common_name)
    own_profile = compliance_profiles.profile_of_ca(ca.id)
    if own_profile:
        own = compliance_profiles.profile_policy(own_profile)
        if own is not None and not any(getattr(p, 'name', None) == own.name for p in policies):
            policies = policies + [own]
    label = key_label_for_public_key(old.public_key())
    context = {'operation': 'ca_serial_reissue', 'subject': ca.common_name}
    if days is not None:
        _, granted, capped_by = PolicyEvaluationService.enforce_rules(
            policies, key_type=label, validity_days=days, context=context, notify=False)
        if capped_by and granted < days:
            raise ReissueRefused(f'Policy "{capped_by}" allows at most {granted} days: '
                                 'choose a shorter validity for the new certificate', status=400)
    preferred = stronger_digest(normalize_digest(old.signature_hash_algorithm), digest_for_key(key))
    sign_hash, violations = PolicyEvaluationService.checked_signing_hash(
        policies, key, preferred, explicit=False, key_type=label, context=context, validity_days=days,
        not_after=not_after.date() if not_after is not None else None, notify=notify)
    if violations:
        raise ReissueRefused('Policy violation: ' + '; '.join(violations), status=400)
    return sign_hash


def _signing_key(ca: CA, old: x509.Certificate):
    """The CA's key, refused unless it is the certificate's: a foreign key would sign a root
    that does not verify under its own public key."""
    from fips_mode import FipsRestricted
    from services.hsm.ca_key_loader import get_ca_signing_key
    from utils.key_match import certificate_matches_private_key
    try:
        key = get_ca_signing_key(ca)
    except FipsRestricted as e:
        raise ReissueRefused(str(e))
    except Exception as e:
        logger.warning("Key of CA %s (#%s) not loaded for the same-key reissue: %s", ca.descr, ca.id, e)
        raise ReissueRefused('UCM cannot load the key of this CA')
    if not certificate_matches_private_key(old, key):
        raise ReissueRefused("The key UCM holds for this CA is not the certificate's key: nothing was reissued")
    return key


def remaining_days(not_after, now) -> int:
    """Whole days a validity ending at *not_after* still spans, rounded up (as the POST counts)."""
    return math.ceil((not_after - now).total_seconds() / 86400)


def preview(ca: CA, *, name_certificates: bool = False) -> dict:
    """What the reissue would do, read only: refusal, or the old serial, the signature hash and
    what still names the old serial."""
    try:
        cert, serial = _current(ca)
        key = _signing_key(ca, cert)
        sign_hash = _signing_hash(ca, cert, key, notify=False)
    except ReissueRefused as e:
        return {'eligible': False, 'reason': e.message, 'old_serial': None,
                'aki_serial_bound': 0, 'aki_serial_bound_items': []}
    # The default keeps the remaining validity: say beforehand what the POST would refuse
    now = utc_now()
    end = to_naive_utc(cert.not_valid_after_utc)
    if end <= now:
        keep_refused = 'The CA certificate has expired: choose a validity for the new certificate'
    else:
        try:
            _signing_hash(ca, cert, key, days=remaining_days(end, now), not_after=end, notify=False)
            keep_refused = None
        except ReissueRefused as e:
            keep_refused = e.message
    return {
        'eligible': True, 'reason': None, 'old_serial': str(serial),
        'remaining_validity_refused': keep_refused,
        'signature_hash': sign_hash.name if sign_hash is not None else None,
        'valid_to': cert.not_valid_after_utc.isoformat(),
        'issued_certificates': Certificate.query.filter_by(caref=ca.refid).count(),
        **_bound_preview(ca, serial, name_certificates),
    }


def validity_from(value) -> Optional[int]:
    """Days asked for, None for the remaining validity; ValueError for anything else."""
    if value is None or value == '':
        return None
    from utils.validity import days_rule, validity_days_in_range
    if isinstance(value, bool) or not isinstance(value, int) or not validity_days_in_range(value):
        raise ValueError(f'validity_days must be a whole number of days ({days_rule()})')
    return value


def _rebuilt_extensions(old: x509.Certificate, new_serial: int):
    """The old extensions in their order; an AKI naming the old serial names the new one."""
    for ext in old.extensions:
        value = ext.value
        if isinstance(value, x509.AuthorityKeyIdentifier) and value.authority_cert_serial_number is not None:
            value = x509.AuthorityKeyIdentifier(value.key_identifier, value.authority_cert_issuer, new_serial)
        yield value, ext.critical


def reissue(ca: CA, username: str = 'system', *, validity_days: Optional[int] = None,
            acknowledge_aki: bool = False) -> CAPreviousCertificate:
    """Sign the replacement, keep the old certificate and switch the CA over; commits."""
    from utils.signing_hash import rsa_padding_for

    old, serial = _current(ca)
    bound = aki_serial_bound(ca, serial)
    if bound and not acknowledge_aki:
        raise ReissueRefused(
            f'{bound} certificate(s) issued by this CA name it by its old serial number in their '
            'authority key identifier: they will keep chaining to the old certificate only. '
            'Confirm to reissue anyway.', details={'aki_serial_bound': bound})

    now = utc_now()
    from utils.validity import SECONDS_PER_DAY, ValidityOutOfRange, end_after
    try:
        # Days accepted at the route's clock still end before 9999-12-31T23:59:59Z at this one
        not_after = (end_after(now, validity_days * SECONDS_PER_DAY) if validity_days
                     else to_naive_utc(old.not_valid_after_utc))
    except ValidityOutOfRange as e:
        raise ReissueRefused(str(e), 400) from e
    if not_after <= now:
        raise ReissueRefused('The CA certificate has expired: choose a validity for the new certificate')

    from utils.request_names import subject_encoding_error
    err = subject_encoding_error(old.subject, kept=True)
    if err:
        raise ReissueRefused(f'The CA subject cannot be copied: {err}', 400)
    new_serial = x509.random_serial_number()
    builder = (x509.CertificateBuilder()
               .subject_name(old.subject).issuer_name(old.subject).public_key(old.public_key())
               .serial_number(new_serial).not_valid_before(cert_not_before(now)).not_valid_after(not_after))
    for value, critical in _rebuilt_extensions(old, new_serial):
        builder = builder.add_extension(value, critical=critical)
    key = _signing_key(ca, old)
    days = validity_days or remaining_days(not_after, now)
    digest = _signing_hash(ca, old, key, days=days, not_after=not_after)
    new = builder.sign(private_key=key, algorithm=digest, rsa_padding=rsa_padding_for(key, digest))

    old_der = old.public_bytes(serialization.Encoding.DER)
    previous = CAPreviousCertificate(
        ca_id=ca.id, crt=base64.b64encode(old.public_bytes(serialization.Encoding.PEM)).decode(),
        fingerprint_sha256=hashlib.sha256(old_der).hexdigest(), serial_number=str(serial),
        issuer=old.issuer.rfc4514_string(),
        valid_from=to_naive_utc(old.not_valid_before_utc), valid_to=to_naive_utc(old.not_valid_after_utc),
        reason='serial_reissue', replaced_at=now, replaced_by=username)
    # The unique fingerprint fires at this flush (a racing reissue, a row already kept), not at the commit
    try:
        db.session.add(previous)
        db.session.flush()
        # Compare and swap: a second reissue racing this one finds the certificate changed
        changed = CA.query.filter(CA.id == ca.id, CA.crt == ca.crt).update({
            CA.crt: base64.b64encode(new.public_bytes(serialization.Encoding.PEM)).decode(),
            CA.serial_number: str(new_serial),
            CA.valid_from: to_naive_utc(new.not_valid_before_utc),
            CA.valid_to: to_naive_utc(new.not_valid_after_utc),
        }, synchronize_session=False)
        if changed != 1:
            db.session.rollback()
            raise ReissueRefused('The CA certificate changed meanwhile; reload the CA and try again')
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ReissueRefused('This certificate was already reissued; reload the CA')
    db.session.refresh(ca)
    from models.ca import clear_request_caches
    clear_request_caches()
    logger.info("CA %s (#%s) reissued under serial %x, replacing serial %s", ca.descr, ca.id, new_serial, serial)
    return previous
