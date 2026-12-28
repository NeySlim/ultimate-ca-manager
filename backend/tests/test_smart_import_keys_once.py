"""An import reads each private key once and matches it by public key, whatever the order of the
files, bounds what it accepts, and lets the other requests run between two objects."""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from services.smart_import.importer import SmartImporter
from services.smart_import.parser import MAX_OBJECTS, MAX_PRIVATE_KEYS, ObjectType, SmartParser
from services.smart_import.matcher import KeyMatcher
from tests.conftest import get_json
from utils import pkcs12_layers

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _key_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


def _cert_pem(key, cn):
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.now(timezone.utc)
    return (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=90)).sign(key, hashes.SHA256())
            .public_bytes(serialization.Encoding.PEM).decode())


def _csr_pem(key, cn):
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    return (x509.CertificateSigningRequestBuilder().subject_name(name).sign(key, hashes.SHA256())
            .public_bytes(serialization.Encoding.PEM).decode())


@pytest.fixture
def key_loads(monkeypatch):
    """Every private key pyca is asked to read."""
    loads = []
    for name in ('load_pem_private_key', 'load_der_private_key'):
        real = getattr(serialization, name)
        monkeypatch.setattr(serialization, name,
                            lambda data, *a, _real=real, **k: loads.append(bytes(data)) or _real(data, *a, **k))
    return loads


def _bundle(prefix, count=12):
    keys = [ec.generate_private_key(ec.SECP256R1()) for _ in range(count)]
    certs = [_cert_pem(k, f'{prefix}-{i}.example.com') for i, k in enumerate(keys)]
    return certs, [_key_pem(k) for k in reversed(keys)]


def test_an_analysis_reads_each_key_once(app, key_loads):
    certs, keys = _bundle('once')
    with app.app_context():
        matching = SmartImporter().analyze(''.join(certs + keys)).matching
    assert sorted(matching['matched_pairs']) == [(12 + i, 11 - i) for i in range(12)]
    assert len(key_loads) == len(keys)


def test_an_import_reads_each_key_once(app, key_loads):
    from models import Certificate, db
    certs, keys = _bundle('once-run')
    with app.app_context():
        result = SmartImporter().execute(''.join(certs + keys))
        assert (result.success, result.certificates_imported, result.keys_matched) == (True, 12, 12)
        for cid in result.imported_ids['certificates']:
            db.session.delete(db.session.get(Certificate, cid))
        db.session.commit()
    assert len(key_loads) == len(keys)


def test_the_match_keeps_the_order_of_the_files():
    """One key, two certificates and a request: the first certificate takes it; two copies of the key, both."""
    key, other = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    first, second = _cert_pem(key, 'a.example.com'), _cert_pem(key, 'b.example.com')
    objects = SmartParser().parse(first + second + _key_pem(key) + _csr_pem(key, 'a') + _key_pem(other)
                                  + _csr_pem(other, 'c'))
    assert [o.type for o in objects] == [ObjectType.CERTIFICATE, ObjectType.CERTIFICATE, ObjectType.PRIVATE_KEY,
                                         ObjectType.CSR, ObjectType.PRIVATE_KEY, ObjectType.CSR]
    assert KeyMatcher().match_all(objects) == {
        'matched_pairs': [(2, 0)], 'orphan_keys': [], 'certs_without_key': [1], 'csr_key_pairs': [(5, 4)]}
    objects = SmartParser().parse(first + second + _key_pem(key) * 3 + _csr_pem(key, 'a'))
    assert KeyMatcher().match_all(objects) == {
        'matched_pairs': [(2, 0), (3, 1)], 'orphan_keys': [], 'certs_without_key': [], 'csr_key_pairs': [(5, 4)]}


def test_a_key_left_sealed_matches_nothing():
    key = ec.generate_private_key(ec.SECP256R1())
    sealed = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.BestAvailableEncryption(b'secret')).decode()
    text = _cert_pem(key, 'sealed.example.com') + sealed
    assert KeyMatcher().match_all(SmartParser().parse(text))['orphan_keys'] == [1]
    assert KeyMatcher().match_all(SmartParser().parse(text, 'secret'))['matched_pairs'] == [(1, 0)]


@pytest.mark.parametrize('route', ['analyze', 'execute'])
def test_too_many_keys_or_objects_are_refused_before_any_is_read(auth_client, key_loads, route):
    block = '-----BEGIN {0}-----\nAAAA\n-----END {0}-----\n'
    for label, count, bound in (('PRIVATE KEY', MAX_PRIVATE_KEYS, 'private keys'),
                                ('RSA PRIVATE KEY', MAX_PRIVATE_KEYS, 'private keys'),
                                ('CERTIFICATE', MAX_OBJECTS, 'PEM blocks')):
        half = block.format(label) * (count // 2)
        r = auth_client.post(f'/api/v2/import/{route}', json={'parts': [
            {'name': 'a.pem', 'content': half}, {'name': 'b.pem', 'content': half + block.format(label)}]})
        assert r.status_code == 413, r.data[:200]
        assert f'at most {count}' in get_json(r)['message'] and bound in get_json(r)['message']
    assert key_loads == []


def test_the_analysis_asks_for_the_right_to_import(viewer_client, create_user, app):
    key = ec.generate_private_key(ec.SECP256R1())
    body = {'content': _cert_pem(key, 'right.example.com')}
    assert viewer_client.post('/api/v2/import/analyze', json=body).status_code == 403
    user = create_user(role='operator')
    client = app.test_client()
    assert client.post('/api/v2/auth/login', json={
        'username': user['username'], 'password': 'TestPass123!'}).status_code == 200
    assert client.post('/api/v2/import/analyze', json=body).status_code == 200


def test_a_scrypt_that_fits_in_memory_is_still_refused_when_it_costs_too_much():
    assert not pkcs12_layers.scrypt_refused(2 ** 14, 8, 1)
    assert pkcs12_layers.scrypt_refused(2 ** 16, 1, 2 ** 16)  # 24 MB, hours of work


def test_one_pkcs12_cannot_ask_for_many_long_derivations(monkeypatch):
    """pyca derives every key of a container in one call: their sum is bounded, not only each."""
    from cryptography.hazmat.primitives.serialization import pkcs12
    from services.smart_import import parser
    key = ec.generate_private_key(ec.SECP256R1())
    enc = (serialization.PrivateFormat.PKCS12.encryption_builder().kdf_rounds(1000)
           .key_cert_algorithm(pkcs12.PBES.PBESv2SHA256AndAES256CBC).build(b'pw'))
    data = pkcs12.serialize_key_and_certificates(
        b'n', key, x509.load_pem_x509_certificate(_cert_pem(key, 'p12.example.com').encode()), None, enc)
    assert len(SmartParser().parse(data, 'pw')) == 2
    monkeypatch.setattr(parser, 'MAX_PKCS12_ITERATIONS', 1999)
    monkeypatch.setattr(parser, 'load_key_and_certificates', lambda *a: pytest.fail('derived'))
    only, = SmartParser().parse(data, 'pw')
    assert 'Key derivation refused' in only.error


def test_the_other_requests_run_while_keys_are_read():
    """Under gevent, as in production, another greenlet gets a turn for each key and certificate."""
    script = (
        'from gevent import monkey; monkey.patch_all()\n'
        'import gevent, sys, services.cert_service\n'
        'from services.smart_import.parser import SmartParser\n'
        'from utils import cooperative\n'
        'cooperative.HELD_SECONDS = 0\n'
        'turns = [0]\n'
        'def other():\n'
        '    while True:\n'
        '        turns[0] += 1; gevent.sleep(0)\n'
        'gevent.spawn(other)\n'
        'text = sys.stdin.read()\n'
        'found = len(SmartParser().parse(text))\n'
        'print(found, turns[0])\n')
    certs, keys = _bundle('turns', 10)
    out = subprocess.run([sys.executable, '-c', script], input=''.join(certs + keys), text=True, timeout=60,
                         capture_output=True, cwd=BACKEND, env={**os.environ, 'PYTHONPATH': BACKEND})
    assert out.returncode == 0, out.stderr
    found, turns = map(int, out.stdout.split()[-2:])
    assert found == 20 and turns >= 20
