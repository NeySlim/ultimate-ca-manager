"""A CA whose parent's signature cannot be checked here (a key or signature algorithm this
build does not handle) is proposed a parent and linked to it only on an explicit confirmation.

A signature that verifies links on its own; one that does not verify is never linked; only
the unverifiable case is proposed, and the confirmation checks all of it again when given.
"""
import base64
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from cryptography import x509

from utils.cert_issuer import (
    INVALID, UNVERIFIABLE, VERIFIED, authority_key_identifier_hex, is_self_signed, self_signed_first,
    signature_verdict,
)
from utils.datetime_utils import utc_now
from utils.dn_match import prepared_name, same_name


@dataclass(frozen=True)
class Proposal:
    parent: object
    algorithm: str

    @property
    def reason(self):
        return f'signature not verifiable here: {self.algorithm}'

    def to_dict(self):
        return {'id': self.parent.id, 'name': self.parent.descr, 'algorithm': self.algorithm,
                'reason': self.reason}


PARENT_NOT_FOUND = ('Issuing CA not found in UCM: import the external root (certificate only) '
                    'to complete the chain')
SIGNATURE_FAILED = 'A CA matching the issuer was found but signature verification failed'
# Every completion warning about the parent starts with one of these, named or not
PARENT_WARNINGS = ('Issuing CA ', SIGNATURE_FAILED)


def readable(parent):
    """Whether *parent* may be named to the caller: within its read:cas scope during a request, always outside one."""
    from flask import has_request_context
    from auth.ca_scope import covers, read_scope_of
    return not has_request_context() or covers(read_scope_of('read:cas'), parent.id)


def named(parent, unnamed):
    """*parent* quoted by name when the caller may read it, else *unnamed*."""
    return f'"{parent.descr}"' if readable(parent) else unnamed


def proposal_warning(found):
    """The completion warning of a proposal, naming the parent only to a caller who may read it."""
    if readable(found.parent):
        return (f'Issuing CA "{found.parent.descr}" is not linked, {found.reason}: '
                'confirm it as the parent to complete the chain')
    return f'Issuing CA is not linked, {found.reason}: the proposed parent is outside your read:cas scope'


def for_reader(data):
    """A CA dict as answered to the caller: ``parent_candidate`` None when it names a CA outside its
    read:cas scope. A copy, so the dict given to a webhook keeps it."""
    candidate = (data or {}).get('parent_candidate')
    if not candidate:
        return data
    from flask import has_request_context
    from auth.ca_scope import covers, read_scope_of
    if not has_request_context() or covers(read_scope_of('read:cas'), candidate.get('id')):
        return data
    return {**data, 'parent_candidate': None}


class ConfirmationRefused(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.message = message
        self.status = status


def _certificate(ca):
    try:
        return x509.load_pem_x509_certificate(base64.b64decode(ca.crt)) if ca and ca.crt else None
    except Exception:
        return None


# A list that holds the reading once made, None outside ``one_reading``
_readings = ContextVar('stored CAs by subject', default=None)


def _read_by_name():
    """The stored CAs and their certificates, in the order of their ids, by prepared subject."""
    from models import CA
    rows = {}
    for row in CA.query.filter(CA.crt.isnot(None), CA.crt != '').order_by(CA.id).all():
        cert = _certificate(row)
        if cert is not None:
            rows.setdefault(prepared_name(cert.subject), []).append((row, cert))
    return rows


@contextmanager
def one_reading():
    """The stored CAs are read once, at the first need, for all the proposals made inside, where the
    certificate of none of them may change."""
    outer = _readings.get()
    token = _readings.set([] if outer is None else outer)
    try:
        yield
    finally:
        _readings.reset(token)


def _namesakes(cert, exclude_id):
    """Stored CAs whose subject is *cert*'s issuer (RFC 5280 §7.1) and whose SKI is its AKI when both exist."""
    aki = authority_key_identifier_hex(cert)
    readings = _readings.get()
    if readings is None:
        readings = []
    if not readings:
        readings.append(_read_by_name())
    [by_name] = readings
    found = {row.id: (row, parent_cert) for row, parent_cert in by_name.get(prepared_name(cert.issuer), ())
             if row.id != exclude_id and not (aki and row.ski and row.ski.upper() != aki)}
    return [(row, found[row.id][1]) for row in self_signed_first([row for row, _ in found.values()])]


def proposal_for(cert, exclude_id=None):
    """The stored CA to propose as *cert*'s parent: the first namesake (root before a cross or
    link certificate) whose key cannot check the signature. None for a self-signed certificate,
    when a namesake's key verifies it (it is linked without asking) or when none is left."""
    if is_self_signed(cert):
        return None
    proposal = None
    for row, parent_cert in _namesakes(cert, exclude_id):
        verdict, algorithm = signature_verdict(cert, parent_cert)
        if verdict == VERIFIED:
            return None
        if verdict == UNVERIFIABLE and proposal is None:
            proposal = Proposal(row, algorithm)
    return proposal


def proposal(ca):
    """The proposal for a stored CA left without a parent; None for a linked one."""
    if ca is None or ca.caref or not ca.crt:
        return None
    cert = _certificate(ca)
    return None if cert is None else proposal_for(cert, ca.id)


def notices(cas):
    """What an import reports for each of *cas* left without a parent for this reason."""
    with one_reading():
        return _notices(cas)


def _notices(cas):
    out = []
    for ca in cas:
        found = proposal(ca)
        if found is not None:
            # Outside the caller's read:cas scope the proposed parent is not named (candidate None)
            named = {'id': found.parent.id, 'name': found.parent.descr} if readable(found.parent) else None
            out.append({'ca_id': ca.id, 'ca_name': ca.descr, 'candidate': named,
                        'algorithm': found.algorithm, 'reason': found.reason})
    return out


def notes_voided_by_batch(ca, notes, deferred, proposed):
    """The positions in *notes*, the parent warnings of *ca* completed before its parent of the same
    import existed, of those the import made false: all once it is chained (its audit then says so,
    through *deferred*); the "not found" ones once the import brought a proposal, *ca* then joining
    *proposed* for the one notice; none otherwise. Each import removes those very entries, not their text."""
    if ca.caref:
        deferred.mark_chained(ca.id)
        return list(range(len(notes)))
    not_found = [i for i, note in enumerate(notes) if note.endswith(PARENT_NOT_FOUND)]
    if not_found and proposal(ca) is not None:
        proposed.append(ca)
        return not_found
    return []


def confirm(ca, parent, username):
    """Link *ca* under *parent* as confirmed by *username*; raises ConfirmationRefused with the
    reason unless *ca* has no parent, *parent* is its proposal and the signature is still unverifiable."""
    if ca.caref:
        raise ConfirmationRefused('This CA already has a parent: there is nothing to confirm')
    cert = _certificate(ca)
    if cert is None:
        raise ConfirmationRefused('This CA holds no readable certificate', 400)
    # A parent outside the caller's read:cas scope is answered as absent, before any check
    # that would tell how it relates to this CA
    if parent is None or parent.id == ca.id or not readable(parent):
        raise ConfirmationRefused('Parent CA not found', 404)
    parent_cert = _certificate(parent)
    verdict = signature_verdict(cert, parent_cert)[0] if parent_cert is not None else None
    given = f'"{parent.descr}"'
    if verdict == INVALID:
        raise ConfirmationRefused(f'The key of {given} does not verify the signature of this CA: '
                                  'it is not its parent')
    if verdict == VERIFIED:
        raise ConfirmationRefused(f'The key of {given} verifies the signature of this CA: '
                                  'chain repair links it without a confirmation')
    found = proposal_for(cert, ca.id)
    if found is None or found.parent.id != parent.id:
        if found is None:
            proposed = 'no parent is proposed'
        elif readable(found.parent):
            proposed = f'the proposed parent is "{found.parent.descr}"'
        else:
            proposed = 'the proposed parent is outside your read:cas scope'
        raise ConfirmationRefused(f'{given} is not the proposed parent of this CA: {proposed}')
    ca.caref = parent.refid
    ca.parent_confirmed_by = username
    ca.parent_confirmed_at = utc_now()
    return found


def withdraw(ca):
    """Unlink a parent confirmed by hand; raises ConfirmationRefused for any other link."""
    if not ca.caref or ca.parent_confirmed_at is None:
        raise ConfirmationRefused('This CA has no parent confirmed by hand: there is nothing to withdraw')
    former = ca.caref
    ca.caref = None
    ca.parent_confirmed_by = None
    ca.parent_confirmed_at = None
    return former


def keeps_confirmed_parent(ca, cert):
    """Whether the parent confirmed by hand for *ca* is still the proposal for its new certificate *cert*."""
    if not ca.caref or ca.parent_confirmed_at is None:
        return False
    found = proposal_for(cert, ca.id)
    return found is not None and found.parent.refid == ca.caref


def _revoked_as(ca, cert):
    """Whether *cert* is the revoked certificate of *ca*: revocation is per serial (RFC 5280 5.3)."""
    from services.import_service import stored_certificate_serial
    return stored_certificate_serial(ca) == cert.serial_number and ca.is_revoked


def may_drop_parent(ca, cert, parent):
    """Whether *parent* may be removed from *ca* holding *cert*: the one rule of the chain repair
    and of every certificate change. Never for a revoked CA (its parent's CRL lists it); yes for a
    subject that is not the issuer name (RFC 5280 6.1.3 (a)(4)) or for the key the AKI names
    (4.2.1.1) when it disproves the signature; no for a parent re-keyed since (the AKI names
    another key) and whatever proves nothing."""
    from utils.cert_issuer import _subject_key_identifier_hex, signature_disproved
    parent_cert = _certificate(parent)
    if parent_cert is None or _revoked_as(ca, cert):
        return False
    if is_self_signed(cert) or not same_name(parent_cert.subject, cert.issuer):
        return True
    # An SKI absent or unreadable (a duplicate extension) proves nothing: the link stays
    ski = _subject_key_identifier_hex(parent_cert)
    aki = authority_key_identifier_hex(cert)
    return ski is not None and aki == ski and signature_disproved(cert, parent_cert)


def settle_parent(ca, cert):
    """Before *ca* takes *cert*: ``caref`` becomes its parent confirmed by hand while that is still
    the proposal, else the CA whose subject is the issuer name of *cert* and whose key verifies it,
    else the former parent unless ``may_drop_parent`` allows its removal, else None. A revoked CA
    keeps its parent. Returns whether the confirmed parent held; the caller audits a dropped link
    after its commit with ``audit_dropped``."""
    if keeps_confirmed_parent(ca, cert):
        return True
    from models import CA
    from services.import_service import relink_parent_caref
    former, confirmed = ca.caref, ca.parent_confirmed_at is not None
    parent = CA.query.filter_by(refid=former).first() if former else None
    held = parent is not None and parent.id != ca.id and not may_drop_parent(ca, cert, parent)
    if held and _revoked_as(ca, cert):
        # Moved under another record, the CA would leave the CRL of the parent that revoked it
        return confirmed
    held = held and not confirmed  # a link confirmed by hand holds only while it is the proposal
    ca.caref = relink_parent_caref(cert, None, exclude_ca_id=ca.id) or (former if held else None)
    ca.parent_confirmed_by = None
    ca.parent_confirmed_at = None
    if former and (confirmed or ca.caref != former and not _same_issuer_record(former, ca.caref)):
        ca._dropped_parent = (former, confirmed)
    return False


def _same_issuer_record(former, now):
    """Whether *former* holds the subject and key of the record *now*: a move between them drops nothing."""
    from models import CA
    from utils.cert_issuer import same_key_refids
    parent = CA.query.filter_by(refid=now).first() if now else None
    return parent is not None and former in same_key_refids(parent)


def drops_parent(ca):
    """Whether ``settle_parent`` dropped the former parent of *ca* (not a move to a record of its subject and key)."""
    return '_dropped_parent' in ca.__dict__


def audit_dropped(ca, username=None):
    """After the caller's commit: the audit entry of a parent ``settle_parent`` dropped
    (``ca_parent_unconfirmed`` for one confirmed by hand, ``ca_parent_unlinked`` otherwise)."""
    dropped = ca.__dict__.pop('_dropped_parent', None)
    if dropped is None:
        return
    former, confirmed = dropped
    from models import CA
    from services.audit_service import AuditService
    parent = CA.query.filter_by(refid=former).first()
    name = parent.descr if parent else former
    if confirmed:
        AuditService.log_ca(
            'ca_parent_unconfirmed', ca,
            f'Parent "{name}" confirmed by hand dropped: the new certificate of this CA is not under it',
            username=username)
        return
    now = CA.query.filter_by(refid=ca.caref).first() if ca.caref else None
    AuditService.log_ca(
        'ca_parent_unlinked', ca,
        f'Parent "{name}" dropped: {_why_not_issuer(parent, _certificate(ca))}'
        + (f'; linked under "{now.descr}"' if now else ''), username=username)


def _why_not_issuer(parent, cert):
    """Why *parent* is not the issuer of *cert* (RFC 5280 6.1.3 (a)(1) signature, (a)(4) name)."""
    parent_cert = _certificate(parent)
    if parent_cert is None or cert is None:
        return 'it is not the issuer of the certificate of this CA'
    if not same_name(parent_cert.subject, cert.issuer):
        return 'its subject is not the issuer name of the certificate of this CA'
    if signature_verdict(cert, parent_cert)[0] == UNVERIFIABLE:
        return 'its signature of the certificate of this CA cannot be verified here'
    return 'its key does not verify the certificate of this CA'
