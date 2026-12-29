"""Where a revocation stands for relying parties: the one answer every message, page and audit entry gives.

``published``: a client that checks learns it (the CRL served lists the serial, or the CA has no CRL and
its OCSP responder answers). ``partial``: OCSP answers, the CRL served does not list it yet. ``pending``:
nothing tells them. ``local``: no CRL may list it (RFC 9608) and no responder answers.
Read from the database only: an HSM is never called to answer.
"""
import logging
from dataclasses import dataclass
from typing import Optional

from models import CA, Certificate, SystemConfig, db
from services.crl import failures
from utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)

PUBLISHED, PARTIAL, PENDING, LOCAL = 'published', 'partial', 'pending', 'local'
NOT_SIGNED_YET, NOT_SERVED = 'not_signed_yet', 'not_served'

# cause: (what stops the CRL, what to do); {ca} is the issuing CA as the caller may see it
CAUSES = {
    failures.OFFLINE: ('{ca} is offline',
                       'Restore its key, or revoke it where the key is kept and upload the new CRL.'),
    failures.NO_KEY: ('UCM does not hold the key of {ca}',
                      'Revoke it where the key is kept, then upload the new CRL.'),
    failures.AWAITING_CERTIFICATE: ('{ca} is awaiting its certificate', 'Install its certificate.'),
    failures.HSM_UNREACHABLE: ('the HSM that holds the key of {ca} did not sign',
                               'Check the HSM provider, then publish the CRL.'),
    failures.KEY_UNREADABLE: ('the key of {ca} cannot be read on this server',
                              'Check the database encryption key, then publish the CRL.'),
    failures.KEY_MISMATCH: ('the key of {ca} does not match its certificate',
                            'Import the matching key, then publish the CRL.'),
    failures.REFUSED: ('the compliance mode of {ca} refuses its CRL', 'Publish the CRL to read what it refuses.'),
    failures.CRL_UNREADABLE: ('the CRL uploaded for {ca} cannot be read, so its revocations are not known',
                              'Upload a newer complete CRL signed with the key of the CA.'),
    failures.SIGNING_ERROR: ('the CRL of {ca} could not be signed',
                             'Publish the CRL again; the server log gives the error.'),
    NOT_SIGNED_YET: ('the CRL of {ca} is not signed yet', 'Publish the CRL now, or wait for the hourly pass.'),
    NOT_SERVED: ('{ca} has neither CRL distribution nor OCSP', 'Turn on one of them.'),
}


def _shown(ca) -> str:
    from services.ca.parent_confirmation import readable
    return f'CA "{ca.descr}"' if readable(ca) else 'the issuing CA'


def crl_failure_message(ca: CA) -> str:
    """Why the CRL of *ca* was not signed and what to do, for whoever asked for it."""
    what, remedy = CAUSES[failures.signing_block(ca) or failures.SIGNING_ERROR]
    what = what.format(ca=_shown(ca))
    return f'CRL not published: {what}. {remedy}'


@dataclass(frozen=True)
class Publication:
    """The answer for one serial. ``ca`` is the issuing CA held in UCM."""
    status: str
    crl: str              # listed, missing, off (no CRL is distributed), none (RFC 9608)
    ocsp: str             # answers, off, unavailable
    cause: Optional[str]  # a key of CAUSES when the CRL lacks the serial
    ca: CA

    @property
    def reaches_clients(self) -> bool:
        return self.status == PUBLISHED

    def sentence(self) -> str:
        """What follows "revoked" in a message; empty when published."""
        if self.status == PUBLISHED:
            return ''
        if self.status == LOCAL:
            return 'No CRL lists it (RFC 9608) and no OCSP responder answers it.'
        what, remedy = CAUSES[self.cause]
        what = what.format(ca=_shown(self.ca))
        if self.status == PARTIAL:
            return f'OCSP answers it, but the CRL does not list it: {what}. {remedy}'
        return f'It is not published: {what}, so clients still accept it. {remedy}'

    def to_dict(self) -> dict:
        from services.ca.parent_confirmation import readable
        shown = readable(self.ca)
        return {'status': self.status, 'crl': self.crl, 'ocsp': self.ocsp, 'cause': self.cause,
                'ca_id': self.ca.id if shown else None, 'ca_name': self.ca.descr if shown else None,
                'message': self.sentence()}


def ocsp_state(ca: CA) -> str:
    """Whether the responder of *ca* signs an answer now: its delegated responder, else the CA key."""
    if not ca.ocsp_enabled:
        return 'off'
    config = SystemConfig.query.filter_by(key=f'ocsp_responder_cert_{ca.id}').first()
    if config is not None and (config.value or '').isdecimal():
        from services.ocsp_service import OCSPService
        try:
            responder = db.session.get(Certificate, int(config.value))
            if OCSPService().check_delegated_responder(ca, responder) is None:
                return 'answers'
        except Exception as e:  # noqa: BLE001 - an unreadable responder answers nothing
            logger.warning("Delegated responder of CA %s not read: %s", ca.id, type(e).__name__)
    return 'unavailable' if failures.key_block(ca) else 'answers'


def _crl_state(ca: CA, serial: int, final: bool) -> str:
    from services.crl.content import lists_final, served_row
    from services.crl.external import _served_entries
    row = served_row(ca.id)
    if row is None:
        return 'missing' if ca.cdp_enabled else 'off'
    entries = _served_entries(ca.id, row.id)
    if lists_final(entries, serial) or (not final and serial in entries):
        return 'listed'
    return 'missing' if ca.cdp_enabled or row.is_external else 'off'


def publication_of(ca: CA, serial: int, reason: Optional[str] = None, no_rev_avail: bool = False,
                   memo: Optional[dict] = None) -> Publication:
    """The publication of *serial* revoked under *ca* for *reason*; *memo* keeps the responder's state
    of each CA across calls."""
    from services.crl.content import is_final
    memo = memo if memo is not None else {}
    ocsp = memo.get(ca.id) or memo.setdefault(ca.id, ocsp_state(ca))
    if no_rev_avail:
        return Publication(PUBLISHED if ocsp == 'answers' else LOCAL, 'none', ocsp, None, ca)
    crl = _crl_state(ca, serial, is_final(reason))
    if crl == 'listed' or (crl == 'off' and ocsp == 'answers'):
        return Publication(PUBLISHED, crl, ocsp, None, ca)
    cause = failures.signing_block(ca) or (NOT_SERVED if crl == 'off' else NOT_SIGNED_YET)
    return Publication(PARTIAL if ocsp == 'answers' else PENDING, crl, ocsp, cause, ca)


def publication_of_certificate(cert: Certificate, memo: Optional[dict] = None) -> Optional[Publication]:
    """The publication of a revoked certificate; None when it is not revoked, has expired, or when its
    issuer is outside UCM (Microsoft CA, ACME CA: their own answer says it)."""
    from services.cert.issued_lookup import effective_revocation
    from services.cert.local_revocation import TOLD_SOURCES
    from services.cert.serial_resolution import resolve_record_serial
    if cert.source in TOLD_SOURCES or not cert.caref:
        return None
    ca = CA.query.filter_by(refid=cert.caref).first()
    held, serial = effective_revocation(cert), resolve_record_serial(cert)
    if ca is None or held is None or serial is None:
        return None
    if cert.valid_to is not None and cert.valid_to <= utc_now():
        return None  # expired: refused for that alone, and the CRL lets it go (RFC 5280 §3.3)
    return publication_of(ca, serial, held.revoke_reason, bool(cert.no_rev_avail), memo)


def publication_of_ca(ca: CA) -> Optional[Publication]:
    """The publication of a revoked CA at its issuer; None when it is not revoked or the issuer not held."""
    if not ca.is_revoked or ca.certificate_serial is None:
        return None
    parent = ca.issuing_ca()
    return None if parent is None else publication_of(parent, ca.certificate_serial, ca.revocation_facts()[1])


def publication_of_cross_certificate(row) -> Optional[Publication]:
    """The publication of a revoked cross-certificate at its issuer, None as ``publication_of_ca``."""
    from services.ca.cross_certs import issuer_of
    issuer = issuer_of(row) if row.revoked else None
    return None if issuer is None else publication_of(issuer, int(row.serial_number), row.revoke_reason)


def as_data(publication: Optional[Publication]) -> Optional[dict]:
    return None if publication is None else publication.to_dict()


def with_publication(message: str, publication: Optional[Publication], unpublished: str) -> str:
    """*message* when relying parties learn the revocation, else *unpublished* and why they do not."""
    if publication is None or publication.reaches_clients:
        return message
    return f'{unpublished}. {publication.sentence()}'


def audit_unpublished(publication: Optional[Publication], resource_type: str, resource_id, name,
                      username: str = 'system') -> None:
    """An audit entry of its own for a revocation no client learns yet: the revocation's entry stands
    for the decision, this one for what is left to do."""
    if publication is None or publication.reaches_clients or publication.status == LOCAL:
        return
    from services.audit_service import AuditService
    AuditService.log_action(
        action='revocation_not_published', resource_type=resource_type, resource_id=str(resource_id),
        resource_name=name, success=False, username=username,
        details=f'Revocation of {name}: {publication.sentence()}')


def audit_revocation(cert_id: int, name: str, username: str) -> None:
    """``audit_unpublished`` for a certificate just revoked; never raises, the revocation stands."""
    try:
        cert = db.session.get(Certificate, cert_id)
        if cert is not None:
            audit_unpublished(publication_of_certificate(cert), 'certificate', cert_id, name, username)
    except Exception as e:  # noqa: BLE001
        db.session.rollback()
        logger.error("Publication of the revocation of certificate %s not read: %s", cert_id, e, exc_info=True)


def publish_what_waited(ca: CA, username: str = 'system') -> tuple:
    """A CA whose key is back signs a CRL at once when the one served misses revocations.
    ``(how many waited, whether they are now published)``; never raises."""
    from services.crl.content import missing_from_served_crl
    ca_id, name, waiting = ca.id, ca.descr, 0
    try:
        waiting = len(missing_from_served_crl(ca)) if ca.cdp_enabled else 0
        if not waiting:
            return 0, True
        from services.crl_service import CRLService
        CRLService.generate_crl(ca_id, username=username)
        return waiting, True
    except Exception as e:  # noqa: BLE001 - the key is back; the hourly pass tries again
        db.session.rollback()
        logger.error("CRL of CA %s not signed once its key was back: %s", ca_id, e, exc_info=True)
        from services.audit_service import AuditService
        AuditService.log_action(
            action='crl_auto_generation_failed', resource_type='ca', resource_id=str(ca_id), resource_name=name,
            details=f'Failed to generate the CRL of {name} once its key was back: {e}', success=False,
            username=username)
        return waiting, False
