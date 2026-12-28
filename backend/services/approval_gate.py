"""The approval gate shared by the operator paths that issue, renew or revoke.

A policy with ``requires_approval`` governs the operations it lists
(issuance, renewal, revocation). The gate evaluates its scope (CA, template,
name pattern) and queues an ``ApprovalRequest`` typed after the operation,
which the approval route then performs.
"""

import base64
import logging
from typing import Optional, Tuple

from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.x509.oid import ExtensionOID

from sqlalchemy import event
from sqlalchemy.orm import Session

from models import db
from models.policy import ApprovalRequest, CertificatePolicy
from utils.dn_parse import common_names, stored_dn_attributes
from utils.validity import days_view, is_no_expiry
from utils.pending_decision import lock_pending
from utils.row_id import row_of
from services.approval_names import ca_names, others_of, stored_names, written
from services.policy_service import (APPROVAL_REQUEST_LIFETIME, RENEWAL_OPERATIONS,
                                     PolicyEvaluationService)

logger = logging.getLogger(__name__)


def certificate_identity(pem_b64: str) -> Tuple[list, list]:
    """``(common_names, dns_names)`` of a stored certificate or request (base64 PEM)."""
    raw = base64.b64decode(pem_b64)
    try:
        obj = x509.load_pem_x509_certificate(raw, default_backend())
    except ValueError:
        obj = x509.load_pem_x509_csr(raw, default_backend())
    try:
        dns = list(obj.extensions.get_extension_for_oid(
            ExtensionOID.SUBJECT_ALTERNATIVE_NAME).value.get_values_for_type(x509.DNSName))
    except x509.ExtensionNotFound:
        dns = []
    return common_names(obj.subject), dns


class PairApprovalConflict(Exception):
    """Both members of a related pair require approval, under different policies:
    one request cannot carry both decisions."""

    def __init__(self, policy, other):
        super().__init__(
            f'The two certificates of this related pair require approval under different '
            f'policies ("{policy.name}" and "{other.name}"): an administrator must perform it')


NAMES_CONFLICT_PROBLEM = 'urn:ucm:problem:names-need-separate-approvals'
_NAMES_SAID = 3


class NamesApprovalConflict(PairApprovalConflict):
    """The names of one request fall under approvals none of which covers the others; *names*: those of each policy."""

    def __init__(self, policies, names=None):
        self.policy = policies[0]
        self.groups = [{'policy': p.name, 'names': [written(n) for n in theirs[:_NAMES_SAID]],
                        'more': max(0, len(theirs) - _NAMES_SAID)}
                       for p, theirs in zip(policies, names or [[] for _ in policies])]
        Exception.__init__(self, f'{self._cause()}: an administrator must perform it')

    @staticmethod
    def _names(group) -> str:
        return ', '.join(group['names']) + (f" (+{group['more']})" if group['more'] else '')

    def _cause(self) -> str:
        return ('The names of this request require approval under different policies ('
                + '; '.join(f'"{g["policy"]}"' + (f': {self._names(g)}' if g['names'] else '') for g in self.groups)
                + '), none of which covers the others')

    def separately(self) -> str:
        """The refusal of a new request, with the way out: a certificate for the names of each policy."""
        return (f'{self._cause()}: request a separate certificate for the names of each policy, or widen a pattern '
                '(*.example.com does not cover example.com; the pattern example.com covers both)')

    def for_client(self, reason) -> str:
        """*reason* for the client of a protocol: its names as they must be asked for, never the policies'."""
        asked = [self._names(g) for g in self.groups if g['names']]
        return f"{reason}; request separate certificates for: {' | '.join(asked)}" if asked else reason


def new_request_conflict(conflict):
    """The 409 a new request gets for its names (``NAMES_CONFLICT_PROBLEM``); any other conflict's own text."""
    from utils.response import error_response
    if not isinstance(conflict, NamesApprovalConflict):
        return error_response(str(conflict), 409)
    return error_response(conflict.separately(), 409, details={'groups': conflict.groups},
                          problem_type=NAMES_CONFLICT_PROBLEM)


def pair_policy(policy, other):
    """The policy governing the renewal of a related pair: the asked member's,
    else its partner's; :class:`PairApprovalConflict` when both differ."""
    if other is None or (policy is not None and policy.id == other.id):
        return policy
    if policy is None:
        return other
    raise PairApprovalConflict(policy, other)


def stored_ca(data: dict):
    """The CA a stored request names: by its refid when one was recorded, since an id SQLite
    gave again (before migration 183) names another CA; else by id or reference."""
    from models import CA
    if data.get('ca_refid'):
        return CA.query.filter_by(refid=str(data['ca_refid'])).first()
    ca_ref = data.get('ca_id')
    if ca_ref is None or isinstance(ca_ref, bool):
        return None
    if isinstance(ca_ref, int) or str(ca_ref).isdecimal():
        return row_of(CA, ca_ref)
    return CA.query.filter_by(refid=str(ca_ref)).first()


# Revoking a CA or a cross-certificate is decided by approvers of every CA only (study 3.6, class G)
GLOBAL_REQUEST_TYPES = frozenset({'ca_revocation', 'cross_revocation'})


def request_scope_ca(request_type, data: dict):
    """The CA whose scope holds a request: None for a global request type, else the one it names."""
    return None if request_type in GLOBAL_REQUEST_TYPES else stored_ca(data)


# What a deleted CA's pending requests name it by: they are closed with it. A certificate or CSR
# request names its CA by refid when it recorded one, by id only otherwise (as stored_ca reads it)
_CA_NAMING_KEYS = (('certificate', 'ca_refid'), ('csr', 'ca_refid'), ('certificate', 'ca_id'), ('csr', 'ca_id'),
                   ('ca_revocation', 'target_ca_id'), ('acme_order', 'ca_refid'), ('est_enroll', 'ca_refid'),
                   ('scep_request', 'ca_refid'), ('wstep_request', 'ca_refid'), ('ca_creation', 'ca_refid'),
                   ('cross_signing', 'ca_refid'), ('cross_signing', 'target_ca_refid'))


def _names_no_refid(approval) -> bool:
    import json
    try:
        data = json.loads(approval.request_data or '{}')
    except (TypeError, ValueError):
        return True
    return not (isinstance(data, dict) and data.get('ca_refid'))


def close_requests_of_deleted_ca(ca, username: str, user_id=None) -> list:
    """Close as rejected, in the caller's transaction, the pending requests that would be issued
    by or act on *ca*, which is being deleted; returns them."""
    closed = {}
    for request_type, key in _CA_NAMING_KEYS:
        target = ca.refid if key.endswith('refid') else ca.id
        by_id_only = key == 'ca_id' and request_type in ('certificate', 'csr')
        for approval in resolve_moot_requests(request_type, key, target, outcome='rejected',
                                              username=username, user_id=user_id,
                                              reason='CA deleted', commit=False,
                                              naming=_names_no_refid if by_id_only else None):
            closed[approval.id] = approval
    return list(closed.values())


def queue_if_approval_required(user, *, ca_id, template_id, cn, san_list,
                               request_type: str, request_data: dict,
                               comment: Optional[str] = None,
                               operation='issuance', partner_policy=None, others=(), no_new_name=None,
                               ) -> Tuple[Optional[CertificatePolicy], Optional[ApprovalRequest]]:
    """``(policy, approval)`` when a policy governing *operation* (a name or
    a tuple of them) requires approval for this request (queued), else
    ``(None, None)``. Administrators bypass, as on the issue form; ``user``
    None is the renewal scheduler, which never does. ``cn`` is one common name or all those of the
    subject; ``request_data['names']`` is what the approvers read. ``partner_policy`` returns
    the policy of the other member of a pair the operation also acts on. ``others``, ``no_new_name``: see ``governing_policy``. Any
    evaluation error propagates: the caller must fail closed (never act on a policy it could not evaluate)."""
    if getattr(user, 'role', None) == 'admin':
        return None, None
    policy = PolicyEvaluationService.check_approval_required(
        ca_id=ca_id, template_id=template_id, cn=cn, san_list=list(san_list or []),
        operation=operation, others=others, no_new_name=no_new_name)
    if partner_policy is not None:
        policy = pair_policy(policy, partner_policy())
    if policy is None:
        return None, None
    approval = PolicyEvaluationService.create_approval_request(
        policy=policy, request_data=request_data,
        requester_id=getattr(user, 'id', None), comment=comment, request_type=request_type)
    return policy, approval


def certificate_scope(cert) -> Tuple[Optional[int], Optional[int], list, list]:
    """``(ca_id, template_id, common_names, dns_names)`` a policy scopes an issued
    certificate by: its issuing CA (None when not held here), its template
    and its names."""
    from services.cert.renewal import resolve_issuing_ca
    ca = resolve_issuing_ca(cert)
    cn, dns = certificate_identity(cert.crt) if cert.crt else ([], [])
    return (ca.id if ca else None), getattr(cert, 'template_id', None), cn, dns


def issuer_scope(ca):
    """The ids of every stored record of *ca*'s key (its CRL's scope), for a revocation policy lookup;
    None when *ca* is None."""
    if ca is None:
        return None
    from models import CA
    from utils.cert_issuer import same_key_refids
    ids = tuple(c.id for c in CA.query.filter(CA.refid.in_(same_key_refids(ca))).all())
    return ids or (ca.id,)


def renewal_policy_for(cert, operation=RENEWAL_OPERATIONS) -> Optional[CertificatePolicy]:
    """The policy that requires approval to renew ``cert``, whoever asks."""
    ca_id, template_id, cn, dns = certificate_scope(cert)
    return PolicyEvaluationService.check_approval_required(
        ca_id=ca_id, template_id=template_id, cn=cn, san_list=dns, operation=operation,
        others=others_of(stored_names(cert.crt)), no_new_name=_renewed_as_is(cert))


def _renewed_as_is(cert):
    """The ``no_new_name`` of a renewal in place, whose names never change: only while *cert* is valid."""
    def valid() -> bool:
        from services.cert.issued_lookup import OK, issued_certificate_status
        from services.cert.renewal import resolve_issuing_ca
        ca = resolve_issuing_ca(cert)
        return ca is not None and issued_certificate_status(
            ca, x509.load_pem_x509_certificate(base64.b64decode(cert.crt)))[1] == OK
    return valid


def _pair_names(cert, partner=None, names_of=lambda c: stored_names(c.crt)) -> dict:
    """The names of *cert* and of the *partner* it is renewed or revoked with; those of a partner of
    another CA apart, for the approvers who may read that certificate alone."""
    from models import CA
    names = names_of(cert)
    if partner is None:
        return {'names': names}
    theirs = names_of(partner)
    if partner.caref and partner.caref == cert.caref:
        return {'names': list(dict.fromkeys(names + theirs))}
    issuer = CA.query.filter_by(refid=partner.caref).first() if partner.caref else None
    return {'names': names, 'related_names': theirs, 'related_ca_id': issuer.id if issuer is not None else None,
            'related_ca_refid': partner.caref}


def queue_renewal(user, cert, *, validity_days=None, comment: Optional[str] = None,
                  scheduled_by: Optional[str] = None, partner=None, validity_seconds=None,
                  old_certificate=None) -> Tuple[Optional[CertificatePolicy], Optional[ApprovalRequest]]:
    """Queue the renewal of ``cert`` when a policy requires approval for it, or
    for its *partner* renewed with it: ``(policy, approval)``, else ``(None, None)``.
    ``scheduled_by`` names the scheduler for the requests it queues (no user,
    the held key re-signed), which only renewal policies hold. *old_certificate* (``versions.Choice``,
    default: the instance's as it is now) is kept in the request, for the approver to read."""
    from services.cert.versions import default_choice
    ca_id, template_id, cn, dns = certificate_scope(cert)
    data = {'certificate_id': cert.id, 'ca_id': ca_id, 'cn': cert.common_name if cn else None,
            **_pair_names(cert, partner), 'cert_type': cert.cert_type, 'validity_days': validity_days,
            **(old_certificate or default_choice()).as_data()}
    if validity_seconds is not None:
        # The exact duration (#477); validity_days is its ceiling in days, for older readers
        data.update(validity_seconds=validity_seconds, validity_days=days_view(validity_seconds))
    elif validity_days is None and is_no_expiry(cert.valid_to):
        data['no_expiry'] = True  # renewed without expiry (#497): the approver reads it so
    if scheduled_by:
        data.update(trigger='auto', requested_by=scheduled_by, serial_number=cert.serial_number)
    operation = 'renewal' if scheduled_by else RENEWAL_OPERATIONS
    return queue_if_approval_required(
        user, ca_id=ca_id, template_id=template_id, cn=cn, san_list=dns,
        request_type='renewal', request_data=data, comment=comment, operation=operation,
        others=others_of(stored_names(cert.crt)), no_new_name=_renewed_as_is(cert),
        partner_policy=(lambda: renewal_policy_for(partner, operation)) if partner is not None else None)


class RevocationHeld(ValueError):
    """A renewal asked to revoke the certificate it replaces, which a policy submits to approval."""


def renewal_choice(user, cert, asked=None, partner=None):
    """``(choice, policy)`` of a renewal *user* makes: what becomes of the certificate it replaces (None: the
    instance's setting), and the policy that leaves ``keep`` alone. Only an administrator, or the schedule under
    the instance's setting, revokes through a renewal what a policy submits to approval."""
    from services.cert.versions import KEEP, Choice
    policy = None if getattr(user, 'role', None) == 'admin' else revocation_policy_for(cert, partner)
    if policy is None:
        return asked, None
    if asked is not None and asked.policy != KEEP:
        raise RevocationHeld(f'Policy "{policy.name}" requires approval to revoke this certificate: renew it with '
                             'old_certificate "keep", then request the revocation of the old one')
    return Choice(KEEP), policy


def _revocation_scope(ca_id):
    """*ca_id* widened to the records of its key; None stays None."""
    from models import CA
    return (issuer_scope(db.session.get(CA, ca_id)) if ca_id else None) or ca_id


def _names_judged(cert) -> tuple:
    """``(common_names, dns_names, others)`` of *cert*, as the policies judge them."""
    return (*(certificate_identity(cert.crt) if cert.crt else ([], [])), others_of(stored_names(cert.crt)))


def _held_revocation(ca_id, template_id, names) -> Optional[CertificatePolicy]:
    """The policy that holds a revocation, *names* returning what ``_names_judged`` does. A revocation obtains no
    name and may be urgent: nothing refuses it. Policies that do not combine leave it to the most demanding, and
    so does what does not read, among those that may apply."""
    told = None
    try:
        cns, dns, others = names()
        told = [*cns, *dns]
        return PolicyEvaluationService.check_approval_required(
            ca_id=ca_id, template_id=template_id, cn=cns, san_list=dns, operation='revocation', others=others,
            no_new_name=lambda: True)
    except Exception as e:  # noqa: BLE001 - judged below without what does not read
        logger.error('Revocation policies not judged whole: %s', e, exc_info=True)
    return PolicyEvaluationService.most_demanding(PolicyEvaluationService.may_hold(
        'revocation', (None,) if ca_id is None and told is not None else ca_id, template_id, told))


def _issuing_ca_id(cert) -> Optional[int]:
    from services.cert.renewal import resolve_issuing_ca
    ca = resolve_issuing_ca(cert)
    return ca.id if ca is not None else None


def revocation_policy_for(cert, partner=None) -> Optional[CertificatePolicy]:
    """The policy that requires approval to revoke ``cert`` and the *partner* revoked with it, whoever asks: the
    most demanding of theirs."""
    found = {}
    for row in (cert, partner):
        policy = row and _held_revocation(_revocation_scope(_issuing_ca_id(row)), getattr(row, 'template_id', None),
                                          lambda row=row: _names_judged(row))
        if policy:
            found[policy.id] = policy
    return PolicyEvaluationService.most_demanding(
        sorted(found.values(), key=lambda p: (100 if p.priority is None else p.priority, p.id)))


def _queue_revocation(user, request_type, held_by, asked, comment, title=None
                      ) -> Tuple[Optional[CertificatePolicy], Optional[ApprovalRequest]]:
    """Queue *asked()* under the policy *held_by()* returns: ``(policy, approval)``, else ``(None, None)``.
    Nothing is read for an administrator, who revokes whatever does not read."""
    if getattr(user, 'role', None) == 'admin':
        return None, None
    policy = held_by()
    if policy is None:
        return None, None
    return policy, PolicyEvaluationService.create_approval_request(
        policy=policy, request_data=asked(), requester_id=getattr(user, 'id', None), comment=comment,
        request_type=request_type, title=title)


def _names_told(cert) -> list:
    """The names of a certificate to revoke, for the approvers: what its row calls it when it does not read."""
    try:
        return stored_names(cert.crt)
    except Exception as e:  # noqa: BLE001 - told by its row
        logger.warning('Certificate %s to revoke not read: %s', cert.id, e)
        return [f"CN:{written(cert.common_name or cert.descr or f'certificate {cert.id}')}"]


def _earlier_told(cert, partner, reason) -> dict:
    """The earlier certificates that fall with *cert* and its *partner*, as a request keeps them: the approver
    reads them, and its decision revokes these alone. Those of a partner of another CA apart, as its names."""
    from services.cert.versions import live_versions
    from utils.datetime_utils import utc_isoformat
    from utils.revocation_reasons import revocable

    def told(row, related):
        return [{'refid': v.refid, 'serial_number': v.serial_number, 'valid_to': utc_isoformat(v.valid_to),
                 **({'related': True} if related else {})}
                for v in (live_versions(row.id) if row is not None else ()) if revocable(v, reason)]
    own, theirs = told(cert, False), told(partner, True)
    if partner is None or (partner.caref and partner.caref == cert.caref):
        return {'previous_certificates': own + theirs}
    return {'previous_certificates': own, 'related_previous_certificates': theirs}


def earlier_asked(data) -> list:
    """``(row, whether it is one of the related member)`` of the earlier certificates a revocation request
    names, still held."""
    from models import Certificate
    rows = []
    for entry in (*(data.get('previous_certificates') or ()), *(data.get('related_previous_certificates') or ())):
        row = Certificate.query.filter_by(refid=entry.get('refid'), serial_number=entry.get('serial_number')).first()
        if row is not None:
            rows.append((row, entry.get('related') is True))
    return rows


def revocation_answered(certificate, falls):
    """The *naming* filter of ``resolve_moot_requests``: whether a revocation request asks for *certificate*, by
    its number, and for no earlier one left valid; *falls(row)* says which are revoked with it."""
    import json
    from utils.revocation_reasons import normalize_revocation_reason, revocable
    from utils.serial_format import names_certificate

    def answered(approval):
        data = json.loads(approval.request_data)
        reason = normalize_revocation_reason(data.get('reason')) or 'unspecified'
        # Without a number it can no longer be carried out: the record it names settles it
        asked = (names_certificate(data['serial_number'], certificate, approval.created_at) if data.get('serial_number')
                 else data.get('certificate_id') == certificate.id)
        return asked and not any(
            revocable(row, reason) and not falls(row) for row, _related in earlier_asked(data))
    return answered


def close_answered_revocations(certificate, falls, *, username, user_id=None) -> None:
    """Close, in the caller's transaction, the revocation requests that revoking *certificate* answers. One made
    before a renewal names the record and the number of the certificate the record held then."""
    for target in filter(None, (certificate.id, certificate.version_of_id)):
        resolve_moot_requests('revocation', 'certificate_id', target, outcome='approved', username=username,
                              user_id=user_id, certificate_id=certificate.id, reason='Revoked directly', commit=False,
                              naming=revocation_answered(certificate, falls))


def queue_revocation(user, cert, *, reason: str, invalidity_at=None,
                     comment: Optional[str] = None, auth_certificate_id=None, partner=None
                     ) -> Tuple[Optional[CertificatePolicy], Optional[ApprovalRequest]]:
    """Queue the revocation of ``cert`` when a policy requires approval for
    it, or for the *partner* revoked with it: ``(policy, approval)``, else
    ``(None, None)``. The serial is kept so the approval revokes the
    certificate that was asked about, never one renewed in its place."""
    from utils.datetime_utils import utc_isoformat
    return _queue_revocation(
        user, 'revocation', lambda: revocation_policy_for(cert, partner),
        lambda: {'certificate_id': cert.id, 'serial_number': cert.serial_number,
                 'ca_id': _issuing_ca_id(cert), 'cn': cert.common_name,
                 **_pair_names(cert, partner, _names_told), **_earlier_told(cert, partner, reason), 'reason': reason,
                 'invalidity_at': utc_isoformat(invalidity_at) if invalidity_at else None,
                 'auth_certificate_id': auth_certificate_id}, comment)


def ca_certificate_serial(ca) -> Optional[str]:
    """Decimal serial of the certificate ``ca`` holds now (the column can lag, and stands for one that does not read)."""
    if not ca.crt:
        return None
    try:
        return str(x509.load_pem_x509_certificate(base64.b64decode(ca.crt)).serial_number)
    except ValueError:
        return ca.serial_number


def _ca_names(ca) -> list:
    return stored_dn_attributes(ca.subject, ('cn', '2.5.4.3')) or [ca.common_name]


def _ca_revocation_scope(parent, ca):
    return tuple(dict.fromkeys(issuer_scope(parent) + (ca.id,)))


def _reason_only_title(reason_only):
    """What the default comment calls a reason given to a revoked CA or cross-certificate: not a revocation."""
    return 'Revocation reason request' if reason_only else None


def _held_ca_revocation(ca, parent, chosen) -> Optional[CertificatePolicy]:
    """The most demanding of the policies of every CA whose CRL the revocation goes to, and of those of *ca*
    and of the copies of it revoked."""
    scopes = {_ca_revocation_scope(parent, ca) if parent is not None else (ca.id,)}
    for entry in chosen:
        scopes.add(issuer_scope(entry.issuer) + tuple(row.id for kind, row in entry.rows if kind == 'ca'))
    found = {}
    for scope in sorted(scopes):
        policy = _held_revocation(scope, None, lambda: (_ca_names(ca), [], ()))
        if policy:
            found[policy.id] = policy
    return PolicyEvaluationService.most_demanding(
        sorted(found.values(), key=lambda p: (100 if p.priority is None else p.priority, p.id)))


def nothing_left_to_revoke(left, ca_revoked: bool = True):
    """The *naming* filter of ``resolve_moot_requests`` for the revocation requests of a CA: whether one asks
    nothing more, *left* being the certificates of its key that stay valid."""
    import json
    left = {entry.fingerprint for entry in left}

    def moot(approval):
        data = json.loads(approval.request_data)
        if not ca_revoked and data.get('others_only') is not True:
            return False
        return not left.intersection(o.get('fingerprint_sha256') for o in data.get('other_certificates') or [])
    return moot


def _certificates_told(entries) -> list:
    """The certificates of a CA's key as a request keeps them for its approvers."""
    kept = ('fingerprint_sha256', 'kind', 'serial_number', 'issuer', 'valid_to', 'action')
    return [{k: v for k, v in entry.to_dict().items() if k in kept} for entry in entries]


def queue_ca_revocation(user, ca, parent, *, reason: str, invalidity_at=None,
                        comment: Optional[str] = None, reason_only: bool = False,
                        certificates=None, chosen=(), left=()
                        ) -> Tuple[Optional[CertificatePolicy], Optional[ApprovalRequest]]:
    """Queue the revocation of an intermediate CA, held by the policies of the
    ``parent`` whose CRL will carry it and by those scoped on the CA itself
    (every certificate it issued falls with it); ``(None, None)`` when none
    requires approval. ``reason_only``: the reason of one already revoked (give_revocation_reason).
    ``certificates``: the other certificates of the key asked by fingerprint (None: the rule of
    key_certificates.choose, at the approval), ``chosen`` and ``left`` what that means today; *parent*
    None revokes those alone."""
    from utils.datetime_utils import utc_isoformat
    return _queue_revocation(
        user, 'ca_revocation',
        lambda: _held_ca_revocation(ca, parent, chosen),
        comment=comment, title=_reason_only_title(reason_only),
        asked=lambda: {'target_ca_id': ca.id, 'serial_number': ca_certificate_serial(ca),
                       'ca_id': parent.id if parent is not None else chosen[0].issuer.id,
                       'cn': ca.common_name, 'names': ca_names(ca), 'reason': reason,
                       'invalidity_at': utc_isoformat(invalidity_at) if invalidity_at else None,
                       **({'others_only': True} if parent is None else {}),
                       **({} if reason_only else {
                           'certificates': certificates, 'other_certificates': _certificates_told(chosen),
                           'certificates_left': _certificates_told(left)}),
                       **({'reason_only': True} if reason_only else {})})


def queue_cross_revocation(user, row, issuer, *, reason: str, invalidity_at=None,
                           comment: Optional[str] = None, reason_only: bool = False
                           ) -> Tuple[Optional[CertificatePolicy], Optional[ApprovalRequest]]:
    """Queue the revocation of a cross-certificate, held by the revocation
    policies of the issuing CA whose CRL will carry it; ``(None, None)`` when none requires approval.
    ``reason_only``: the reason of one already revoked (cross_certs.give_reason)."""
    from utils.datetime_utils import utc_isoformat
    return _queue_revocation(
        user, 'cross_revocation',
        lambda: _held_revocation(issuer_scope(issuer), None, lambda: (_ca_names(row.ca), [], ())),
        comment=comment, title=_reason_only_title(reason_only),
        asked=lambda: {'cross_certificate_id': row.id, 'serial_number': row.serial_number,
                       'ca_id': issuer.id, 'cn': row.ca.common_name, 'names': ca_names(row.ca), 'reason': reason,
                       'invalidity_at': utc_isoformat(invalidity_at) if invalidity_at else None,
                       **({'reason_only': True} if reason_only else {})})


_PAYLOAD_SUBJECTS = {'renewal': 'Certificate renewal', 'revocation': 'Certificate revocation',
                     'ca_revocation': 'CA revocation', 'cross_revocation': 'Cross-certificate revocation',
                     'ca_creation': 'Intermediate CA creation', 'cross_signing': 'Cross-signing'}


def approval_payload(policy: CertificatePolicy, approval: ApprovalRequest) -> dict:
    """The response body of a request queued for approval."""
    subject = _PAYLOAD_SUBJECTS.get(approval.request_type, 'Certificate request')
    return {
        'approval_required': True,
        'approval_id': approval.id,
        'request_type': approval.request_type,
        'policy_name': policy.name,
        'status': 'pending_approval',
        'message': f'{subject} requires approval per policy "{policy.name}"',
    }


def request_deadline(approval):
    """When the request expires (naive UTC): its ``expires_at``, else the
    standard lifetime from its creation; None when neither is known."""
    from utils.datetime_utils import to_naive_utc
    if approval.expires_at:
        return to_naive_utc(approval.expires_at)
    if approval.created_at:
        return to_naive_utc(approval.created_at) + APPROVAL_REQUEST_LIFETIME
    return None


def approval_is_expired(approval) -> bool:
    """True when the request is past its deadline."""
    from utils.datetime_utils import utc_now
    deadline = request_deadline(approval)
    return deadline is not None and deadline < utc_now().replace(tzinfo=None)


def _pending_query(request_type: str, key: str, lock: bool = False):
    """The pending requests of ``request_type`` whose stored request carries
    ``key`` (SQL prefilter on the JSON text; the caller parses it). With
    ``lock`` the rows are taken FOR UPDATE SKIP LOCKED on PostgreSQL, so a
    request an approver is acting on at that moment is left to them (its
    votes are never overwritten); SQLite ignores the clause."""
    query = ApprovalRequest.query.filter_by(status='pending', request_type=request_type).filter(
        ApprovalRequest.request_data.like(f'%"{key}"%'))
    if lock:
        query = query.with_for_update(skip_locked=True)
    return query


def _named_target(approval, key):
    import json
    try:
        rd = json.loads(approval.request_data or '{}')
    except Exception:
        return None
    if not isinstance(rd, dict) or key not in rd:
        return None
    return str(rd.get(key))


def pending_requests_naming(request_type: str, key: str, target_id, *, lock: bool = False) -> list:
    """Pending approval requests of ``request_type`` whose stored request
    names ``target_id`` under ``key`` (``csr_id`` or ``certificate_id``);
    with ``lock`` they are taken for update (see ``_pending_query``)."""
    if target_id is None:
        return []
    return [approval for approval in _pending_query(request_type, key, lock=lock).all()
            if _named_target(approval, key) == str(target_id)]


def pending_target_ids(request_type: str, key: str) -> dict:
    """The targets (as strings) named by the pending requests of
    ``request_type`` still awaiting a decision, each with the deadline of
    its request (naive UTC, None when unknown), for callers that must
    leave them alone (the renewal scheduler does not override a renewal
    awaiting a human decision). A request past its deadline holds nothing
    back, whether or not it has been marked expired yet."""
    targets = {}
    for approval in _pending_query(request_type, key).all():
        if approval_is_expired(approval):
            continue
        target = _named_target(approval, key)
        if target is not None:
            targets[target] = request_deadline(approval)
    return targets


def expire_stale_requests(commit: bool = True, notify: bool = False) -> int:
    """Close the pending requests past their deadline as ``expired``. The
    approve and reject routes did so one request at a time when it was
    acted on; the pending list, the counters and the hourly task do it for
    all of them, so they neither accumulate nor pass for pending. Nothing
    is written when there is nothing to expire (the list is a read); a
    request an approver is acting on at that moment is left to them.
    Only the scheduled task passes *notify*: a read never calls Intune."""
    from sqlalchemy import and_, or_
    from utils.datetime_utils import utc_now
    now = utc_now().replace(tzinfo=None)
    stale_ids = [row[0] for row in db.session.query(ApprovalRequest.id).filter(
        ApprovalRequest.status == 'pending',
        or_(ApprovalRequest.expires_at < now,
            and_(ApprovalRequest.expires_at.is_(None),
                 ApprovalRequest.created_at < now - APPROVAL_REQUEST_LIFETIME)),
    ).with_for_update(skip_locked=True).all()]
    if not stale_ids:
        return 0
    # One update each: of two nodes closing the same request, only the one that did audits it
    expired = [i for i in stale_ids if db.session.query(ApprovalRequest).filter(
        ApprovalRequest.id == i, ApprovalRequest.status == 'pending',
    ).update({ApprovalRequest.status: 'expired', ApprovalRequest.resolved_at: now},
             synchronize_session='fetch') == 1]
    count = len(expired)
    for approval in ApprovalRequest.query.filter(ApprovalRequest.id.in_(expired)) if expired else ():
        _stage_audit(**audit_entry(approval, 'approval_expired', 'Expired without a decision', username='system'))
    if count and commit:
        from utils.db_transaction import safe_commit
        ok, _err = safe_commit(logger, "Failed to expire stale approval requests")
        if not ok:
            return 0
        record_cancellations()
    if count:
        logger.info("Expired %s stale approval request(s)", count)
        if commit:
            # The protocols follow once the expiry is durable (ACME order invalid, SCEP request rejected)
            from services.protocol_approval import REQUEST_TYPE_PROTOCOLS, propagate_closed
            propagate_closed(ApprovalRequest.query.filter(
                ApprovalRequest.id.in_(stale_ids), ApprovalRequest.status == 'expired',
                ApprovalRequest.request_type.in_(tuple(REQUEST_TYPE_PROTOCOLS))).all(), notify=notify)
    return count


def scheduled_expiry():
    """Scheduler entry point: expires, then sends the notices reads left owed."""
    from services.protocol_approval import send_pending_notices
    count = expire_stale_requests(notify=True)
    send_pending_notices()
    return count


def request_snapshots(resolved: list) -> list:
    """``to_dict()`` of resolved requests, taken before the caller commits
    (a bus subscriber's commit would expire them)."""
    return [approval.to_dict() for approval in resolved]


def notify_rejected(snapshots: list, *, reason: str, actor: str) -> None:
    """Tell the webhooks about requests closed as rejected by an action
    (deletion, revocation), as the reject route does; after the caller's
    commit, since subscribers may commit."""
    if not snapshots:
        return
    from services.webhook_service import emit_csr_rejected
    for snapshot in snapshots:
        emit_csr_rejected(snapshot, reason=reason, actor=actor)


_UNCOMMITTED = 'approval_cancellations_pending'
_CANCELLED = 'approval_cancellations'


@event.listens_for(Session, 'after_commit')
def _cancellations_committed(session):
    # Kept until the outermost transaction commits, never moved at a RELEASE SAVEPOINT
    if session.in_nested_transaction():
        return
    pending = session.info.pop(_UNCOMMITTED, None)
    if pending:
        session.info.setdefault(_CANCELLED, []).extend(entry for _tx, entry in pending)


def _staged_within(tx, ended) -> bool:
    while tx is not None:
        if tx is ended:
            return True
        tx = tx.parent
    return False


def _stage_audit(**entry) -> None:
    """An audit entry about a request, written by ``record_cancellations`` once the change is committed."""
    session = db.session()
    tx = session.get_nested_transaction() or session.get_transaction()
    session.info.setdefault(_UNCOMMITTED, []).append((tx, entry))


def audit_entry(approval, action, details, *, username=None, success=True) -> dict:
    """The audit entry of *approval*: what it asks for, its CA and its number, whoever acted."""
    naming = approval.naming()
    ca = approval.ca_id
    about = f"{naming['request_type']} request for {naming['request_summary']['label'] or 'unknown'}"
    return dict(action=action, resource_type='approval', resource_id=str(approval.id),
                resource_name=f'Approval #{approval.id}',
                details=f"{details} ({about}{f', CA #{ca}' if ca is not None else ''}, "
                        f"requested by {naming['requester_username'] or 'system'})",
                success=success, username=username)


def close_unvoted(approval, status, *, reason=None, actor=None, actor_id=None) -> None:
    """Close *approval* without a vote, in the caller's transaction, audited once committed. *reason*
    stays in the log of the request."""
    import json
    from utils.datetime_utils import utc_isoformat, utc_now
    if reason:
        approval.approvals = json.dumps([*approval.votes_now(), {
            'action': 'cancel', 'user_id': actor_id, 'username': actor, 'comment': reason,
            'timestamp': utc_isoformat(utc_now())}])
    approval.status = status
    approval.resolved_at = utc_now()
    _stage_audit(**audit_entry(
        approval, f'approval_{status}',
        f"{'Expired without a decision' if status == 'expired' else 'Cancelled'}{f': {reason}' if reason else ''}",
        username=actor or 'system'))


@event.listens_for(Session, 'after_rollback')
def _cancellations_rolled_back(session):
    if not session.in_nested_transaction():
        session.info.pop(_UNCOMMITTED, None)


@event.listens_for(Session, 'after_soft_rollback')
def _savepoint_rolled_back(session, previous_transaction):
    # A rolled-back savepoint drops only the cancellations staged inside it
    pending = session.info.get(_UNCOMMITTED)
    if pending and previous_transaction is not None and previous_transaction.nested:
        pending[:] = [(tx, e) for tx, e in pending if not _staged_within(tx, previous_transaction)]


@event.listens_for(Session, 'after_transaction_end')
def _cancellations_transaction_end(session, transaction):
    # A root transaction that ends without a commit (close() fires no rollback event) drops the rest
    if transaction.parent is None and not transaction.nested:
        session.info.pop(_UNCOMMITTED, None)


def record_cancellations() -> None:
    """Audit the requests closed beside an action, once that action is
    committed: after the commit here, after each request for the callers
    that own their transaction. A change rolled back is never audited."""
    from services.audit_service import AuditService
    for entry in db.session.info.pop(_CANCELLED, []):
        AuditService.log_action(**entry)


def _acted_by_requester(approval, user_id, username) -> bool:
    if user_id is not None:
        return approval.requester_id == user_id
    return bool(username) and approval.requester is not None and approval.requester.username == username


def _resolve_moot_requests(request_type: str, key: str, target_id, *, outcome: str,
                          username: str, user_id=None, certificate_id=None,
                          reason: str, commit: bool = True, naming=None) -> list:
    """Resolve the pending requests a direct action made moot.

    ``outcome`` ``'approved'``: the action itself was the approval (an
    administrator signed the request or renewed the certificate directly,
    or approved another request for the same target); the request is closed
    as approved, ``username`` recorded as its approver, and linked to the
    certificate when one is given. ``'rejected'``: the target is gone or
    revoked; the request is closed as rejected with the reason. A request
    past its expiry is closed as expired instead, and one the actor made
    as cancelled, both without a vote. Returns
    the requests approved or rejected; the caller commits when ``commit``
    is False (the resolution then rides the caller's own transaction)."""
    from utils.datetime_utils import utc_now
    resolved = []
    touched = 0
    for approval in pending_requests_naming(request_type, key, target_id, lock=True):
        if naming is not None and not naming(approval):
            continue
        approval = lock_pending(ApprovalRequest, approval.id)
        if approval is None or approval.status != 'pending':
            continue  # decided since it was read (SQLite: the query above locks nothing)
        touched += 1
        if approval_is_expired(approval):
            # Past its expiry and not yet noticed: it expired, the action
            # neither approved nor rejected it
            close_unvoted(approval, 'expired')
            logger.info("Approval request #%s expired before %s", approval.id, reason.lower())
            continue
        if outcome == 'approved' and _acted_by_requester(approval, user_id, username):
            # Nobody approves their own request: it is withdrawn, without a vote
            approval.status = 'cancelled'
            approval.resolved_at = utc_now()
            _stage_audit(action='approval_cancelled', resource_type='approval', resource_id=str(approval.id),
                         resource_name=f'{approval.request_type} request #{approval.id}',
                         details=f'Cancelled: its requester acted directly ({reason})',
                         success=True, username=username)
            logger.info("Approval request #%s cancelled by its requester: %s", approval.id, reason)
            continue
        approval.add_approval(user_id=user_id, username=username,
                              action='approve' if outcome == 'approved' else 'reject',
                              comment=reason)
        approval.status = outcome
        approval.resolved_at = utc_now()
        if outcome == 'approved' and certificate_id is not None:
            approval.certificate_id = certificate_id
            # What was issued is what the action made, not what this request asked
            from services import approval_terms
            approval_terms.keep(approval, approval_terms.of_issued(approval))
        _stage_audit(**audit_entry(approval, f'approval_{outcome}',
                                   f"{'Approved' if outcome == 'approved' else 'Rejected'} by {username}: {reason}",
                                   username=username))
        resolved.append(approval)
        logger.info("Approval request #%s resolved as %s: %s", approval.id, outcome, reason)
    if touched and commit:
        from utils.db_transaction import safe_commit
        if safe_commit(logger, "Failed to resolve superseded approval requests")[0]:
            record_cancellations()
    return resolved


def resolve_moot_requests(request_type: str, key: str, target_id, *, outcome: str,
                          username: str, user_id=None, certificate_id=None,
                          reason: str, commit: bool = True, naming=None) -> list:
    """See ``_resolve_moot_requests``. With ``commit`` the action itself is
    already committed: a failure here is logged and never fails or undoes
    it. Without it the caller owns the transaction and must learn about
    the failure, so it propagates."""
    if not commit:
        return _resolve_moot_requests(request_type, key, target_id, outcome=outcome,
                                      username=username, user_id=user_id,
                                      certificate_id=certificate_id, reason=reason, commit=False,
                                      naming=naming)
    try:
        return _resolve_moot_requests(request_type, key, target_id, outcome=outcome,
                                      username=username, user_id=user_id,
                                      certificate_id=certificate_id, reason=reason, commit=True,
                                      naming=naming)
    except Exception:
        db.session.rollback()
        logger.exception("Failed to resolve superseded approval requests for %s %s", request_type, target_id)
        return []
