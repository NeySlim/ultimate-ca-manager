"""UCM keeps CRL numbers up to 2**63 - 1 on both backends: one above is refused by name before anything
is written, and a CA that reached the last one signs and numbers no other (RFC 5280 §5.2.3)."""
import json
import logging

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from tests.conftest import get_json
from tests.test_external_crl import BASE, _build_crl, _import_root_cert_only, _make_offline_root, _upload_pem

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

LAST = 2 ** 63 - 1
TWENTY_OCTETS = int.from_bytes(b'\x7f' + b'\xff' * 19, 'big')


@pytest.fixture
def keyless(auth_client):
    key, cert = _make_offline_root()
    return key, cert, _import_root_cert_only(auth_client, cert)['id']


def _written(app, ca_id):
    """The CRLs, the counter and the revocations of the CA."""
    from models import CA, RevokedSerial, db
    from models.crl import CRLMetadata, CRLNumberCounter
    from utils.crl_issuer import crl_issuer_key
    import base64
    with app.app_context():
        db.session.expire_all()
        ca = db.session.get(CA, ca_id)
        issuer = crl_issuer_key(x509.load_pem_x509_certificate(base64.b64decode(ca.crt)))
        return ([n for (n,) in db.session.query(CRLMetadata.crl_number).filter_by(ca_id=ca_id).order_by(CRLMetadata.crl_number)],
                db.session.query(CRLNumberCounter.last_number).filter_by(issuer_key=issuer).scalar(),
                RevokedSerial.query.filter_by(caref=ca.refid).count())


def _give_key_back(app, ca_id, key, **more):
    from models import CA, db
    from utils.key_codec import store_pem_bytes
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        ca.prv = store_pem_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        for name, value in more.items():
            setattr(ca, name, value)
        db.session.commit()


def test_the_last_number_is_accepted(app, auth_client, keyless):
    key, cert, ca_id = keyless
    answer = _upload_pem(auth_client, ca_id, _build_crl(key, cert, number=LAST))
    assert answer.status_code == 200, answer.data[:300]
    assert get_json(answer)['data']['crl_number'] == LAST
    assert _written(app, ca_id) == ([LAST], LAST, 0)


@pytest.mark.parametrize('number', [20261231130455123, LAST], ids=['date and time', '63 bits'])
def test_a_number_a_browser_rounds_is_also_sent_as_text(auth_client, keyless, number):
    """JSON numbers are doubles in JavaScript: above 2**53 only the text is exact. The number keeps its type."""
    key, cert, ca_id = keyless
    assert _upload_pem(auth_client, ca_id, _build_crl(key, cert, number=number)).status_code == 200
    listed = next(c for c in get_json(auth_client.get('/api/v2/crl'))['data'] if c['ca_id'] == ca_id)
    read = get_json(auth_client.get(f'/api/v2/crl/{ca_id}'))['data']
    for crl in (listed, read):
        assert crl['crl_number'] == number and type(crl['crl_number']) is int
        assert crl['crl_number_text'] == str(number)
        assert crl['base_crl_number'] is None and crl['base_crl_number_text'] is None


def test_an_uploaded_crl_without_a_number_shows_none(app, auth_client, keyless):
    """`openssl ca -gencrl` may write no CRLNumber: UCM's own count orders the CRL and is not its number."""
    key, cert, ca_id = keyless
    for count in (1, 2):
        answer = _upload_pem(auth_client, ca_id, _build_crl(key, cert, with_number=False))
        assert answer.status_code == 200, answer.data[:300]
        listed = next(c for c in get_json(auth_client.get('/api/v2/crl'))['data'] if c['ca_id'] == ca_id)
        read = get_json(auth_client.get(f'/api/v2/crl/{ca_id}'))['data']
        for crl in (get_json(answer)['data'], listed, read):
            assert crl['crl_number_text'] is None
            assert crl['crl_number'] == count
    assert _written(app, ca_id) == ([1, 2], 2, 0)


def test_a_crl_signed_by_ucm_shows_its_number(app, auth_client, keyless):
    key, _, ca_id = keyless
    _give_key_back(app, ca_id, key, cdp_enabled=True)
    assert auth_client.post(f'/api/v2/crl/{ca_id}/regenerate', data=json.dumps({}), content_type='application/json').status_code == 200
    crl = get_json(auth_client.get(f'/api/v2/crl/{ca_id}'))['data']
    assert crl['crl_number_text'] == str(crl['crl_number'])


def test_a_delta_crl_sends_both_its_numbers_as_text():
    from datetime import datetime
    from models.crl import CRLMetadata
    row = CRLMetadata(ca_id=1, crl_number=LAST, base_crl_number=LAST - 1, is_delta=True,
                      this_update=datetime(2026, 12, 31), next_update=datetime(2027, 1, 7)).to_dict()
    assert (row['crl_number_text'], row['base_crl_number_text']) == (str(LAST), str(LAST - 1))
    assert (row['crl_number'], row['base_crl_number']) == (LAST, LAST - 1)


@pytest.mark.parametrize('number', [LAST + 1, TWENTY_OCTETS], ids=['64 bits', '20 octets'])
def test_a_number_above_the_limit_is_refused_by_name(app, auth_client, keyless, number):
    from datetime import datetime, timezone
    key, cert, ca_id = keyless
    assert _upload_pem(auth_client, ca_id, _build_crl(key, cert, number=3)).status_code == 200
    before = _written(app, ca_id)
    entries = [(77, datetime.now(timezone.utc), x509.ReasonFlags.superseded)]

    answer = _upload_pem(auth_client, ca_id, _build_crl(key, cert, number=number, entries=entries))

    assert answer.status_code == 400, answer.data[:300]
    assert str(number) in get_json(answer)['message'] and str(LAST) in get_json(answer)['message']
    assert _written(app, ca_id) == before == ([3], 3, 0)


def test_a_number_too_long_to_print_is_refused_by_its_size(app, auth_client, keyless):
    key, cert, ca_id = keyless
    answer = _upload_pem(auth_client, ca_id, _build_crl(key, cert, number=1 << 20000))
    assert answer.status_code == 400
    assert '20001 bits' in get_json(answer)['message'] and str(LAST) in get_json(answer)['message']
    assert _written(app, ca_id) == ([], None, 0)


def test_at_the_limit_a_crl_without_a_number_is_refused(app, auth_client, keyless):
    key, cert, ca_id = keyless
    assert _upload_pem(auth_client, ca_id, _build_crl(key, cert, number=LAST)).status_code == 200

    answer = _upload_pem(auth_client, ca_id, _build_crl(key, cert, with_number=False))

    assert answer.status_code == 400, answer.data[:300]
    assert f'CRL number {LAST}' in get_json(answer)['message']
    assert _written(app, ca_id) == ([LAST], LAST, 0)


def test_at_the_limit_ucm_signs_no_crl_and_says_why(app, auth_client, keyless):
    key, cert, ca_id = keyless
    assert _upload_pem(auth_client, ca_id, _build_crl(key, cert, number=LAST)).status_code == 200
    _give_key_back(app, ca_id, key, cdp_enabled=True, delta_crl_enabled=True)

    for route in ('regenerate', 'delta/regenerate'):
        answer = auth_client.post(f'/api/v2/crl/{ca_id}/{route}', data=json.dumps({}), content_type='application/json')
        assert answer.status_code == 409, (route, answer.data[:300])
        assert f'CRL number {LAST}' in get_json(answer)['message'], route
        assert _written(app, ca_id) == ([LAST], LAST, 0), route


def test_the_last_number_is_given_once(app, auth_client, keyless, caplog):
    """The complete CRL takes the last number: its delta has none left, and the CRL stands."""
    from services.crl import CRLService
    key, cert, ca_id = keyless
    assert _upload_pem(auth_client, ca_id, _build_crl(key, cert, number=LAST - 1)).status_code == 200
    _give_key_back(app, ca_id, key, cdp_enabled=True, delta_crl_enabled=True)
    with app.app_context(), caplog.at_level(logging.WARNING):
        assert CRLService.generate_crl(ca_id).crl_number == LAST
    assert f'CRL number {LAST}' in caplog.text
    assert _written(app, ca_id) == ([LAST - 1, LAST], LAST, 0)


def test_the_cause_kept_is_not_the_module_of_an_hsm_key():
    from types import SimpleNamespace
    from services.crl import failures
    from services.crl.numbering import CRLNumbersExhausted
    assert failures.failure_cause(SimpleNamespace(uses_hsm=True), CRLNumbersExhausted()) == failures.SIGNING_ERROR
