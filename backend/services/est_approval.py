"""EST requests held for approval (RFC 7030 §4.2.3).

An approved enrolment or re-enrolment is signed at once, as the EST route
would have; the client receives it when it sends the same request again. A
server key generation is approved only: its key is generated when the
client comes back, so no private key waits in the database.
"""
import base64

from cryptography import x509

from models import Certificate, db
from services import est_presented, protocol_approval
from services.approval_gate import stored_ca
from services.protocol_approval import ProtocolRequestGone


def _still_acts(ca, cert):
    """The client certificate of a held request may still ask on the day it is approved."""
    refusal = est_presented.no_longer_acts(ca, cert)
    if refusal:
        raise ProtocolRequestGone(f'The EST request can no longer be issued: {refusal}',
                                  refusal=protocol_approval.ISSUANCE_REFUSAL)


def _presented(ca, data):
    """The client certificate that binds the names of the held request, or None."""
    if est_presented.predates_the_rule(data) and est_presented.certificate_names_policy() == est_presented.OWN:
        raise ProtocolRequestGone('The EST request was queued without the client certificate that sent it: '
                                  'its client must send it again', refusal=protocol_approval.ISSUANCE_REFUSAL)
    cert = est_presented.stored_certificate(data)
    if cert is not None:
        _still_acts(ca, cert)
    return cert


def _issue(approval, data):
    if data.get('operation') == 'serverkeygen':
        return {'id': None, 'cn': data.get('cn'), 'protocol': 'est', 'deferred': True}
    from api.est_protocol import sign_est_csr
    ca = stored_ca(data)
    if ca is None:
        raise ProtocolRequestGone('The EST CA no longer exists', refusal=protocol_approval.ISSUANCE_REFUSAL)
    csr = x509.load_pem_x509_csr(data['csr'].encode())
    renewal_of = supersedes = None
    if data.get('operation') == 'reenroll':
        from services.cert.issued_lookup import OK, protocol_renewal_status
        renewal_of = x509.load_pem_x509_certificate(data['renewal_of'].encode())
        supersedes, status = protocol_renewal_status(ca, renewal_of)
        if status != OK:
            raise ProtocolRequestGone(f'The certificate being renewed can no longer be renewed ({status})',
                                      refusal=protocol_approval.ISSUANCE_REFUSAL)
        _still_acts(ca, renewal_of)
    from services.ad_connector.renewal_identity import RenewalAccountGone
    try:
        pem, _serial = sign_est_csr(ca, csr, renewal_of=renewal_of, supersedes=supersedes,
                                    on_stored=protocol_approval.linker(approval), presented=_presented(ca, data))
    except (RenewalAccountGone, est_presented.NotCarried) as e:
        raise ProtocolRequestGone(f'The EST request can no longer be issued: {e}',
                                  refusal=protocol_approval.ISSUANCE_REFUSAL) from e
    serial = x509.load_pem_x509_certificate(pem.encode()).serial_number
    row = Certificate.query.filter_by(serial_number=str(serial), caref=ca.refid).first()
    return {'id': row.id if row is not None else None, 'cn': data.get('cn'), 'protocol': 'est',
            'serial_number': row.serial_number if row is not None else None}


def _rehearse(approval, data):
    """As ``_issue``, for a server key generation too: with a key of the kind its client will get."""
    if data.get('operation') != 'serverkeygen':
        return _issue(approval, data)
    from api.est_protocol import server_key_request, sign_est_csr
    from services.cabf import ucm_generated_keys
    ca = stored_ca(data)
    if ca is None:
        raise ProtocolRequestGone('The EST CA no longer exists')
    key, csr = server_key_request(ca, x509.load_pem_x509_csr(data['csr'].encode()))
    with ucm_generated_keys(key.public_key()):
        return sign_est_csr(ca, csr, presented=_presented(ca, data))


def _ask_directory(approval, data):
    from services.ad_connector.renewal_identity import renewal_requester_sid
    ca = stored_ca(data)
    if ca is not None and data.get('operation') == 'reenroll':
        renewal_requester_sid(x509.load_pem_x509_certificate(data['renewal_of'].encode()),
                              x509.load_pem_x509_certificate(base64.b64decode(ca.crt)), 'EST')


def _gone(approval, data):
    if stored_ca(data) is None:
        return 'The EST CA no longer exists'
    return None


protocol_approval.register('est_enroll', _issue, gone=_gone, ask=_ask_directory, rehearse=_rehearse,
                          given_key=lambda data: data.get('operation') != 'serverkeygen')

