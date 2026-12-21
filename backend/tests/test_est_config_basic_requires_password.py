"""EST configuration: a username (or the empty one allowed) is not saved without a password,
since HTTP Basic is only evaluated with a password on file; a saved state already in that shape
stays saveable when the request leaves those fields as they are (RFC 7030 §3.2.3, RFC 7617 §2)."""
import base64

import pytest

from models import CA, SystemConfig, db
from tests.test_est_rfc7030 import _make_csr, _post_csr

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

# Every key a PATCH of the whole configuration read back writes
KEYS = ('est_enabled', 'est_ca_refid', 'est_username', 'est_password', 'est_allow_empty_username',
        'est_validity_days', 'est_validity_seconds', 'est_response_include_chain', 'est_labels',
        'est_csrattrs_legacy_encoding', 'est_ignore_challenge_password')


def _get(key):
    row = SystemConfig.query.filter_by(key=key).first()
    return row.value if row else None


def _put(key, value):
    row = SystemConfig.query.filter_by(key=key).first()
    if value is None:
        if row is not None:
            db.session.delete(row)
    elif row is None:
        db.session.add(SystemConfig(key=key, value=value))
    else:
        row.value = value


@pytest.fixture
def est_blank(app, create_ca):
    """EST on, a CA, no username, no password, empty username not allowed; restored after."""
    ca_data = create_ca(cn='EST Basic password CA')
    with app.app_context():
        before = {key: _get(key) for key in KEYS}
        ca = db.session.get(CA, ca_data['id'])
        for key, value in (('est_enabled', 'true'), ('est_ca_refid', ca.refid), ('est_username', ''),
                           ('est_password', ''), ('est_allow_empty_username', 'false'),
                           ('est_validity_days', '30'), ('est_validity_seconds', '')):
            _put(key, value)
        db.session.commit()
    yield ca_data
    with app.app_context():
        for key, value in before.items():
            _put(key, value)
        db.session.commit()


def _stored(app, key):
    with app.app_context():
        db.session.expire_all()
        return _get(key)


def _refused(r, field):
    assert r.status_code == 400, r.get_json()
    body = r.get_json()
    assert body['details'] == {'reason': 'est_password_required' if field == 'password'
                               else 'est_username_invalid', 'field': field}
    return body


def test_username_without_password_is_refused_and_nothing_written(app, auth_client, est_blank):
    r = auth_client.patch('/api/v2/est/config', json={'username': 'est', 'enabled': False})
    body = _refused(r, 'password')
    assert 'needs a password' in body['message']
    assert _stored(app, 'est_username') == ''
    assert _stored(app, 'est_enabled') == 'true'


def test_username_with_password_then_a_new_username(app, auth_client, est_blank):
    r = auth_client.patch('/api/v2/est/config', json={'username': 'est', 'password': 'secret-1'})
    assert r.status_code == 200, r.get_json()
    r = auth_client.patch('/api/v2/est/config', json={'username': 'est2'})
    assert r.status_code == 200, r.get_json()
    assert _stored(app, 'est_username') == 'est2'


def test_the_username_is_stripped(app, auth_client, est_blank):
    r = auth_client.patch('/api/v2/est/config', json={'username': '  est  ', 'password': 'secret-1'})
    assert r.status_code == 200, r.get_json()
    assert _stored(app, 'est_username') == 'est'


def test_a_blank_username_counts_as_none(app, auth_client, est_blank):
    r = auth_client.patch('/api/v2/est/config', json={'username': '   '})
    assert r.status_code == 200, r.get_json()
    assert _stored(app, 'est_username') == ''


def test_empty_username_allowed_without_password_is_refused(app, auth_client, est_blank):
    r = auth_client.patch('/api/v2/est/config', json={'allow_empty_username': True})
    _refused(r, 'password')
    assert _stored(app, 'est_allow_empty_username') == 'false'


def test_a_colon_in_the_username_is_refused(app, auth_client, est_blank):
    r = auth_client.patch('/api/v2/est/config', json={'username': 'a:b', 'password': 'secret-1'})
    body = _refused(r, 'username')
    assert 'colon' in body['message']
    assert _stored(app, 'est_username') == ''
    assert _stored(app, 'est_password') == ''


def test_clearing_the_username_keeps_the_password(app, auth_client, est_blank):
    assert auth_client.patch('/api/v2/est/config',
                             json={'username': 'est', 'password': 'secret-1'}).status_code == 200
    r = auth_client.patch('/api/v2/est/config', json={'username': ''})
    assert r.status_code == 200, r.get_json()
    assert _stored(app, 'est_username') == ''
    assert _stored(app, 'est_password')


def test_inherited_username_without_password_saves_back(app, auth_client, est_blank):
    with app.app_context():
        _put('est_username', 'legacy')
        db.session.commit()
    config = auth_client.get('/api/v2/est/config').get_json()['data']
    assert config['username'] == 'legacy' and config['password_set'] is False
    # The screen sends back what it read, with the other settings changed
    r = auth_client.patch('/api/v2/est/config', json={**config, 'enabled': True, 'username': 'legacy',
                                                       'response_include_chain': True})
    assert r.status_code == 200, r.get_json()
    assert _stored(app, 'est_response_include_chain') == 'true'
    # Changing the username keeps the refusal
    _refused(auth_client.patch('/api/v2/est/config', json={'username': 'other'}), 'password')


def test_a_saved_username_and_password_authenticate_simpleenroll(app, client, auth_client, est_blank):
    r = auth_client.patch('/api/v2/est/config', json={'username': ' device ', 'password': 'secret-9'})
    assert r.status_code == 200, r.get_json()
    csr, _ = _make_csr('basic-after-save.example.test')
    token = base64.b64encode(b'device:secret-9').decode()
    r = _post_csr(client, 'simpleenroll', csr, headers={'Authorization': f'Basic {token}'})
    assert r.status_code == 200, r.data
