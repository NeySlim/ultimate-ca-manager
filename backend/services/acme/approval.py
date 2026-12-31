"""ACME orders held for approval (RFC 8555 §7.1.6, §7.4).

The order stays ``processing`` while its request is pending; the approval
issues it as finalize would have (``valid`` with its certificate), and a
rejection or an expiry makes it ``invalid`` with an ``unauthorized`` error:
the server refuses to issue for this client's request (§6.7). A request the
issuance itself refuses (CAA, bad CSR) closes with that refusal's error.
"""
import logging

from cryptography import x509

from models import db
from models.acme_models import AcmeOrder
from services import protocol_approval
from services.protocol_approval import ProtocolRequestGone
from utils.sqlite_wait import is_locked

logger = logging.getLogger(__name__)

# Seconds a client waits before reading an order held for approval again
APPROVAL_RETRY_AFTER = 300

_GONE = 'The ACME order is no longer awaiting issuance'


def _held_order(data):
    order = AcmeOrder.query.filter_by(order_id=str(data.get('order_id'))).first()
    if order is None or order.status != 'processing':
        return None
    return order


def _service(data):
    from services.acme.acme_service import AcmeService
    return AcmeService(base_url=data.get('base_url') or '')


def _issue(approval, data):
    """Finalize the held order with its stored CSR, as the client's finalize would have."""
    order = _held_order(data)
    if order is None:
        raise ProtocolRequestGone(_GONE)
    # draft-ietf-acme-profiles: as on finalize, a profile withdrawn while the
    # order was held is refused, never replaced by the historical defaults
    from services.acme import profiles as acme_profiles
    if order.profile and not acme_profiles.is_known(order.profile):
        raise ProtocolRequestGone(
            'The ACME order was refused: its profile is no longer offered',
            refusal={'type': 'invalidProfile',
                     'detail': 'The certificate profile of this order is no longer offered by this server'})
    order_id = order.order_id
    service = _service(data)
    service._finalizing_order_id = order_id
    try:
        success, error = service.finalize_order(order_id, data['csr'], ca_refid=data.get('ca_refid'),
                                                approval=approval)
    finally:
        service._finalizing_order_id = None
    if not success:
        # As on finalize: the type finalize named, never one read from the refusal's text
        error_type = getattr(service, '_last_finalize_error_type', None) or 'badCSR'
        # Nothing is committed here: the approval route rolls the vote back
        # and closes the request, whose closed handler invalidates the order
        if error_type == 'serverInternal':
            # RFC 8555 §7.1.6, as on finalize: the approver reads the cause, the client a generic text
            from services.acme.mixins.issuance import SERVER_FAILURE_DETAIL
            logger.error("ACME order %s not issued at approval: %s", order_id, error)
            text = (protocol_approval.GENERIC_ISSUE_ERROR if protocol_approval.is_key_material_error(error)
                    else f'The ACME order could not be issued: {error}')
            raise ProtocolRequestGone(text, refusal={'type': error_type, 'detail': SERVER_FAILURE_DETAIL})
        if protocol_approval.is_key_material_error(error):
            # One sanitized text for the order, the vote, the audit and the webhook
            logger.error("ACME order %s refused at approval: %s", order_id, error)
            generic = protocol_approval.GENERIC_ISSUE_ERROR
            raise ProtocolRequestGone(generic, refusal={'type': error_type, 'detail': generic})
        raise ProtocolRequestGone(f'The ACME order was refused: {error}',
                                  refusal={'type': error_type, 'detail': error})
    order = AcmeOrder.query.filter_by(order_id=order_id).first()
    return {'id': order.certificate_id, 'cn': data.get('cn'), 'order_id': order_id,
            'protocol': 'acme'}


def _rehearse(approval, data):
    """The signature finalize asks for, refused as its approval would be, whatever the state of the order.
    The CAA records are looked up at the issuance alone."""
    from services.acme.devices.issuance import CHANGED_SINCE_REQUEST
    order = AcmeOrder.query.filter_by(order_id=str(data.get('order_id'))).first()
    if order is None:
        raise ProtocolRequestGone(_GONE)
    service = _service(data)
    refusal = (service.csr_refusal(order, x509.load_pem_x509_csr(data['csr'].encode()))
               or service.order_refusal(order) or service.withdrawn_auto_approval(order))
    if not refusal and order.device_identifier is not None and service._changed_since_request(order, approval):
        refusal = CHANGED_SINCE_REQUEST
    if not refusal:
        _signed, _id, refusal = service._sign_certificate_with_ca(order, data['csr'], data.get('ca_refid'))
        met = getattr(service, '_last_signing_exception', None)
        if met is not None and is_locked(met):
            raise met  # another writer holds the database: to be read again, not a refusal
    raise ValueError(f'The ACME order was refused: {refusal}')


def _dates_asked(data):
    order = AcmeOrder.query.filter_by(order_id=str(data.get('order_id'))).first()
    return {'fixed_start': bool(order and order.not_before), 'fixed_end': bool(order and order.not_after)}


def _closed(approval, data):
    order = _held_order(data)
    if order is None:
        return
    refusal = data.get('refusal') or {}
    if refusal.get('type'):
        error_type, detail = refusal['type'], refusal.get('detail') or ''
    else:
        error_type, detail = 'unauthorized', protocol_approval.decision_reason(approval)
    _service(data).invalidate_processing_order(order.order_id, error_type, detail)
    return False


def _gone(approval, data):
    return None if _held_order(data) is not None else _GONE


protocol_approval.register('acme_order', _issue, closed=_closed, gone=_gone, rehearse=_rehearse, dates_asked=_dates_asked)


def held_by_approval(order) -> bool:
    """Bring a ``processing`` order in line with its approval request: True
    while it is held for a decision, False when it never was or the
    decision came (the order then reads ``invalid`` or ``valid``)."""
    if order.status != 'processing':
        return False
    approval = protocol_approval.find_protocol_request('acme', order.order_id)
    if approval is None:
        # Expired just now, or closed without its echo reaching the order
        db.session.refresh(order)
        if order.status == 'processing':
            closed = _last_closed(order.order_id)
            if closed is not None:
                _closed(closed, protocol_approval.request_data(closed))
                db.session.refresh(order)
        return False
    if approval.status == 'rejected':
        _closed(approval, protocol_approval.request_data(approval))
        db.session.refresh(order)
        return False
    return approval.status == 'pending'


def _last_closed(order_id):
    from models.policy import ApprovalRequest
    rows = ApprovalRequest.query.filter(
        ApprovalRequest.request_type == 'acme_order',
        ApprovalRequest.status.in_(('rejected', 'expired')),
        ApprovalRequest.request_data.like(f'%"{order_id}"%'),
    ).order_by(ApprovalRequest.id.desc()).all()
    for row in rows:
        if protocol_approval.request_data(row).get('protocol_ref') == order_id:
            return row
    return None
