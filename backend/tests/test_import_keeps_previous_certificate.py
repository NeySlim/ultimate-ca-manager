"""Importing another certificate over a stored one keeps the certificate and key it replaces, as a renewal does."""
import base64
import threading
import uuid
from datetime import timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from models import Certificate, RevokedSerial, db
from services.cert import versions
from tests.conftest import get_json
from tests.test_renewal_in_place import _ca_parts, _now, _pkcs8, _state, ca, leaf, rows  # noqa: F401
from utils.key_codec import load_pem_bytes


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def _next(app, ca_id, cid, key, serial=None):
    """Another certificate of the same subject and issuer, for *key*."""
    _, ca_cert, ca_key = _ca_parts(app, ca_id)
    held = x509.load_pem_x509_certificate(base64.b64decode(_state(app, cid)['crt']))
    return (x509.CertificateBuilder().subject_name(held.subject).issuer_name(ca_cert.subject)
            .public_key(key.public_key()).serial_number(serial or x509.random_serial_number())
            .not_valid_before(_now() - timedelta(hours=1)).not_valid_after(_now() + timedelta(days=60))
            .sign(ca_key, hashes.SHA256()))


def _import(client, cert, key=None):
    r = client.post('/api/v2/certificates/import', content_type='multipart/form-data',
                    data={'pem_content': _pem(cert) + (_pkcs8(key).decode() if key else '')})
    assert r.status_code == 200, r.data
    return get_json(r)


def _clear(prv):
    return _pkcs8(serialization.load_pem_private_key(load_pem_bytes(prv, context='test'), None)) if prv else None


def _kept(app, cid):
    """(crt, serial, clear key, caref, policy, revoked) of each earlier certificate, latest first."""
    with app.app_context():
        return [(v.crt, v.serial_number, _clear(v.prv), v.caref,
                 v.old_certificate_policy, v.revoked) for v in versions.versions_of(cid)]


def _key(app, cid):
    with app.app_context():
        return _clear(db.session.get(Certificate, cid).prv)


@pytest.mark.parametrize('with_key', [True, False])
def test_the_replaced_certificate_and_its_key_stay(app, auth_client, ca, leaf, with_key):  # noqa: F811
    cid = leaf(f'kept-{uuid.uuid4().hex[:8]}.test')
    before, old_key, key = _state(app, cid), _key(app, cid), ec.generate_private_key(ec.SECP256R1())
    answer = _import(auth_client, _next(app, ca['id'], cid, key), key if with_key else None)
    assert answer['data']['id'] == cid
    refid = _ca_parts(app, ca['id'])[0]
    assert old_key and _kept(app, cid) == [(before['crt'], before['serial'], old_key, refid, 'keep', False)]
    assert _key(app, cid) == (_pkcs8(key) if with_key else None)
    if not with_key:
        assert 'previous version' in answer['message']
    # The old key is one an operator can still take out
    listed = get_json(auth_client.get(f'/api/v2/certificates/{cid}/versions'))['data']
    assert [v['has_private_key'] for v in listed] == [True]


def test_each_import_keeps_the_one_before_and_the_same_one_nothing(app, auth_client, ca, leaf):  # noqa: F811
    cid = leaf(f'twice-{uuid.uuid4().hex[:8]}.test')
    first, keys = _state(app, cid), [ec.generate_private_key(ec.SECP256R1()) for _ in range(2)]
    certs = [_next(app, ca['id'], cid, key) for key in keys]
    for cert, key in zip(certs, keys):
        _import(auth_client, cert, key)
        _import(auth_client, cert, key)
    assert [k[1] for k in _kept(app, cid)] == [str(certs[0].serial_number), first['serial']]
    assert _kept(app, cid)[0][2] == _pkcs8(keys[0])


def test_the_revocation_stays_with_the_certificate_it_is_of(app, auth_client, ca, leaf):  # noqa: F811
    cid = leaf(f'revoked-{uuid.uuid4().hex[:8]}.test')
    assert auth_client.post(f'/api/v2/certificates/{cid}/revoke', json={'reason': 'keyCompromise'}).status_code == 200
    key = ec.generate_private_key(ec.SECP256R1())
    _import(auth_client, _next(app, ca['id'], cid, key), key)
    after = _state(app, cid)
    assert not after['revoked'] and after['superseded'] == 0
    with app.app_context():
        version = versions.versions_of(cid)[0]
        assert (version.revoked, version.revoke_reason) == (True, 'keyCompromise')
        assert RevokedSerial.query.filter_by(certificate_id=version.id).count() == 1


def test_another_certificate_of_the_same_serial_keeps_the_key_too(app, auth_client, ca, leaf):  # noqa: F811
    """A serial is unique under its CA in UCM: the earlier row then names no CA."""
    cid = leaf(f'serial-{uuid.uuid4().hex[:8]}.test')
    before, old_key, key = _state(app, cid), _key(app, cid), ec.generate_private_key(ec.SECP256R1())
    _import(auth_client, _next(app, ca['id'], cid, key, serial=int(before['serial'])), key)
    assert _kept(app, cid) == [(before['crt'], before['serial'], old_key, None, 'keep', False)]


def test_a_refused_import_keeps_everything_as_it_was(app, auth_client, ca, leaf, monkeypatch):  # noqa: F811
    from api.v2.certificates import cert_import
    from utils.response import error_response
    cid = leaf(f'refused-{uuid.uuid4().hex[:8]}.test')
    before, key = _state(app, cid), ec.generate_private_key(ec.SECP256R1())
    cert = _next(app, ca['id'], cid, key)

    def refused(logger, message, *a, **k):
        db.session.rollback()
        return False, error_response(message, 500)
    monkeypatch.setattr(cert_import, 'safe_commit', refused)
    r = auth_client.post('/api/v2/certificates/import', content_type='multipart/form-data',
                         data={'pem_content': _pem(cert) + _pkcs8(key).decode()})
    assert r.status_code == 500
    assert _state(app, cid) == before and _kept(app, cid) == []


@pytest.mark.postgres
def test_of_two_imports_at_once_the_second_keeps_the_certificate_of_the_first(app, auth_client, ca, leaf, monkeypatch):  # noqa: F811
    from api.v2.certificates import cert_import
    with app.app_context():
        if db.engine.dialect.name != 'postgresql':
            pytest.skip('SQLite has no row lock')
    cid = leaf(f'race-{uuid.uuid4().hex[:8]}.test')
    first, keys = _state(app, cid), [ec.generate_private_key(ec.SECP256R1()) for _ in range(2)]
    certs = [_next(app, ca['id'], cid, key) for key in keys]
    other = app.test_client()
    assert other.post('/api/v2/auth/login/password', json={'username': 'admin', 'password': 'changeme123'}).status_code == 200
    commit, answers, second = cert_import.safe_commit, [], []

    def committing(*args, **kwargs):
        if not second:
            second.append(threading.Thread(target=lambda: answers.append(_import(other, certs[1], keys[1]))))
            second[0].start()
            second[0].join(2)
            assert not answers, 'the second import waits for the first'
        return commit(*args, **kwargs)
    monkeypatch.setattr(cert_import, 'safe_commit', committing)
    _import(auth_client, certs[0], keys[0])
    second[0].join(20)
    assert len(answers) == 1
    assert [k[1] for k in _kept(app, cid)] == [str(certs[0].serial_number), first['serial']]
