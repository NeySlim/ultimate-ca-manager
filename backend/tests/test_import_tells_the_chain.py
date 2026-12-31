"""POST /certificates/import keeps the right certificate whatever the order of the file, and tells the
CAs the file holds that UCM does not have."""
import io
import itertools

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs7, pkcs12

from models import CA, Certificate, db
from models.truststore import TrustedCertificate
from utils.cert_issuer import stored_private_key_matches
from tests.ca_scope_support import world  # noqa: F401  (fixture)
from tests.chain_pki_support import PASSWORD, Pki, dn, key_pem, new_key, pem, sha256, sign

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')
URL = '/api/v2/certificates/import'


@pytest.fixture
def pki(app):
    made = Pki()
    yield made
    with app.app_context():
        db.session.rollback()
        TrustedCertificate.query.filter(TrustedCertificate.name.like(f'%{made.tag}')).delete()
        db.session.commit()


def _send(client, text, **form):
    return client.post(URL, data={'pem_content': text, **form})


def _upload(client, data, name, **form):
    return client.post(URL, data={'file': (io.BytesIO(data), name), **form}, content_type='multipart/form-data')


def _data(r, status=201):
    assert r.status_code == status, r.data[:500]
    return r.get_json()['data']


@pytest.mark.parametrize('order', list(itertools.permutations(range(3))))
@pytest.mark.parametrize('with_key', [True, False])
def test_the_order_of_the_file_does_not_count(auth_client, pki, order, with_key):
    certs = [pki.leaf, pki.inter, pki.root]
    text = ''.join(pem(certs[i]) for i in order) + (key_pem(pki.leaf_key) if with_key else '')
    data = _data(_send(auth_client, text))
    assert data['subject'] == dn(pki.leaf) and data['has_private_key'] is with_key
    assert [c['subject'] for c in data['file_cas']] == [dn(pki.inter), dn(pki.root)]


@pytest.mark.parametrize('make, name', [
    (lambda p: pkcs7.serialize_certificates([p.root, p.inter, p.leaf], serialization.Encoding.DER), 'c.p7b'),
    (lambda p: pkcs7.serialize_certificates([p.root, p.inter, p.leaf], serialization.Encoding.PEM), 'c.p7b'),
    (lambda p: pkcs12.serialize_key_and_certificates(
        b'x', p.leaf_key, p.leaf, [p.root, p.inter],
        serialization.BestAvailableEncryption(PASSWORD.encode())), 'c.pfx'),
])
def test_the_other_formats_too(auth_client, pki, make, name):
    data = _data(_upload(auth_client, make(pki), name, password=PASSWORD))
    assert data['subject'] == dn(pki.leaf)
    assert {c['subject'] for c in data['file_cas']} == {dn(pki.inter), dn(pki.root)}


def test_the_cas_of_the_file_are_told(app, auth_client, pki):
    with app.app_context():
        pki.hold(pki.inter)
    r = _send(auth_client, pem(pki.leaf) + pem(pki.inter) + pem(pki.root))
    data = _data(r)
    assert data['file_cas'] == [
        {'subject': dn(pki.inter), 'fingerprint_sha256': sha256(pki.inter), 'in_chain': True,
         'known': True, 'imported': False},
        {'subject': dn(pki.root), 'fingerprint_sha256': sha256(pki.root), 'in_chain': True,
         'known': False, 'imported': False}]
    assert [d['code'] for d in data['warning_details']] == ['file_cas_not_imported']
    assert data['warning_details'][0]['subjects'] == [dn(pki.root)]
    assert dn(pki.root) in data['warnings'][0] and dn(pki.inter) not in data['warnings'][0]
    assert data['warnings'][0] in r.get_json()['message']


def test_a_ca_of_the_trust_store_is_known(app, auth_client, pki):
    with app.app_context():
        pki.hold(pki.inter)
        pki.trust(pki.root)
    data = _data(_send(auth_client, pem(pki.leaf) + pem(pki.inter) + pem(pki.root)))
    assert [c['known'] for c in data['file_cas']] == [True, True] and data['warnings'] == []


def test_a_homonym_of_another_key_is_not_known(app, auth_client, pki):
    other = Pki(pki.tag)
    with app.app_context():
        other.hold(other.inter)
    data = _data(_send(auth_client, pem(pki.leaf) + pem(pki.inter)))
    assert [c['known'] for c in data['file_cas']] == [False]


def test_a_file_of_one_certificate_says_nothing(auth_client, pki):
    r = _send(auth_client, pem(pki.leaf) + pem(pki.leaf) + key_pem(pki.leaf_key))
    data = _data(r)
    assert (data['file_cas'], data['warnings'], data['warning_details']) == ([], [], [])
    assert r.get_json()['message'].endswith('imported successfully')


def test_an_update_tells_it_too(auth_client, pki):
    _data(_send(auth_client, pem(pki.leaf)))
    data = _data(_send(auth_client, pem(pki.inter) + pem(pki.leaf)), 200)
    assert data['subject'] == dn(pki.leaf) and data['file_cas'][0]['known'] is False and data['warnings']


def test_a_ca_out_of_the_chain_is_told_apart(auth_client, pki):
    stray = sign(f'Stray {pki.tag}', new_key(), ca=True)
    data = _data(_send(auth_client, pem(stray) + pem(pki.leaf) + pem(pki.inter)))
    assert data['subject'] == dn(pki.leaf)
    assert {c['subject']: c['in_chain'] for c in data['file_cas']} == {dn(pki.inter): True, dn(stray): False}
    details = {d['code']: d['subjects'] for d in data['warning_details']}
    assert details == {'file_cas_not_imported': [dn(pki.inter)], 'file_certificates_ignored': [dn(stray)]}


def test_two_final_certificates_are_refused_by_name(app, auth_client, pki):
    second = sign(f'mail-{pki.tag}.example.com', new_key(), pki.inter, pki.inter_key)
    with app.app_context():
        before = Certificate.query.count()
    for text in (pem(pki.leaf) + pem(second), pem(second) + pem(pki.inter) + pem(pki.leaf)):
        r = _send(auth_client, text)
        assert r.status_code == 400
        body = r.get_json()
        assert dn(pki.leaf) in body['message'] and dn(second) in body['message']
        assert body['details']['code'] == 'several_certificates'
    with app.app_context():
        assert Certificate.query.count() == before


@pytest.mark.parametrize('first', [True, False])
def test_the_key_decides_between_two_final_certificates(auth_client, pki, first):
    second = sign(f'mail-{pki.tag}.example.com', new_key(), pki.inter, pki.inter_key)
    certs = [pki.leaf, second] if first else [second, pki.leaf]
    data = _data(_send(auth_client, ''.join(map(pem, certs)) + key_pem(pki.leaf_key)))
    assert data['subject'] == dn(pki.leaf) and data['has_private_key']
    assert [d['subjects'] for d in data['warning_details']] == [[dn(second)]]


def test_a_key_of_no_certificate_of_the_file_is_refused(auth_client, pki):
    r = _send(auth_client, pem(pki.inter) + pem(pki.leaf) + key_pem(new_key()))
    assert r.status_code == 400 and 'does not match' in r.get_json()['message']


@pytest.mark.parametrize('ca_key_first', [True, False])
def test_the_key_of_a_ca_beside_that_of_the_certificate(app, auth_client, pki, ca_key_first):
    """The certificate keeps its own key, in either order, and the CA's is told as ignored, never stored."""
    keys = [key_pem(pki.inter_key), key_pem(pki.leaf_key)]
    r = _send(auth_client, pem(pki.leaf) + pem(pki.inter) + ''.join(keys if ca_key_first else keys[::-1]))
    data = _data(r)
    assert data['subject'] == dn(pki.leaf) and data['has_private_key']
    assert [d['code'] for d in data['warning_details']] == ['file_cas_not_imported', 'file_keys_ignored']
    with app.app_context():
        held = db.session.get(Certificate, data['id'])
        assert stored_private_key_matches(held.prv, pki.leaf, context='test')


def test_a_file_of_cas_keeps_the_one_that_issued_no_other(app, auth_client, pki):
    data = _data(_send(auth_client, pem(pki.root) + pem(pki.inter)))
    assert data['subject'] == dn(pki.inter)
    assert [c['subject'] for c in data['file_cas']] == [dn(pki.root)]
    with app.app_context():
        assert CA.query.filter_by(subject=dn(pki.root)).count() == 0


def test_an_unreadable_block_after_the_first_is_told(auth_client, pki):
    broken = '-----BEGIN CERTIFICATE-----\nbm90IGEgY2VydA==\n-----END CERTIFICATE-----\n'
    data = _data(_send(auth_client, pem(pki.leaf) + broken))
    assert [d['code'] for d in data['warning_details']] == ['file_blocks_unreadable']


def test_a_limited_account_learns_nothing_of_the_cas_it_may_not_read(app, pki, world):  # noqa: F811
    """The same answer whether the other CA is stored or not."""
    second = sign(f'mail-{pki.tag}.example.com', new_key(), pki.inter, pki.inter_key)
    with app.app_context():
        pki.hold(pki.inter)
        issuing = CA.query.filter_by(subject=dn(pki.inter)).first().id
    client, _ = world.login(world.user(custom_role=world.role(
        [], ['write:certificates', 'read:cas'], [issuing])))
    absent = _data(_send(client, pem(pki.leaf) + pem(pki.inter) + pem(pki.root)))
    with app.app_context():
        pki.hold(pki.root)
    held = _data(_send(client, pem(second) + pem(pki.inter) + pem(pki.root)))
    assert [c['known'] for c in absent['file_cas']] == [True, None]
    assert absent['file_cas'] == held['file_cas'] and absent['warnings'] == held['warnings']
    assert 'can read' in absent['warnings'][0]


def test_the_ca_import_still_reads_the_first_certificate(app, auth_client, pki):
    r = auth_client.post('/api/v2/cas/import', data={'pem_content': pem(pki.root) + pem(pki.inter)})
    assert r.status_code == 201 and r.get_json()['data']['subject'] == dn(pki.root)


def test_two_certificates_of_one_key_with_that_key(app, auth_client, pki):
    """The old and the renewed certificate: the refusal tells them apart and does not ask for the key it was given."""
    renewed = sign(f'www-{pki.tag}.example.com', pki.leaf_key, pki.inter, pki.inter_key, days=60)
    r = _send(auth_client, pem(pki.leaf) + pem(renewed) + key_pem(pki.leaf_key) + pem(pki.inter))
    message = r.get_json()['message']
    assert r.status_code == 400 and 'or its private key' not in message, message
    for cert in (pki.leaf, renewed):
        assert f'serial {cert.serial_number:x}, until {cert.not_valid_after_utc:%Y-%m-%d}' in message
    with app.app_context():
        assert Certificate.query.filter(Certificate.subject.like(f'%{pki.tag}%')).count() == 0
    # The advice holds: one of them, with its key and its chain
    data = _data(_send(auth_client, pem(renewed) + key_pem(pki.leaf_key) + pem(pki.inter)))
    assert data['has_private_key'] is True
