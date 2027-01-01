"""The key of an ACME client order: the external CSR it may carry, and the change of key the CA's
refusal of its CSR allows."""
import logging

from models import Certificate, db
from services.acme.acme_client_service import (
    cert_key_type_refusal, csr_identifiers_match_order, fips_csr_refusal)
from services.acme.client_certificates import csr_key_refusal
from services.audit.staging import stage_audit_entry
from services.compromised_keys import CompromisedKey, refuse_compromised_csr, told
from utils.acme_csr import load_pem_csr
from utils.signature_check import csr_signature_valid

logger = logging.getLogger(__name__)

NOT_REFUSED = 'The key of this order cannot change: the CA has not refused its last certificate request'
MAY_BE_CERTIFIED = ('The key of this order cannot change: the CA has not refused the request sent with the key it '
                    'holds, and may have issued a certificate for it')
ORDER_OVER = ('This order is over at the CA and takes no other key: request a new certificate, with another key if '
              'the key is the reason')
WANTS_CSR = 'This order was placed with an external CSR: send another one in csr_pem'
WANTS_KEY_TYPE = 'UCM holds the key of this order: choose another key_type'


class OrderKeyRefused(Exception):
    """A key or CSR this order cannot take; the message is meant for the operator. Its cause is the
    CompromisedKey of a key revoked as compromised."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def checked_external_csr(csr_pem, domains) -> str:
    """The PEM of an external CSR an order for ``domains`` may carry, else OrderKeyRefused."""
    if not isinstance(csr_pem, str):
        raise OrderKeyRefused('csr_pem must be a PEM CSR')
    try:
        csr = load_pem_csr(csr_pem)
    except ValueError as exc:
        raise OrderKeyRefused(str(exc))
    # Before the signature: a FIPS provider cannot verify the keys it refuses
    refusal = fips_csr_refusal(csr)
    if refusal:
        raise OrderKeyRefused(refusal)
    if not csr_signature_valid(csr):
        raise OrderKeyRefused('CSR signature is invalid')
    match_ok, match_msg = csr_identifiers_match_order(csr, domains)
    if not match_ok:
        raise OrderKeyRefused(match_msg)
    try:
        refuse_compromised_csr(csr)
    except CompromisedKey as exc:
        raise OrderKeyRefused(told(exc), 409) from exc
    return csr_pem.strip() + '\n'


def change_key(order, key_type=None, csr_pem=None) -> None:
    """Stage another key type (or CSR) on an order whose CSR the CA refused; the caller holds the
    order's lease and commits. Checked as at the creation of the order."""
    if not order.can_change_key:
        raise OrderKeyRefused(ORDER_OVER if order.status in ('invalid', 'expired') else
                              MAY_BE_CERTIFIED if order.holds_sent_key else NOT_REFUSED, 409)
    if (order.key_source or 'generate') == 'csr':
        if key_type or not csr_pem:
            raise OrderKeyRefused(WANTS_CSR)
        pem = checked_external_csr(csr_pem, order.domains_list)
        held = db.session.get(Certificate, order.certificate_id) if order.certificate_id else None
        refusal = csr_key_refusal(held, pem) if held is not None else None
        if refusal:
            raise OrderKeyRefused(refusal, 409)
        order.csr_pem = pem
        change = 'External CSR'
    else:
        if csr_pem or not key_type:
            raise OrderKeyRefused(WANTS_KEY_TYPE)
        refusal = cert_key_type_refusal(key_type)
        if refusal:
            raise OrderKeyRefused(refusal)
        change = f'Key type {key_type}'
        order.key_type = key_type
        if order.source_certificate_id or order.certificate_id:
            # The refused key was a certificate's: reused again, it would be refused again
            order.key_source, order.source_certificate_id = 'generate', None
    # Refused for certain: nothing was issued for it
    order.pending_key = order.finalize_problem = order.sent_csr = None
    # A new key gives the renewal a fresh start, as a new DNS provider does
    order.renewal_failures, order.error_message, order.last_error_at = 0, None, None
    stage_audit_entry(
        action='acme_order_update', resource_type='acme_order', resource_id=str(order.id),
        resource_name=order.primary_domain, success=True,
        details=f'{change} set on ACME order {order.id} after the CA refused its CSR')


def hand_key_to(order, child) -> None:
    """Stage the key choice of ``order`` on the order its renewal left at the CA, refused with it. No
    choice is made while ``order`` still carries the refusal: the same request is sent again."""
    if order.csr_refused or not child.csr_refused:
        return
    child.key_source, child.key_type = order.key_source, order.key_type
    child.csr_pem, child.source_certificate_id = order.csr_pem, None
    child.pending_key = child.finalize_problem = child.sent_csr = child.error_message = None
