"""What anyone may send without signing in costs a bounded time, and the answer says why it is refused."""
import base64
import secrets

import pytest
from asn1crypto import ocsp as asn1_ocsp
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509 import ocsp

import api.ocsp_routes as ocsp_routes
from models import CA, db
from tests.test_ocsp_service import _build_asn1_request


# ---- OCSP ---------------------------------------------------------------------------------

@pytest.fixture(scope='module')
def issuers(app, create_ca, drop_new_cas_and_certificates):
    """The certificates of two CAs of this server that answer over OCSP."""
    ids = [create_ca(cn=f'OCSP bounds {secrets.token_hex(4)}')['id'] for _ in range(2)]
    with app.app_context():
        CA.query.filter(CA.id.in_(ids)).update({'ocsp_enabled': True})
        db.session.commit()
        return [x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, i).crt)) for i in ids]


def _cert_id(issuer, serial, algorithm=None):
    one = ocsp.OCSPRequestBuilder().add_certificate_by_hash(
        *_hashes(issuer, algorithm or hashes.SHA1()), serial, algorithm or hashes.SHA1()).build()
    return asn1_ocsp.OCSPRequest.load(one.public_bytes(serialization.Encoding.DER))[
        'tbs_request']['request_list'][0]['req_cert']


def _hashes(issuer, algorithm):
    found = []
    for content in (issuer.subject.public_bytes(serialization.Encoding.DER),
                    ocsp_routes._subject_public_key_bits(issuer)):
        digest = hashes.Hash(algorithm)
        digest.update(content)
        found.append(digest.finalize())
    return found


def _ask(client, cert_ids):
    r = client.post('/ocsp', data=_build_asn1_request(cert_ids), content_type='application/ocsp-request')
    return ocsp.load_der_ocsp_response(r.data)


@pytest.fixture
def searches(monkeypatch):
    seen, real = [], ocsp_routes._find_ca_by_issuer_hash
    monkeypatch.setattr(ocsp_routes, '_find_ca_by_issuer_hash', lambda *a: seen.append(a) or real(*a))
    return seen


def test_an_ocsp_request_takes_a_bounded_number_of_certificates(client, issuers, searches):
    answer = _ask(client, [_cert_id(issuers[0], n + 1) for n in range(ocsp_routes.MAX_CERT_IDS)])
    assert answer.response_status == ocsp.OCSPResponseStatus.SUCCESSFUL
    assert [single.serial_number for single in answer.responses] == list(range(1, ocsp_routes.MAX_CERT_IDS + 1))
    assert len(searches) == 1
    searches.clear()
    refused = _ask(client, [_cert_id(issuers[0], n + 1) for n in range(ocsp_routes.MAX_CERT_IDS + 1)])
    assert refused.response_status == ocsp.OCSPResponseStatus.MALFORMED_REQUEST and not searches


def test_each_issuer_of_an_ocsp_request_is_searched_once(client, issuers, searches):
    mixed = [_cert_id(issuers[0], n + 1, (hashes.SHA1(), hashes.SHA256())[n % 2]) for n in range(6)]
    assert _ask(client, mixed).response_status == ocsp.OCSPResponseStatus.SUCCESSFUL
    assert len(searches) == 2


def test_an_ocsp_request_for_two_cas_stops_at_the_second(client, issuers, searches):
    ids = [_cert_id(issuers[0], 1), _cert_id(issuers[1], 1), _cert_id(issuers[0], 1, hashes.SHA256())]
    assert _ask(client, ids).response_status == ocsp.OCSPResponseStatus.UNAUTHORIZED
    assert len(searches) == 2
