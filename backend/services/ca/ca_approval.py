"""The CA certificates a CA of the instance signs: an intermediate CA created here, a cross-certificate.

Both are issuances of the CA that signs, held by its issuance policies like any other: nothing is created
or signed before the decision, which then signs what was read (services.approval_terms). A root signs
itself and depends on no issuer: no policy holds it.
"""
from contextvars import ContextVar
from typing import Optional, Tuple

from models import CA, db
from services import approval_names
from utils.row_id import row_of

CREATION, CROSS_SIGNING = 'ca_creation', 'cross_signing'
REQUEST_TYPES = (CREATION, CROSS_SIGNING)
# Where a stored request keeps the options of the creation or of the cross-signing
OPTIONS = 'options'
# The key made for the decision under way, before its request was locked (services.ca.ca_creation.NewKey)
_NEW_KEY = ContextVar('ca_approval_new_key', default=None)


class NewKeyLeft(Exception):
    """The new key a request asks for is in the HSM already, or may be: that request cannot use it."""


def _blocked(issuer) -> Optional[str]:
    from utils.signing_ca import chain_refusal
    return chain_refusal(issuer, 'The CA that signs is revoked, or sits under a revoked CA')


def _create(parent, options, username, keep_transaction=False, **new_key) -> CA:
    from services.ca_service import CAService
    return CAService.create_internal_ca(caref=parent.refid, username=username,
                                        keep_transaction=keep_transaction, **new_key, **options)


def key_made_first(decide):
    """``decide()``, which locks a request and carries it out. When that takes a key its service is slow to make,
    the lock is released, the key made, then the request read again under the lock, as any decision does: refused,
    expired or carried out meanwhile, it leaves the key to be deleted."""
    from services.ca.ca_creation import NewKey, NewKeyNeeded
    try:
        return decide()
    except NewKeyNeeded as needed:
        db.session.rollback()
        asked = needed.asked
    key = NewKey(asked)
    token = _NEW_KEY.set(key)
    try:
        return decide()
    finally:
        _NEW_KEY.reset(token)
        key.drop()


def with_key_advice(message, error=None) -> str:
    """*message*, said of a request that stays pending, and what to do when a key was made for it."""
    from services.hsm.provider_guard import without_retry
    key = _NEW_KEY.get()
    advice = key.advice if key is not None and not isinstance(error, NewKeyLeft) else ''
    return f'{without_retry(message)} {advice}' if advice and advice not in message else message


def _create_approved(issuer, options, username) -> CA:
    from services.ca.ca_creation import NAME_TAKEN
    from services.hsm.base_provider import HsmKeyExistsError, HsmKeyNeverMade, HsmKeyUnsettled, HsmNewKeyLeft
    from services.hsm.provider_guard import sentence, without_retry
    key = _NEW_KEY.get()
    if key is None:
        return _create(issuer, options, username, keep_transaction=True)
    name = options.get('hsm_key_label')
    try:
        return _create(issuer, options, username, keep_transaction=True, new_key=key)
    except HsmKeyExistsError as e:
        raise NewKeyLeft(f"The HSM already holds a key named '{name}', and UCM takes no key by its name alone. If another "
                         f"approval of this request is under way, wait for it. Otherwise: {NAME_TAKEN.format(name=name)}"
                         ) from e
    except HsmKeyNeverMade as e:
        raise NewKeyLeft(f'{sentence(e)} For that, reject this request and have it made again under another key name'
                         ) from e
    except (HsmNewKeyLeft, HsmKeyUnsettled) as e:
        raise NewKeyLeft(f'{without_retry(sentence(e))} {NAME_TAKEN.format(name=name)}') from e


def _cross_sign(issuer, subject, options, username='system'):
    """The cross-certificate and its warnings; every refusal is a CrossCertError."""
    from services.ca import cross_signing
    from services.ca.cross_certs import CrossCertError
    blocked = _blocked(issuer)
    if blocked:
        raise CrossCertError(blocked, 409, 'issuer_offline')
    return cross_signing.cross_sign(issuer, subject, username=username, **options)


def _queue(user, issuer, request_type, subject, names, data, comment, issue):
    """``(policy, approval)`` when an issuance policy of *issuer* holds it, else ``(None, None)``.
    What *issue* would refuse at once is refused here: no vote could ever lift it."""
    if getattr(user, 'role', None) == 'admin':
        return None, None
    from services import approval_terms
    from services.approval_gate import queue_if_approval_required
    from services.policy_service import PolicyEvaluationService
    from utils.dn_parse import common_names
    asked = dict(ca_id=issuer.id, template_id=None, cn=common_names(subject), others=approval_names.others_of(names))
    asked['san_list'] = [n[4:] for n in names if n.startswith('DNS:')]
    if PolicyEvaluationService.check_approval_required(**asked) is None:
        return None, None
    data = {'ca_id': issuer.id, 'ca_refid': issuer.refid, 'cn': next(iter(asked['cn']), None), 'names': names,
            'cert_type': 'intermediate_ca', **approval_names.organization_of(subject), **data}
    approval_terms.refuse_unissuable(issue)
    return queue_if_approval_required(user, request_type=request_type, request_data=data, comment=comment, **asked)


def queue_creation(user, parent, dn, options: dict, comment: Optional[str] = None) -> Tuple:
    """Queue the creation of an intermediate CA under *parent* (``create_internal_ca``'s *options*)."""
    from services.trust_store import TrustStoreService
    subject = TrustStoreService.build_subject(dn)
    return _queue(user, parent, CREATION, subject, approval_names.names_of(subject), {
        OPTIONS: {'dn': dn, **options}, 'description': options.get('descr'), 'hsm': _hsm_named(options),
        'key_origin': 'hsm' if options.get('hsm_key_id') or options.get('hsm_provider_id') else 'generated',
    }, comment, lambda: _create(parent, {'dn': dn, **options}, 'system'))


def queue_cross_signing(user, issuer, subject_ca, options: dict, comment: Optional[str] = None) -> Tuple:
    """Queue the cross-signing of *subject_ca* by *issuer* (``cross_sign``'s *options*)."""
    from services.ca.cross_signing import own_certificate
    certificate = own_certificate(subject_ca, 'subject')
    return _queue(user, issuer, CROSS_SIGNING, certificate.subject, approval_names.object_names(certificate), {
        OPTIONS: options, 'target_ca_id': subject_ca.id, 'target_ca_refid': subject_ca.refid,
        'description': subject_ca.descr, 'key_origin': 'here' if subject_ca.has_private_key else 'outside',
    }, comment, lambda: _cross_sign(issuer, subject_ca, options))


def _hsm_named(options) -> Optional[dict]:
    """The provider and the key the options number, by name: a number names another one on another installation."""
    from models.hsm import HsmKey, HsmProvider
    key = db.session.get(HsmKey, options['hsm_key_id']) if options.get('hsm_key_id') else None
    provider = key.provider if key is not None else (
        db.session.get(HsmProvider, options['hsm_provider_id']) if options.get('hsm_provider_id') else None)
    return {'provider': provider.name, 'key': key.label if key is not None else options.get('hsm_key_label')
            } if provider is not None else None


def subject_ca_of(data: dict) -> Optional[CA]:
    """The CA a cross-signing request certifies, None when gone."""
    ca = row_of(CA, data.get('target_ca_id'))
    return ca if ca is not None and ca.refid == data.get('target_ca_refid') else None


def target_gone(request_type, data) -> Optional[str]:
    from services.approval_gate import stored_ca
    if stored_ca(data) is None:
        return 'The signing CA no longer exists'
    if request_type == CROSS_SIGNING and subject_ca_of(data) is None:
        return 'The CA to cross-sign no longer exists'
    return None


def given_key(request_type, data) -> bool:
    """Whether the key to certify exists already: an approver then reads its fingerprint."""
    return request_type == CROSS_SIGNING or bool((data.get(OPTIONS) or {}).get('hsm_key_id'))


def issue_approved(request_type, data: dict, username: str) -> dict:
    """Create the CA or sign the cross-certificate an approved request asks for."""
    from services.approval_gate import stored_ca
    reason = target_gone(request_type, data)
    if reason:
        raise ValueError(reason)
    issuer, options = stored_ca(data), dict(data.get(OPTIONS) or {})
    if request_type == CROSS_SIGNING:
        from services.ca import cross_certs
        subject_ca = subject_ca_of(data)
        try:
            row, warnings = _cross_sign(issuer, subject_ca, options, username)
        except cross_certs.CrossCertError as e:  # a refusal the approver is told, as any other
            raise ValueError(e.message) from e
        cross_certs.announce(subject_ca, 'issued', row, username, {'issuer_ca_id': issuer.id})
        return {'id': None, 'ca_id': subject_ca.id, 'cn': data.get('cn'), 'serial_number': row.serial_number,
                'cross_certificate_id': row.id, 'notices': warnings}
    if _blocked(issuer):
        raise ValueError(_blocked(issuer))
    if _hsm_named(options) != data.get('hsm'):
        raise ValueError('The HSM key or provider named by the request is no longer the same')
    from services.webhook_service import emit_ca_created
    ca = _create_approved(issuer, options, username)
    created = ca.to_dict()
    emit_ca_created(created, actor=username)
    return {'id': None, 'ca_id': created['id'], 'cn': data.get('cn'), 'serial_number': created.get('serial_number')}
