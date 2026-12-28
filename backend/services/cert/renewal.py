"""In-place renewal of a certificate whose private key the server holds.

One routine serves the renew route, the bulk route, the scheduler and the
execution of an approved renewal: the row keeps its id and refid, gets a new
serial, and the serial it replaces is recorded as superseded in the same
commit. A device-held key renews through its enrollment protocol.
"""
import json
import logging
from base64 import b64decode, b64encode
from datetime import timedelta

import cryptography.x509 as x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import ExtensionOID
from sqlalchemy import select
from sqlalchemy.exc import InvalidRequestError, SQLAlchemyError

from models import db, CA, Certificate, RevokedSerial, SystemConfig
from models.ca import cached_scope
from security.encryption import encrypt_private_key
from services.file_regen_service import mirror_private_key
from utils.dn_parse import common_names
from utils.key_codec import eddsa_key_name, load_pem_bytes, private_key_to_pem
from utils import key_algorithms
from utils.key_algorithms import (
    family_for_public_key,
    generate_ec,
    generate_rsa,
    key_algo_for_public_key,
    label_for_public_key,
)
from utils.key_type import validate_enrollment_public_key
import fips_mode
from fips_mode import FipsRestricted
from utils.eku_validation import add_ocsp_nocheck_if_responder
from utils.signing_ca import chain_refusal
from utils import no_expiry as no_expiry_mod
from utils.validity import (DEFAULT_CERTIFICATE_VALIDITY_DAYS, MIN_VALIDITY_SECONDS, NO_EXPIRY_TEXT,
                            SECONDS_PER_DAY, bounded_end, is_no_expiry, seconds_before_no_expiry)
from utils.x509_aki import authority_key_identifier_from_issuer
from utils.ca_pointer_extensions import (NO_REV_AVAIL_OID, ShortLivedMustStaple, add_ca_pointer_extensions,
                                         apply_short_lived)
from utils.qc_statements import carried_policy_oids, reserved_oids_of, template_policy_oids
from utils.leaf_key_usage import constrain_builder_key_usage
from utils.spki_digest import certificate_key_sha256
from utils.datetime_utils import CERT_NOT_BEFORE_SKEW, cert_not_before, utc_isoformat, utc_now
from utils.serial_format import canonical_serial
from utils.ca_signing_window import IssuerWindowError, check_issuer_window, clamp_not_after
from utils.db_transaction import commit_or_rollback
from services.ca.ca_signing import IssuerWithdrawn
from services.cert.unique_subject import SubjectTaken, lock_issuers, refuse_taken_subject
from utils.ca_serial_counter import next_ca_serial
from utils.file_naming import cert_cert_path, cert_key_path
from utils.upn_san import extract_upns_from_san_list
from utils import notices as notices_mod
from utils.signature_watch import rehearsing
from utils.signing_hash import rsa_padding_for
from utils.related_cert import RELATED_CERT_EXTENSION_OID

from utils.issuance_defaults import log_renewal_digest, renewal_digest

logger = logging.getLogger(__name__)


_SCT_LIST_OID = x509.ObjectIdentifier('1.3.6.1.4.1.11129.2.4.2')
_ISSUER_OWNED_EXTENSION_OIDS = frozenset({
    ExtensionOID.AUTHORITY_KEY_IDENTIFIER,
    ExtensionOID.SUBJECT_KEY_IDENTIFIER,
    ExtensionOID.CRL_DISTRIBUTION_POINTS,
    ExtensionOID.AUTHORITY_INFORMATION_ACCESS,
    ExtensionOID.CERTIFICATE_POLICIES,
    _SCT_LIST_OID,
    RELATED_CERT_EXTENSION_OID,  # recomputed: A's hash changes when A is renewed
    NO_REV_AVAIL_OID,  # RFC 9608: follows the renewed window, not the original's
})

REVOKED_REFUSAL = 'Cannot renew a revoked certificate. Issue a new certificate instead.'

# How long the CRL keeps a superseded serial whose expiry is unknown
_SUPERSEDED_FALLBACK = timedelta(days=365)


# ``related_to`` of a member naming the A its row links to, as re-read under its lock
CURRENT_RELATED = object()

# ``known_serial`` default: the caller passes nothing, the instance's own
# serial is the reference (None is a real value: a row that gained a serial
# meanwhile was renewed)
SERIAL_UNSET = object()


def _overtaken(what: str, trigger: str) -> 'RenewalError':
    """The 409 of a renewal another request overtook: the next attempt reads the new state."""
    return RenewalError(_retry_message(what, trigger), 409, overtaken=True)


def _renewed_meanwhile(trigger: str) -> 'RenewalError':
    return _overtaken('Certificate was renewed by another request', trigger)


def _retry_message(what: str, trigger: str) -> str:
    """The 409 message: the retry advice is for an operator, not a batch."""
    return what if trigger == 'auto' else f'{what}; reload it and retry'


class RenewalError(Exception):
    """A renewal refused or failed: ``status`` is the HTTP code to answer,
    ``problem_type`` the FIPS problem type when FIPS mode refused it, ``overtaken``
    True when another request changed the row or its pair meanwhile (a retry may pass),
    ``of_related`` True when it is the other member of the pair that is refused."""

    def __init__(self, message: str, status: int = 400, problem_type=None, overtaken=False, of_related=False):
        super().__init__(message)
        self.message = str(message)
        self.status = int(status)
        self.problem_type = problem_type
        self.overtaken = bool(overtaken)
        self.of_related = bool(of_related)

    def __str__(self) -> str:
        return self.message

    @classmethod
    def from_fips(cls, exc: FipsRestricted) -> 'RenewalError':
        return cls(str(exc), 400, problem_type=fips_mode.PROBLEM_TYPE)


def resolve_issuing_ca(cert: Certificate) -> 'CA | None':
    """Find the CA that signed ``cert``: by refid, else by signature.

    Names alone used to decide (subject, then the issuer's Common Name
    among every CA): a homonymous CA after a rotation, or a local CA merely
    sharing the CN of an external issuer, re-signed the certificate. The
    CAs carrying the issuer's name are tried first, then every other, and
    only the one whose key verifies the certificate's signature qualifies.
    """
    if cert.caref:
        by_refid = CA.query.filter_by(refid=cert.caref).first()
        if by_refid is not None:
            return by_refid
    if not cert.crt:
        return
    try:
        leaf = x509.load_pem_x509_certificate(b64decode(cert.crt))
    except Exception:
        return
    from utils.cert_issuer import authority_key_identifier_hex, certificate_signed_by, self_signed_first
    named = self_signed_first(CA.query.filter(CA.subject == cert.issuer).order_by(CA.id).all()) if cert.issuer else []
    others = self_signed_first([c for c in CA.query.order_by(CA.id).all() if c not in named])
    leaf_aki = authority_key_identifier_hex(leaf)
    verified = []
    for candidate in named + others:
        if not candidate.crt:
            continue
        try:
            ca_cert = x509.load_pem_x509_certificate(b64decode(candidate.crt))
            if certificate_signed_by(leaf, ca_cert):
                verified.append((candidate, ca_cert))
        except Exception:
            continue
    if not verified:
        return
    # Several CA records for one key (a cross-signed or re-issued CA): the
    # one whose SKI the certificate names as its AKI is the real issuer
    if leaf_aki:
        for candidate, ca_cert in verified:
            try:
                ski = ca_cert.extensions.get_extension_for_oid(
                    ExtensionOID.SUBJECT_KEY_IDENTIFIER).value.key_identifier
            except x509.ExtensionNotFound:  # without its SKI a CA cannot be the one the AKI names
                continue
            if ski.hex(':').upper() == str(leaf_aki).upper():
                return candidate
    return verified[0][0]


INTERNAL_SIGNERS = {
    'scep_ra': 'An RA certificate is renewed from its SCEP profile (Renew RA certificate), '
               'with a new key, not in place',
    'est_key_generator': 'The EST key generator certificate is replaced by UCM with a new key '
                         'when needed, not renewed in place',
}


def check_renewable(cert: Certificate, trigger: str = 'manual') -> None:
    """Raise :class:`RenewalError` when ``cert`` cannot be renewed at all
    (no certificate, revoked, issued by a Microsoft CA, key not held by the
    server, key type closed by FIPS, stored certificate unreadable, SAN types
    its template refuses), in that order. Shared by the renewal itself, the
    routes and the scheduler, which check it before queueing a renewal for
    approval: a request no renewal could honour must not wait for an approver.
    ``trigger`` words the refusal of a row renewed since it was read."""
    if not cert.crt:
        raise RenewalError('Certificate data not available', 400)
    # Any revocation, a suspension included: renewing would hand back a good serial
    if cert.revoked:
        raise RenewalError(REVOKED_REFUSAL, 409)
    # The record outlives the row: a row left unrevoked beside it renews nothing
    _refuse_recorded_revocation(cert, None, trigger)
    if cert.source == 'msca':
        raise RenewalError('Microsoft CA certificates must be renewed through the AD CS connector', 400)
    # Replaced by UCM with a new key and its pointer moved: an in-place renewal would bypass both
    if cert.source in INTERNAL_SIGNERS:
        raise RenewalError(INTERNAL_SIGNERS[cert.source], 409)

    if not cert.prv:
        # The key lives on the device (SCEP, EST, WSTEP, ACME enrolment,
        # certificate imported without its key): a certificate re-signed
        # here could never reach it, and superseding the serial the device
        # still presents only got that device refused by OCSP and the CRL
        raise RenewalError(
            'The server does not hold the private key of this certificate; '
            'renew it through its enrollment protocol, sign a new request or '
            'issue a new certificate',
            409,
        )

    # Read from the stored type, before the certificate's key is ever loaded
    if fips_mode.enabled():
        alg = key_algorithms.get(cert.key_algo)
        name = alg.display if alg else _stored_eddsa_name(cert)
        if name in ('Ed25519', 'Ed448'):
            try:
                fips_mode.refuse_unless_approved(name.upper(), f'{name} key of certificate {cert.id}')
            except FipsRestricted as e:
                raise RenewalError.from_fips(e) from e

    # After the refusals above, before the first decoding of the certificate below
    refusal = _strict_refusal(cert)
    if refusal is not None:
        raise refusal
    if _stored(cert) is None:
        raise _unreadable(cert.id, False, link=cert.related_certificate_id is not None)

    # The template's SAN types bind the renewed names as they bound the issuance
    template_id = getattr(cert, 'template_id', None)
    if template_id:
        from models.certificate_template import CertificateTemplate
        from services.template_service import allowed_san_types, san_type_of, san_type_refusal
        template = db.session.get(CertificateTemplate, template_id)
        allowed = allowed_san_types(template) if template is not None else None
        if allowed is not None:
            try:
                names = x509.load_pem_x509_certificate(b64decode(cert.crt)).extensions \
                    .get_extension_for_class(x509.SubjectAlternativeName).value
            except x509.ExtensionNotFound:  # a certificate without SAN carries no SAN type
                names = []
            refusal = san_type_refusal(allowed, [san_type_of(n) for n in names], template.name)
            if refusal:
                raise RenewalError(f'Policy violation: {refusal}', 400)


def _refuse_recorded_revocation(cert: Certificate, ca, trigger: str) -> None:
    """Refuse ``cert`` when a record revokes the serial it was read with. A renewal that
    committed since records that serial as superseded: only the serial the row carries
    now is revoked by its record, an older one was renewed meanwhile."""
    from services.cert.issued_lookup import row_persisted_revocation
    if row_persisted_revocation(cert, ca) is None:
        return
    stored = db.session.query(Certificate.serial_number).filter(Certificate.id == cert.id).first()
    if stored is None:
        raise RenewalError('Certificate no longer exists', 404)
    if stored[0] != cert.serial_number:
        raise _renewed_meanwhile(trigger)
    raise RenewalError(REVOKED_REFUSAL, 409)


def _stored_eddsa_name(cert: Certificate):
    try:
        return eddsa_key_name(load_pem_bytes(cert.prv, context=f'certificate {cert.id}'))
    except ValueError:
        return None


@cached_scope
def renew_certificate_in_place(cert: Certificate, ca=None, *, username: str = 'system',
                               actor_user_id=None, rekey: bool = True, regenerate_crl: bool = True,
                               trigger: str = 'manual', known_serial=SERIAL_UNSET,
                               validity_days=None, validity_seconds=None) -> dict:
    """Renew ``cert`` in place and commit; raise :class:`RenewalError` with
    the session rolled back when it cannot be. ``known_serial`` is the serial
    the caller decided on (default: the one ``cert`` carries). The other member
    of a related pair is renewed with it, A first, in the same commit. *validity_seconds*
    (#477) wins over *validity_days*; neither keeps the original's duration."""
    try:
        # The caller's view, taken before judging a partner's link re-reads this very row
        try:
            known_serial = cert.serial_number if known_serial is SERIAL_UNSET else known_serial
            was_archived = bool(cert.archived)
        except InvalidRequestError as e:  # deleted since the caller read it
            raise RenewalError('Certificate no longer exists', 404) from e
        members, linked = _linked_members(cert)
        # Read before a row takes its new certificate: the replaced ones prove the entity
        previous = [(m, _stored(m)) for m in members]
        pair = len(members) == 2
        staged_all, renewed_a = [], None
        for index, member in enumerate(members):
            is_cert = member is cert
            # B names A as renewed a moment ago; any other member the A its locked row hashes
            related_to = renewed_a if pair and index == 1 else CURRENT_RELATED
            try:
                staged_member = _stage_renewal(
                    member, ca if is_cert else None, rekey=rekey, trigger=trigger,
                    known_serial=known_serial if is_cert else SERIAL_UNSET,
                    was_archived=was_archived if is_cert else None,
                    link=members[1 - index].id if pair else linked,
                    validity_days=validity_days, validity_seconds=validity_seconds,
                    related_to=related_to,
                    precheck=lambda signer, issued: _refuse_taken(
                        signer, issued, members, trigger, username, locked=False,
                        previous=previous))
            except RenewalError as e:
                if is_cert:
                    raise
                raise RenewalError(f'Related certificate {member.id}: {e.message}', e.status,
                                   e.problem_type, e.overtaken, of_related=True) from e
            if pair and index == 0:
                renewed_a = x509.load_pem_x509_certificate(staged_member['cert_pem'])
            staged_all.append(staged_member)
        if not pair and staged_all[0]['related_to'] is None:
            # Renewed alone and naming none: the row leaves its pair, as its certificate has
            from services.cert.related_pair import leave_pair
            leave_pair(staged_all[0]['cert'])
        # A renewal is an issuance, counted in its commit; the CA rows (twins' lowest records
        # included) are locked last, after every certificate row written, all in id order
        try:
            db.session.flush()
        except SQLAlchemyError as e:
            logger.error(f'Failed to renew certificate {cert.id}: {e}', exc_info=True)
            raise RenewalError('Failed to renew certificate', 500) from e
        lock_issuers([s['ca'] for s in staged_all])
        for s in sorted(staged_all, key=lambda s: s['ca'].id):
            try:
                next_ca_serial(s['ca'])
            except IssuerWithdrawn as e:
                raise RenewalError(str(e), 409, of_related=s['cert'].id != cert.id) from e
        # The renewed row is the same entity (RFC 5280 §4.1.2.6), and so is its pair partner
        rows = [s['cert'] for s in staged_all]
        for s in staged_all:
            try:
                _refuse_taken(s['ca'], x509.load_pem_x509_certificate(s['cert_pem']), rows, trigger, username,
                              previous=previous)
            except RenewalError as e:
                e.of_related = s['cert'].id != cert.id
                raise
    except Exception:
        db.session.rollback()
        raise
    staged = staged_all[members.index(cert)]
    cert_id = staged['cert_id']
    if not commit_or_rollback(logger, f'Failed to renew certificate {cert_id}'):
        raise RenewalError('Failed to renew certificate', 500)

    others = [s for s in staged_all if s is not staged]
    outcome = {
        'cert_id': cert_id,
        'old_serial': staged['old_serial'],
        'new_serial': staged['new_serial'],
        'valid_from': utc_isoformat(staged['valid_from']),
        'valid_to': utc_isoformat(staged['valid_to']),
        'ca_id': staged['ca_id'],
        'ca_refid': staged['ca_refid'],
        'rekeyed': bool(rekey),
        # A partner's dropped extension is said too: the caller renewed that member as well
        'notices': staged['notices'] + [s['dropped'] for s in others if s['dropped']],
        'related': [{'cert_id': s['cert_id'], 'ca_id': s['ca_id'], 'new_serial': s['new_serial']}
                    for s in others],
    }
    crl_done = set()
    for s in [staged] + others:
        issuer = current_issuer(s['cert_id'])
        listed = not s['old_unlisted']
        _after_commit(s['cert'], issuer, s, username=username, actor_user_id=actor_user_id,
                      rekey=rekey, regenerate_crl=regenerate_crl and listed and issuer is not None
                      and issuer[0] not in crl_done, trigger=trigger)
        if issuer is not None and listed:
            crl_done.add(issuer[0])
    return outcome


def rehearsed_members(cert, *, rekey, trigger, validity_days=None, validity_seconds=None) -> list:
    """``(certificate, its CA, stage)`` for *cert*, then for the other member of its pair: *stage* goes
    through the checks of its renewal up to the signature (``services.approval_terms``)."""
    members, linked = _linked_members(cert)
    anchor = _stored(members[0]) if len(members) == 2 else None

    def stage_of(index, member):
        # B names A whatever A is: its renewal gives it a new one
        return lambda: _stage_renewal(
            member, None, rekey=rekey, trigger=trigger, known_serial=SERIAL_UNSET,
            link=members[1 - index].id if anchor is not None else linked,
            validity_days=validity_days, validity_seconds=validity_seconds,
            related_to=anchor if index == 1 else CURRENT_RELATED)
    found = [(member is not cert, _stored(member), resolve_issuing_ca(member), stage_of(i, member))
             for i, member in enumerate(members)]
    return [entry[1:] for entry in sorted(found, key=lambda entry: entry[0])]


def current_issuer(cert_id):
    """``(id, refid, cdp_enabled)`` of the CA the certificate row names now, read as plain
    values: once committed, the record it was signed under may have been merged away."""
    try:
        row = db.session.execute(
            select(CA.id, CA.refid, CA.cdp_enabled)
            .join(Certificate, Certificate.caref == CA.refid)
            .where(Certificate.id == cert_id)).first()
    except SQLAlchemyError as e:
        db.session.rollback()
        logger.warning(f"Issuer of renewed certificate {cert_id} not read: {e}")
        return None
    return tuple(row) if row is not None else None


def _refuse_taken(ca, issued, rows, trigger, username, locked=True, previous=()):
    """RFC 5280 §4.1.2.6: the renewed rows are the same entity; another one's subject is a 409."""
    try:
        refuse_taken_subject(ca, issued, own=rows, source=f'renewal ({trigger})', requester=username,
                             locked=locked, previous=previous)
    except SubjectTaken as e:
        raise RenewalError(f'{e.audited[:1].upper()}{e.audited[1:]}, issued by this CA to '
                           'another entity: the CA requires a unique subject', 409) from e


def _stored(row):
    try:
        return x509.load_pem_x509_certificate(b64decode(row.crt)) if row.crt else None
    except (ValueError, InvalidRequestError):  # unreadable or deleted: check_renewable answers
        return None


def _renewal_members(cert):
    """``[cert]``, or both members of its related pair with A first. A partner whose key
    the server does not hold (enrolled by a device) renews through its own protocol, never
    here; an archived one (superseded) is not renewed at all. Refused (RenewalError, 409) when a
    member cannot be read."""
    return _linked_members(cert)[0]


def _linked_members(cert):
    """The members, and the stored link of ``cert`` they were chosen on: _reread refuses
    the renewal when a newer B has taken the certificate since."""
    from services.cert.related_pair import anchor_first
    try:
        # The stored link, not the caller's copy: a newer B may have taken this certificate
        linked = db.session.scalar(
            select(Certificate.related_certificate_id).where(Certificate.id == cert.id))
        partner = _as_stored(linked) if linked else None
    except InvalidRequestError:  # deleted since the caller read it: _reread answers 404
        return [cert], None
    if (partner is None or partner.related_certificate_id != cert.id or partner.archived
            or not cert.crt or not partner.crt or not partner.prv):
        return [cert], linked
    from services.cert.issued_lookup import row_revoked
    if row_revoked(partner):  # by its row or by the record of its serial
        return [cert], linked
    _refuse_unreadable(partner, related=True)
    _refuse_unreadable(cert)
    return list(anchor_first(cert, partner)), linked


def _refuse_unreadable(row, related=False):
    """Refuse, naming *row*, when its certificate or its RelatedCertificate extension cannot be
    read: a corrupt row never unlinks a pair in silence."""
    from services.cert.related_pair import row_certificate
    from utils.related_cert import read_related_certificate
    refusal = _strict_refusal(row, related)
    if refusal is not None:  # its reason, not the link a stricter reader cannot see
        raise refusal
    try:
        certificate = row_certificate(row)
        if certificate is not None:
            read_related_certificate(certificate)
    except ValueError as e:  # RelatedCertError included
        raise _unreadable(row.id, related) from e


def _strict_refusal(row, related=False) -> 'RenewalError | None':
    """Refusal of a stored certificate whose renewal would reproduce what strict readers
    refuse, read on the DER; an empty subjectAltName alone is dropped by _builder."""
    from utils.strict_readers import certificate_defects
    try:
        defects = certificate_defects(x509.load_pem_x509_certificate(b64decode(row.crt)).public_bytes(
            serialization.Encoding.DER)) if row.crt else None
    except ValueError:
        defects = _pem_defects(row.crt)
    if not defects:
        return None
    what = f'Related certificate {row.id}' if related else f'Certificate {row.id}'
    if defects.subject:
        label, string_type = defects.subject[0]
        reason = (f'its subject {label} is not ASCII (IA5String)' if string_type == 'IA5String'
                  else f'its subject {label} is off the PrintableString alphabet')
    elif defects.san:
        kind, value = defects.san[0]
        reason = f'its subjectAltName {kind} {value!r} is not ASCII (IA5String)'
    elif defects.empty_san and defects.empty_subject:
        return RenewalError(f'{what} cannot be renewed: its subjectAltName and its subject are '
                            'both empty (RFC 5280 section 4.2.1.6)', 400, of_related=related)
    else:
        return None
    return RenewalError(f'{what} cannot be renewed: {reason}, which strict readers refuse; '
                        'issue a new certificate with an ASCII value instead', 400, of_related=related)


def _pem_defects(crt):
    """Defects of a stored certificate pyca cannot load, read from its PEM."""
    from utils.strict_readers import certificate_defects
    try:
        pem = b64decode(crt).decode('ascii')
        body = ''.join(line for line in pem.splitlines() if line and not line.startswith('-----'))
        return certificate_defects(b64decode(body))
    except (ValueError, UnicodeDecodeError):
        return None


def _unreadable(row_id, related, link=True) -> 'RenewalError':
    what = f'Related certificate {row_id}' if related else f'Certificate {row_id}'
    if not link:
        return RenewalError(f'{what} cannot be read: the renewal is refused', 409, of_related=related)
    return RenewalError(f'{what} cannot be read: renewing would drop its RFC 9763 link, so the '
                        f'renewal is refused', 409, of_related=related)


def _as_stored(row_id):
    """The row as the database holds it now, None once deleted: one the session kept may have
    been renewed or revoked since, and its revocation is judged on the serial it carries now."""
    return db.session.get(Certificate, row_id, populate_existing=True)


def renewal_partner(cert):
    """The other member of the pair renewed with ``cert``, None when it renews alone."""
    return next((m for m in _renewal_members(cert) if m is not cert), None)


def _current_related(row):
    """The certificate A that *row*'s RelatedCertificate extension hashes, None when none is
    named (RFC 9763 §4.1): see :func:`_named_related`."""
    return _named_related(row)[0]


def _named_related(row):
    """``(A, why)``: the A *row*'s extension hashes (RFC 9763 §4.1) while held, valid, unrevoked and
    unarchived, else None and why it is no longer named (None: the original named nothing).
    Refused when that extension, or a linked row that could hold A, cannot be read."""
    from services.cert.related_pair import row_certificate
    from utils import related_cert
    try:
        if not row.crt:
            return None, None
        row_id, linked_id = row.id, row.related_certificate_id
    except InvalidRequestError:  # deleted since the caller read it: _reread answers 404
        return None, None
    try:
        original = x509.load_pem_x509_certificate(b64decode(row.crt))
    except ValueError as e:  # binascii.Error included: the row itself is unreadable
        raise _unreadable(row_id, False, link=linked_id is not None) from e
    try:
        if related_cert.read_related_certificate(original) is None:
            return None, None
    except related_cert.RelatedCertError as e:  # an unreadable hash: refused, not dropped
        raise _unreadable(row_id, False) from e
    a_row = _row_named_by(original, row_id, linked_id)
    if a_row is None:
        return None, 'has been replaced or removed'
    if a_row.archived:
        return None, 'is archived'
    from services.cert.issued_lookup import row_revoked
    if row_revoked(a_row):  # by its row or by the record of its serial
        return None, 'has been revoked'
    cert_a = row_certificate(a_row)
    if cert_a.not_valid_after_utc.replace(tzinfo=None) < utc_now():
        return None, 'has expired'
    return cert_a, None


def _row_named_by(original, row_id, linked_id):
    """The row, as stored now, holding the certificate *original*'s extension hashes (RFC 9763
    §4.1): the linked row, else a row linked to *row_id*. One unreadable refuses the renewal."""
    from services.cert.related_pair import row_certificate
    from utils.related_cert import references

    def hashed(candidate):
        try:
            return bool(candidate.crt) and references(original, row_certificate(candidate))
        except ValueError as e:  # it may be the one hashed: never read as "not named"
            raise _unreadable(candidate.id, True) from e

    if linked_id:
        linked = _as_stored(linked_id)
        if linked is not None and hashed(linked):
            return linked
    linking = (Certificate.query.populate_existing()
               .filter(Certificate.related_certificate_id == row_id).order_by(Certificate.id).all())
    return next((c for c in linking if hashed(c)), None)


def _stage_renewal(cert, ca, *, rekey, trigger, known_serial, validity_days, related_to=None,
                   precheck=None, was_archived=None, link=SERIAL_UNSET, validity_seconds=None) -> dict:
    """Every check, the signature and the writes, left uncommitted; *related_to*
    is the certificate A the renewed one names (RFC 9763), CURRENT_RELATED to read it
    from the locked row, *link* the row the members were chosen on."""
    cert = _reread(cert, known_serial, trigger, was_archived, link)
    dropped = None
    if related_to is CURRENT_RELATED:
        related_to, why = _named_related(cert)
        dropped = why and notices_mod.related_certificate_dropped(cert.id, why)
    check_renewable(cert, trigger)
    ca, ca_cert, ca_key = _signing_ca(cert, ca, trigger)

    original = x509.load_pem_x509_certificate(b64decode(cert.crt))
    public_key = original.public_key()
    _check_key(public_key, rekey)

    seconds = _requested_seconds(original, validity_days, validity_seconds)
    # A certificate without expiry renews without expiry unless a duration is asked (#497)
    no_expiry = validity_days is None and validity_seconds is None and is_no_expiry(original.not_valid_after_utc)
    if no_expiry:
        refusal = no_expiry_mod.issuer_refusal(ca_cert.not_valid_after_utc, ca)
        if refusal:
            raise RenewalError(f'Cannot renew without expiry: {refusal}', 400)
    sign_hash, granted, notices = _apply_policies(cert, ca, ca_key, original, seconds,
                                                  pq_hybrid=related_to is not None)
    if no_expiry and granted < seconds:
        raise RenewalError('Cannot renew without expiry: a policy caps the validity', 400)
    from services.cabf import profile as cabf_profile, ucm_generated_keys
    if not _is_ca_certificate(original):  # BR 6.3.2: a configured duration capped in the mode
        granted = cabf_profile.configured_duration(ca_key, granted, int(CERT_NOT_BEFORE_SKEW.total_seconds()),
                                                   notices)
    _check_name_constraints(ca_cert, original)

    new_key = None
    if rekey:
        try:
            new_key = (_rehearsal_key if rehearsing() else _generate_like)(public_key)
        except FipsRestricted as e:
            raise RenewalError.from_fips(e) from e
        public_key = new_key.public_key()

    now = utc_now()  # once the key is there: the one clock of both ends
    # Bounded at the clock of the signature, not of _requested_seconds: never an overflow
    if validity_days is None and validity_seconds is None:
        # The original's span, capped at the clock of _requested_seconds, stays capped at this one
        granted = min(granted, seconds_before_no_expiry(now) - 1)
    wanted = no_expiry_mod.NO_EXPIRY_NOT_AFTER if no_expiry else bounded_end(now, granted)
    not_after = clamp_not_after(wanted, ca_cert)
    if not no_expiry and is_no_expiry(not_after):
        raise RenewalError(f'Cannot renew: the validity must end before {NO_EXPIRY_TEXT}', 400)
    if not_after < wanted:
        left = (not_after - now).total_seconds()
        if left < MIN_VALIDITY_SECONDS:
            raise RenewalError(f'Cannot renew: the issuing CA certificate expires in {max(0, int(left))} '
                               f'second(s), and a certificate must stay valid at least '
                               f'{MIN_VALIDITY_SECONDS} seconds', 400)
        # A duration in whole days is said in whole days left, as it always was
        shown = (int(left) // SECONDS_PER_DAY * SECONDS_PER_DAY
                 if granted % SECONDS_PER_DAY == 0 and left >= SECONDS_PER_DAY else int(left))
        notices.append(notices_mod.duration_shortened(
            granted, shown, notices_mod.issuer_expiry_reason(not_after)))
    if dropped:
        notices.append(dropped)
    builder = _builder(original, ca, ca_cert, public_key, not_after,
                       _template_policy_oids(getattr(cert, 'template_id', None)), related_to,
                       _template_custom_extensions(getattr(cert, 'template_id', None)), now=now)
    # A key UCM generated, now or at creation: a CA in CA/Browser Forum mode refuses it for TLS (BR 6.1.1.3)
    generated = ((new_key.public_key(),) if new_key is not None
                 else (public_key,) if cert.imported_from in ('generated', 'csr_generated') else ())
    with ucm_generated_keys(*generated):
        renewed = builder.sign(private_key=ca_key, algorithm=sign_hash,
                               rsa_padding=rsa_padding_for(ca_key, sign_hash))
    # A reserved OID is carried only while the template or the CA lists it: say when it is not
    lost = [o for o in reserved_oids_of(original) if o not in reserved_oids_of(renewed)]
    if lost:
        notices.append(notices_mod.validation_type_dropped(cert.id, lost))
    if precheck is not None:  # without the lock, before the CT logs see a pre-certificate
        precheck(ca, renewed)
    renewed, scts = _apply_ct(renewed, ca_cert, ca_key)

    old_serial, old_valid_to = cert.serial_number, cert.valid_to
    old_unlisted = bool(cert.no_rev_avail)  # RFC 9608: no CRL lists the serial it replaces
    old_digest = certificate_key_sha256(cert.crt)  # read before the row takes the new key
    new_serial = canonical_serial(renewed.serial_number)  # query.update skips the validator
    _take_serial(cert.id, old_serial, new_serial, trigger)

    cert_pem = renewed.public_bytes(serialization.Encoding.PEM)
    key_pem = private_key_to_pem(new_key) if new_key is not None else None
    _write_row(cert, ca, ca_cert, renewed, cert_pem, key_pem, new_serial, now)
    if not old_unlisted:
        _record_superseded(cert.id, ca, old_serial, old_valid_to, now, old_digest)
    _record_scts(cert.id, scts)
    return {
        # Plain values: the outcome is built after the commit, when these rows may be gone
        'cert': cert, 'cert_id': cert.id, 'ca': ca, 'ca_id': ca.id, 'ca_refid': ca.refid,
        'old_serial': old_serial, 'old_unlisted': old_unlisted,
        'new_serial': new_serial, 'valid_from': cert.valid_from, 'valid_to': cert.valid_to,
        'notices': notices, 'cert_pem': cert_pem, 'key_pem': key_pem, 'related_to': related_to,
        'dropped': dropped,
    }


def _reread(cert, known_serial, trigger, was_archived=None, link=SERIAL_UNSET):
    """The row as stored now, locked until the commit on PostgreSQL. A row renewed or
    archived since the caller read it is refused: an archived row is renewed only by a
    caller that read it archived, never revived behind another renewal's back. So is one
    whose related certificate is no longer ``link``: a newer B took it after the members
    were chosen, and writes that link under this same lock."""
    try:
        expected = cert.serial_number if known_serial is SERIAL_UNSET else known_serial
        was_archived = bool(cert.archived) if was_archived is None else was_archived
        fresh = db.session.get(Certificate, cert.id, populate_existing=True, with_for_update=True)
    except InvalidRequestError:  # deleted since the caller read it
        fresh = None
    if fresh is None:
        raise RenewalError('Certificate no longer exists', 404)
    if fresh.serial_number != expected or bool(fresh.archived) != was_archived:
        raise _renewed_meanwhile(trigger)
    if link is not SERIAL_UNSET and fresh.related_certificate_id != link:
        raise _overtaken('The related pair was changed by another request', trigger)
    return fresh


def _signing_ca(cert, ca, trigger='manual'):
    """``(ca, ca certificate, signing key)`` of the CA that really signed ``cert``."""
    if ca is None:
        ca = resolve_issuing_ca(cert)
    if ca is None:
        raise RenewalError(
            'Issuing CA not found. The CA that signed this certificate is not in the system.', 404)
    if not ca.has_private_key:
        raise RenewalError('CA private key not available. Cannot renew without CA private key.', 400)
    if not ca.crt:
        raise RenewalError('Issuing CA is awaiting its certificate', 400)
    if ca.offline:
        raise RenewalError('CA is offline; restore it before renewing', 400)
    refusal = chain_refusal(ca, 'CA is revoked and can no longer renew certificates')
    if refusal:
        raise RenewalError(refusal, 400)
    # The row's caref is not proof of issuance: only a certificate this CA signed renews under it
    from utils.cert_issuer import ca_signed
    if not ca_signed(ca, x509.load_pem_x509_certificate(b64decode(cert.crt))):
        raise RenewalError(
            f'This certificate\'s signature does not verify with the current key of CA "{ca.descr}" '
            '(re-keyed or replaced): it cannot be renewed under it, issue a new certificate instead', 400)
    # Under the CA that really signed it, which a row without caref only now names
    _refuse_recorded_revocation(cert, ca, trigger)

    from services.hsm.ca_key_loader import get_ca_signing_key
    try:
        ca_key = get_ca_signing_key(ca)
    except FipsRestricted as e:
        raise RenewalError.from_fips(e) from e
    except Exception as e:
        logger.error(f"Failed to load the signing key of CA {ca.id}: {e}", exc_info=True)
        raise RenewalError('Failed to load CA signing key', 500) from e

    ca_cert = x509.load_pem_x509_certificate(b64decode(ca.crt))
    try:
        check_issuer_window(ca_cert)
    except IssuerWindowError as e:
        raise RenewalError(str(e), 400) from e
    return ca, ca_cert, ca_key


def _check_key(public_key, rekey: bool) -> None:
    """Refuse a family no generator reproduces, then a key issuance would refuse."""
    if rekey and family_for_public_key(public_key) is None:
        raise RenewalError(
            f'Cannot renew: a {type(public_key).__name__} key cannot be regenerated; '
            'issue a new certificate instead', 400)
    weakness = validate_enrollment_public_key(public_key)
    if weakness:
        raise RenewalError(f'Cannot renew: {weakness}', 400)


def _whole_days(seconds: int) -> int:
    """The day count *seconds* is to the second (rounding of the stored dates), else 0."""
    days, rest = divmod(seconds, SECONDS_PER_DAY)
    if rest <= 1:
        return days
    return days + 1 if rest >= SECONDS_PER_DAY - 1 else 0


def _requested_seconds(original, validity_days, validity_seconds=None) -> int:
    """The duration asked for in seconds, else the original's (#477): whole days when its span,
    with or without the backdating, is whole days, else its own seconds less the backdating, never
    under the floor nor reaching 9999-12-31T23:59:59Z."""
    if validity_seconds is not None:
        seconds = int(validity_seconds)
    elif validity_days is not None:
        seconds = int(validity_days) * SECONDS_PER_DAY
    else:
        span = int((original.not_valid_after_utc - original.not_valid_before_utc).total_seconds())
        net = span - int(CERT_NOT_BEFORE_SKEW.total_seconds())
        days = _whole_days(span) or (_whole_days(net) if net > 0 else 0)
        if days:
            seconds = days * SECONDS_PER_DAY
        elif span > 0:
            seconds = max(MIN_VALIDITY_SECONDS, net)
        else:
            seconds = DEFAULT_CERTIFICATE_VALIDITY_DAYS * SECONDS_PER_DAY
    return min(seconds, seconds_before_no_expiry() - 1)


def _san_entries(certificate) -> list:
    try:
        return list(certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value)
    except x509.ExtensionNotFound:
        return []


def _dns_names(certificate) -> list:
    """Distinct DNS names of the SAN, in order (case does not make a name distinct)."""
    seen, names = set(), []
    for entry in _san_entries(certificate):
        if isinstance(entry, x509.DNSName) and entry.value.lower() not in seen:
            seen.add(entry.value.lower())
            names.append(entry.value)
    return names


def _has_time_stamping(certificate):
    try:
        eku = certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound:
        return False
    return x509.ExtendedKeyUsageOID.TIME_STAMPING in eku


def _apply_policies(cert, ca, ca_key, original, seconds, pq_hybrid=False):
    """``(signing hash, granted seconds, notices)``; every violation in one 400."""
    from services.policy_service import (
        PolicyEvaluationService, RENEWAL_OPERATIONS, key_label_for_public_key)
    names = common_names(original.subject)
    name = (names[0] if names else None) or cert.descr
    dns = _dns_names(original)
    policies = PolicyEvaluationService.applicable_policies(
        ca.id, getattr(cert, 'template_id', None), names, dns, operation=RENEWAL_OPERATIONS)
    context = {'operation': 'renewal', 'ca_id': ca.id, 'subject': name}
    key_label = key_label_for_public_key(original.public_key())
    advisories = []
    tsa_signer = _has_time_stamping(original)
    # The original's hash while it is at least the CA key's and the policies allow it
    sign_hash, violations = PolicyEvaluationService.checked_signing_hash(
        policies, ca_key, renewal_digest(original, ca_key), explicit=False,
        key_type=key_label, context=context, tsa_signer=tsa_signer, notices=advisories,
        pq_hybrid=pq_hybrid)
    if not violations:
        log_renewal_digest(logger, original, sign_hash, name)
    rule_violations, granted, capped_by = PolicyEvaluationService.enforce_rules(
        policies, key_type=key_label, dns_name_count=len(dns), validity_seconds=seconds,
        context=context, tsa_signer=tsa_signer, notices=advisories, pq_hybrid=pq_hybrid)
    violations = list(dict.fromkeys(list(violations) + list(rule_violations)))
    if violations:
        raise RenewalError('Policy violation: ' + '; '.join(violations), 400)
    notices = []
    if capped_by and granted < seconds:
        notices.append(notices_mod.duration_shortened(
            seconds, granted, notices_mod.policy_duration_reason(capped_by, granted)))
    notices += advisories
    return sign_hash, granted, notices


def _check_name_constraints(ca_cert, original) -> None:
    from services.trust_store.constraints_mixin import validate_name_constraints
    try:
        validate_name_constraints(ca_cert, original.subject, _san_entries(original) or None,
                                  renewal_of=original)
    except ValueError as e:
        raise RenewalError(f'Renewal violates CA name constraints: {e}', 400) from e


def _generate_like(public_key):
    """A new private key of the same family and size or curve as ``public_key``."""
    family = family_for_public_key(public_key)
    if family == 'RSA':
        return generate_rsa(public_key.key_size)
    if family == 'EC':
        return generate_ec(public_key.curve)
    label = label_for_public_key(public_key)
    if label is None:
        raise ValueError(f'No generator reproduces a {type(public_key).__name__} key')
    return key_algorithms.generate(label)


_REHEARSAL_KEYS = {}


def _rehearsal_key(public_key):
    """A key like *public_key* for the renewals rehearsed for an approver, which sign nothing: made once."""
    kind = (label_for_public_key(public_key), getattr(public_key, 'key_size', None),
            getattr(getattr(public_key, 'curve', None), 'name', None), fips_mode.enabled())
    if kind not in _REHEARSAL_KEYS:
        _REHEARSAL_KEYS[kind] = _generate_like(public_key)
    return _REHEARSAL_KEYS[kind]


def _template_policy_oids(template_id):
    """Policy OIDs the certificate's template lists today ([] without a template)."""
    if not template_id:
        return []
    from models.certificate_template import CertificateTemplate
    from services.template_service import template_extensions
    template = db.session.get(CertificateTemplate, template_id)
    return template_policy_oids(template_extensions(template)) if template is not None else []


def _template_custom_extensions(template_id):
    """The custom extensions the certificate's template lists today ([] without one)."""
    if not template_id:
        return []
    from models.certificate_template import CertificateTemplate
    from utils.custom_extensions import TemplateConfigError, template_custom_extensions
    try:
        return template_custom_extensions(db.session.get(CertificateTemplate, template_id))
    except TemplateConfigError as e:
        raise RenewalError(str(e), 400) from e


from services.trust_store.csr_operations_mixin import _SID_SECURITY_EXT_OID as _SID_EXT  # noqa: E402
_SID_SECURITY_EXT_OID = _SID_EXT.dotted_string


def _signed_by(cert, ca_cert) -> bool:
    from utils.cert_issuer import UnsupportedIssuerKey, certificate_signed_by
    try:
        return certificate_signed_by(cert, ca_cert)
    except UnsupportedIssuerKey:
        return False


def _is_ca_certificate(certificate) -> bool:
    try:
        return bool(certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
    except x509.ExtensionNotFound:
        return False


def _builder(original, ca, ca_cert, public_key, not_after, template_oids=(),
             related_to=None, template_extensions=(), now=None) -> x509.CertificateBuilder:
    """The original's subject and extensions; the issuer's own rebuilt from the CA,
    and the link to *related_to* (A) from A as it is now. The template's custom
    extensions replace the original's of the same OID and join the others."""
    from utils.custom_extensions import add_custom_extensions
    replaced = {e['oid'] for e in template_extensions}
    # An import sets the issuer without checking: a SID the CA never signed is not carried over
    dropped = set() if _signed_by(original, ca_cert) else {_SID_SECURITY_EXT_OID}
    builder = (
        x509.CertificateBuilder()
        .subject_name(original.subject)
        .issuer_name(ca_cert.subject)
        .public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(cert_not_before(now))  # the clock of not_after: the span is exact
        .not_valid_after(not_after)
    )
    ekus = []
    for ext in original.extensions:
        if ext.oid in _ISSUER_OWNED_EXTENSION_OIDS or ext.oid.dotted_string in replaced:
            continue
        if ext.oid.dotted_string in dropped:
            logger.warning('In-place renewal: serial %x was not signed by CA %s, its SID is not carried over',
                           original.serial_number, ca.refid)
            continue
        if ext.oid == ExtensionOID.EXTENDED_KEY_USAGE:
            ekus = list(ext.value)
        if ext.oid == ExtensionOID.SUBJECT_ALTERNATIVE_NAME and not list(ext.value):
            continue  # an empty SAN names nothing (RFC 5280 §4.2.1.6); _strict_refusal keeps a subject
        try:
            builder = builder.add_extension(ext.value, critical=ext.critical)
        except Exception as e:
            raise RenewalError(
                f'Cannot carry extension {ext.oid.dotted_string} over to the renewed '
                f'certificate: {e}', 400) from e
    builder = add_custom_extensions(builder, template_extensions)
    policy_oids = carried_policy_oids(original, ca.cps_oid if ca.cps_enabled else None, template_oids)
    # A CA in CA/Browser Forum mode: the reserved policy of its type, no subscriber SKI
    cabf_leaf = getattr(ca, 'cabf_mode', False) is True and not _is_ca_certificate(original)
    if cabf_leaf:
        from services.cabf.profile import subscriber_policy_oids
        policy_oids = subscriber_policy_oids(ca.cabf_validation_type, policy_oids)
    builder = add_ca_pointer_extensions(builder, ca, policy_oids)
    if not cabf_leaf:
        builder = builder.add_extension(
            x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
    builder = builder.add_extension(authority_key_identifier_from_issuer(ca_cert), critical=False)
    builder = constrain_builder_key_usage(builder)
    builder = add_ocsp_nocheck_if_responder(builder, ekus)
    if related_to is not None:
        from services.cert.related_pair import RelatedCertificateRefused, linked_builder
        try:
            builder = linked_builder(builder, related_to)
        except RelatedCertificateRefused as e:
            raise RenewalError(f'Cannot renew: {e}', 400) from e
    try:
        return apply_short_lived(builder, ca)
    except ShortLivedMustStaple as e:
        raise RenewalError(f'Cannot renew: {e}', 400) from e


def _apply_ct(renewed, ca_cert, ca_key):
    # Looked up at call time: the policy is the ct_client module's
    from utils import ct_client
    try:
        return ct_client.apply_ct_policy(renewed, ca_cert, ca_key)
    except FipsRestricted as e:
        raise RenewalError.from_fips(e) from e
    except ValueError as e:
        raise RenewalError(f'Cannot renew: {e}', 400) from e


def _take_serial(cert_id, old_serial, new_serial, trigger) -> None:
    """Swap the serial only if the row still carries the one this renewal read, unrevoked."""
    holds_old = (Certificate.serial_number.is_(None) if old_serial is None
                 else Certificate.serial_number == old_serial)
    taken = db.session.query(Certificate).filter(
        Certificate.id == cert_id, holds_old, Certificate.revoked.isnot(True)).update(
        {Certificate.serial_number: new_serial}, synchronize_session=False)
    if taken != 1:
        if db.session.query(Certificate.id).filter(
                Certificate.id == cert_id, holds_old, Certificate.revoked.is_(True)).first():
            raise RenewalError(REVOKED_REFUSAL, 409)
        raise _renewed_meanwhile(trigger)


def _write_row(cert, ca, ca_cert, renewed, cert_pem, key_pem, new_serial, now) -> None:
    cert.crt = b64encode(cert_pem).decode('utf-8')
    if key_pem is not None:
        cert.prv = encrypt_private_key(b64encode(key_pem).decode('utf-8'))
    cert.serial_number = new_serial
    cert.key_algo = key_algo_for_public_key(renewed.public_key())
    cert.caref = ca.refid
    cert.issuer = ca_cert.subject.rfc4514_string()
    cert.valid_from = renewed.not_valid_before_utc.replace(tzinfo=None)
    cert.valid_to = renewed.not_valid_after_utc.replace(tzinfo=None)

    entries = _san_entries(renewed)
    columns = {
        'san_dns': [e.value for e in entries if isinstance(e, x509.DNSName)],
        'san_ip': [str(e.value) for e in entries if isinstance(e, x509.IPAddress)],
        'san_email': [e.value for e in entries if isinstance(e, x509.RFC822Name)],
        'san_uri': [e.value for e in entries if isinstance(e, x509.UniformResourceIdentifier)],
        'san_upn': extract_upns_from_san_list(entries),
    }
    for column, values in columns.items():
        setattr(cert, column, json.dumps(values) if values else None)

    # Defensive: a renewed certificate is a good, current one
    cert.revoked = False
    cert.revoked_at = None
    cert.revoke_reason = None
    cert.invalidity_at = None
    cert.archived = False
    cert.renewed_at = now
    cert.renewed_times = (cert.renewed_times or 0) + 1


def _record_superseded(cert_id, ca, old_serial, old_valid_to, now, old_digest=None) -> None:
    """Keep the replaced serial on the CA's CRL until it would have expired."""
    from services.cert.issued_lookup import record_reason_replaceable
    if not old_serial or ca is None:
        return
    row = RevokedSerial.query.filter_by(caref=ca.refid, serial_number=canonical_serial(old_serial)).first()
    fresh = row is None
    if fresh:
        row = RevokedSerial(caref=ca.refid, serial_number=old_serial)
        db.session.add(row)
    # A final revocation already recorded keeps its reason and date (keyCompromise is never superseded)
    if fresh or record_reason_replaceable(row, 'superseded'):
        row.revoked_at = now
        row.revoke_reason = 'superseded'
    row.valid_to = old_valid_to or now + _SUPERSEDED_FALLBACK
    row.certificate_id = cert_id
    row.public_key_sha256 = old_digest
    from services.cert.local_revocation import note_publication
    note_publication(row, ca, fresh)


def _record_scts(cert_id, scts) -> None:
    """The SCTs of the renewed certificate replace those of the one it supersedes."""
    key = f'cert_scts_{cert_id}'
    row = SystemConfig.query.filter_by(key=key).first()
    if scts:
        row = row or SystemConfig(key=key)
        row.value = json.dumps(scts)
        db.session.add(row)
    elif row is not None:
        db.session.delete(row)


def _after_commit(cert, issuer, staged, *, username, actor_user_id, rekey, regenerate_crl,
                  trigger) -> None:
    """Each effect is tried on its own: a failure is logged, never raised. *issuer* is the
    ``current_issuer`` of the row, None when it names no CA any more."""
    cert_id = staged['cert_id']
    old_serial = staged['old_serial']

    try:
        from services.approval_gate import resolve_moot_requests
        resolve_moot_requests(
            'renewal', 'certificate_id', cert_id, outcome='approved', username=username,
            user_id=actor_user_id, certificate_id=cert_id,
            reason='Renewed by the scheduler' if trigger == 'auto' else 'Renewed directly')
    except Exception as e:
        logger.warning(f"Pending renewal requests of certificate {cert_id} not closed: {e}")

    try:
        _write_files(cert, staged['cert_pem'], staged['key_pem'])
    except Exception as e:
        logger.warning(f"Files of renewed certificate {cert_id} not written: {e}")

    try:
        from services.ocsp_service import OCSPService
        for responder_ca_id in OCSPService.responder_cas_for_certificate(cert_id):
            OCSPService.invalidate_ca_cache(responder_ca_id)
    except Exception as e:
        logger.warning(f"OCSP cache of the CAs certificate {cert_id} answers for not cleared: {e}")

    try:
        if old_serial:
            from services.ocsp_service import OCSPService
            OCSPService.invalidate_cached_responses(old_serial, ca_id=staged['ca_id'])
    except Exception as e:
        logger.warning(f"OCSP cache of superseded serial {old_serial} not cleared: {e}")

    try:
        if regenerate_crl and issuer[2]:
            from services.crl import CRLService
            CRLService.generate_crl(issuer[0], username=username)
    except Exception as e:
        logger.warning(f"CRL of CA {issuer[0]} not regenerated after renewing certificate {cert_id}: {e}")

    try:
        from services.audit_service import AuditService
        valid_to = staged['valid_to']
        AuditService.log_action(
            action='certificate_renewed',
            resource_type='certificate',
            resource_id=str(cert_id),
            resource_name=cert.subject,
            details=(f"Renewed until {utc_isoformat(valid_to)} (trigger: {trigger}, "
                     f"{'rekeyed' if rekey else 'same key'}); serial {old_serial} -> "
                     f"{staged['new_serial']}, CA: {issuer[0] if issuer else staged['ca_refid']}" + (f"; {staged['dropped']}" if staged['dropped'] else '')),
            success=True,
            username=username,
            user_id=actor_user_id,
        )
    except Exception as e:
        logger.warning(f"Renewal of certificate {cert_id} not audited: {e}")

    try:
        from services.webhook_service import emit_cert_renewed
        emit_cert_renewed(cert.to_dict(), ca_refid=issuer[1] if issuer else staged['ca_refid'],
                          actor=username)
    except Exception as e:
        logger.warning(f"Renewal webhook of certificate {cert_id} not emitted: {e}")


def _write_files(cert, cert_pem: bytes, key_pem) -> None:
    path = cert_cert_path(cert)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(cert_pem)
    if key_pem is None:  # same key: mirror the stored one
        key_pem = load_pem_bytes(cert.prv, context=f'certificate {cert.id}')
    mirror_private_key(cert_key_path(cert), key_pem, context=f'certificate {cert.id}')
