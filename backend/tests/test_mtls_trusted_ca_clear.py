"""The mTLS trusted CA can be cleared, so that the CA can be deleted (#522).

A CA named by a setting is not deleted, and the refusal says to clear the
setting. Left out of the body the trusted CA is kept; ``null`` or ``""`` clears
it, as on the other CA settings. mTLS may be on without one: behind a proxy that
verifies the client certificates, sign-in needs no trusted CA.
"""
import pytest

from models import SystemConfig, User, db

SETTINGS = '/api/v2/mtls/settings'
KEYS = ('mtls_enabled', 'mtls_required', 'mtls_trusted_ca_id')

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture(autouse=True)
def settings_put_back(app):
    with app.app_context():
        before = {r.key: r.value for r in SystemConfig.query.filter(SystemConfig.key.in_(KEYS))}
    yield
    with app.app_context():
        SystemConfig.query.filter(SystemConfig.key.in_(KEYS)).delete()
        for key, value in before.items():
            db.session.add(SystemConfig(key=key, value=value))
        db.session.commit()


def _stored(app, key='mtls_trusted_ca_id'):
    with app.app_context():
        row = SystemConfig.query.filter_by(key=key).first()
        return None if row is None else row.value


def _store(app, **values):
    with app.app_context():
        for key, value in values.items():
            row = SystemConfig.query.filter_by(key=key).first()
            if row is None:
                db.session.add(SystemConfig(key=key, value=value))
            else:
                row.value = value
        db.session.commit()


def _off_with(client, ca):
    """The reporter's steps: the CA chosen with mTLS on, then mTLS turned off."""
    for enabled in (True, False):
        r = client.put(SETTINGS, json={'enabled': enabled, 'required': False, 'trusted_ca_id': ca['refid']})
        assert r.status_code == 200, r.data


@pytest.mark.parametrize('empty', [None, ''])
def test_an_empty_trusted_ca_clears_it_and_the_ca_can_be_deleted(app, auth_client, create_ca, empty):
    ca = create_ca(cn='Cleared mTLS CA')
    _off_with(auth_client, ca)
    held = auth_client.delete(f"/api/v2/cas/{ca['id']}")
    assert held.status_code == 409, held.data
    assert 'Settings > Security, under mTLS Authentication' in held.get_json()['message']

    r = auth_client.put(SETTINGS, json={'enabled': False, 'required': False, 'trusted_ca_id': empty})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['trusted_ca_id'] is None
    assert r.get_json()['data']['needs_restart'] is True
    assert _stored(app) == ''
    assert auth_client.get(SETTINGS).get_json()['data']['trusted_ca_id'] is None
    assert auth_client.delete(f"/api/v2/cas/{ca['id']}").status_code == 204


def test_clearing_alone_reloads_the_listener_and_is_audited(app, auth_client, create_ca):
    from models import AuditLog
    ca = create_ca(cn='Audited mTLS CA')
    _off_with(auth_client, ca)
    r = auth_client.put(SETTINGS, json={'trusted_ca_id': None})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['needs_restart'] is True
    with app.app_context():
        entry = AuditLog.query.filter_by(action='mtls_settings_update').order_by(AuditLog.id.desc()).first()
        assert entry.details.endswith('trusted_ca_id=none')


def test_a_trusted_ca_left_out_is_kept(app, auth_client, create_ca):
    ca = create_ca(cn='Kept mTLS CA')
    _off_with(auth_client, ca)
    r = auth_client.put(SETTINGS, json={'enabled': False})
    assert r.status_code == 200, r.data
    assert _stored(app) == ca['refid']


@pytest.mark.parametrize('body', [{'enabled': True}, {'enabled': True, 'trusted_ca_id': None}])
def test_mtls_is_turned_on_without_a_trusted_ca(app, auth_client, body):
    """A proxy that verifies the client certificates needs none."""
    _store(app, mtls_enabled='false', mtls_required='false', mtls_trusted_ca_id='')
    r = auth_client.put(SETTINGS, json=body)
    assert r.status_code == 200, r.data
    assert _stored(app, 'mtls_enabled') == 'true'


def test_the_trusted_ca_is_cleared_with_mtls_on(app, auth_client, create_ca):
    ca = create_ca(cn='mTLS CA cleared while on')
    r = auth_client.put(SETTINGS, json={'enabled': True, 'required': False, 'trusted_ca_id': ca['refid']})
    assert r.status_code == 200, r.data
    r = auth_client.put(SETTINGS, json={'trusted_ca_id': None})
    assert r.status_code == 200, r.data
    assert _stored(app) == ''
    assert auth_client.delete(f"/api/v2/cas/{ca['id']}").status_code == 204


def test_an_instance_already_on_without_a_ca_can_turn_mtls_off(app, auth_client):
    _store(app, mtls_enabled='true', mtls_required='true', mtls_trusted_ca_id='')
    r = auth_client.put(SETTINGS, json={'enabled': False, 'required': False, 'trusted_ca_id': None})
    assert r.status_code == 200, r.data
    assert _stored(app, 'mtls_enabled') == 'false'


def test_required_is_not_judged_on_the_ca_the_request_clears(app, auth_client, create_ca):
    """Required stored, mTLS off: turning it on while clearing must not pass on the former CA."""
    ca = create_ca(cn='Former anchor')
    _store(app, mtls_enabled='false', mtls_required='true', mtls_trusted_ca_id=ca['refid'])
    r = auth_client.put(SETTINGS, json={'enabled': True, 'trusted_ca_id': None})
    assert r.status_code == 400, r.data
    assert r.get_json()['message'].startswith('Cannot require mTLS')
    assert _stored(app) == ca['refid']


@pytest.mark.parametrize('enabled', [False, True])
def test_an_unknown_ca_is_not_stored(app, auth_client, enabled):
    _store(app, mtls_enabled='true' if enabled else 'false', mtls_required='false', mtls_trusted_ca_id='')
    r = auth_client.put(SETTINGS, json={'trusted_ca_id': 'no-such-ca'})
    assert r.status_code == 404, r.data
    assert _stored(app) == ''


def test_a_stored_ca_that_is_gone_does_not_hold_a_save_with_mtls_off(app, auth_client):
    _store(app, mtls_enabled='false', mtls_trusted_ca_id='gone-ca')
    r = auth_client.put(SETTINGS, json={'enabled': False, 'required': False, 'trusted_ca_id': 'gone-ca'})
    assert r.status_code == 200, r.data


@pytest.mark.parametrize('body', [
    {'enabled': 'false'}, {'required': 'false'}, {'enabled': 0},
    {'trusted_ca_id': 5}, {'trusted_ca_id': False}, {'trusted_ca_id': ['a']},
])
def test_a_value_of_the_wrong_type_is_refused(app, auth_client, body):
    _store(app, mtls_enabled='false', mtls_required='false', mtls_trusted_ca_id='')
    r = auth_client.put(SETTINGS, json=body)
    assert r.status_code == 400, r.data
    assert _stored(app, 'mtls_enabled') == 'false'
    assert _stored(app) == ''


def test_a_stored_ca_that_is_gone_does_not_hold_turning_mtls_on(app, auth_client):
    _store(app, mtls_enabled='false', mtls_required='false', mtls_trusted_ca_id='gone-ca')
    r = auth_client.put(SETTINGS, json={'enabled': True})
    assert r.status_code == 200, r.data


def test_required_alone_is_not_held_on_an_instance_without_a_ca(app, auth_client):
    """Turning Required off is never held, whatever state the instance is in."""
    _store(app, mtls_enabled='true', mtls_required='true', mtls_trusted_ca_id='')
    r = auth_client.put(SETTINGS, json={'required': False})
    assert r.status_code == 200, r.data


@pytest.mark.parametrize('method,url', [
    ('put', SETTINGS),
    ('post', '/api/v2/mtls/certificates'),
    ('post', '/api/v2/mtls/enroll-import'),
    ('post', '/api/v2/mtls/assign'),
    ('post', '/api/v2/users/{me}/mtls/certificates'),
])
@pytest.mark.parametrize('body', [[1], 'x', 5, True])
def test_a_body_that_is_not_an_object_is_refused(app, auth_client, method, url, body):
    with app.app_context():
        me = User.query.filter_by(username='admin').first().id
    r = getattr(auth_client, method)(url.format(me=me), json=body)
    assert r.status_code == 400, r.data
    assert r.get_json()['message'] == 'JSON body must be an object'


ISSUING_ROUTES = [
    '/api/v2/mtls/certificates',
    '/api/v2/mtls/enroll-import',
    '/api/v2/mtls/assign',
    '/api/v2/users/{me}/mtls/certificates',
]


def _enrolled(app):
    from models import Certificate
    from models.auth_certificate import AuthCertificate
    with app.app_context():
        return AuthCertificate.query.count(), Certificate.query.count()


@pytest.mark.parametrize('url', ISSUING_ROUTES)
def test_a_request_without_a_body_is_refused_and_signs_nothing(app, auth_client, create_ca, url):
    ca = create_ca(cn='Default issuer')
    _store(app, mtls_trusted_ca_id=ca['refid'])
    with app.app_context():
        me = User.query.filter_by(username='admin').first().id
    before = _enrolled(app)
    r = auth_client.post(url.format(me=me))
    assert r.status_code == 415, r.data
    assert _enrolled(app) == before


@pytest.mark.parametrize('broken', ['expired', 'revoked'])
def test_tsa_releases_its_ca_under_a_signer_that_would_be_refused(app, auth_client, create_ca, create_cert, broken):
    """What the TSA page sends with an unchanged signer: everything but the signer."""
    from datetime import datetime, timedelta
    from models import CA, Certificate
    ca = create_ca(cn=f'TSA CA, signer {broken}')
    signer = create_cert(cn=f'tsa-signer-{broken}', ca_id=ca['id'], extra_ekus=['1.3.6.1.5.5.7.3.8'])
    keys = ('tsa_enabled', 'tsa_ca_refid', 'tsa_signer_cert_refid')
    with app.app_context():
        before = {r.key: r.value for r in SystemConfig.query.filter(SystemConfig.key.in_(keys))}
        refid = db.session.get(CA, ca['id']).refid
    try:
        _store(app, tsa_enabled='false', tsa_ca_refid=refid, tsa_signer_cert_refid=signer['refid'])
        with app.app_context():
            row = Certificate.query.filter_by(refid=signer['refid']).first()
            if broken == 'expired':
                row.valid_to = datetime(2000, 1, 1)
            else:
                row.revoked, row.revoked_at = True, datetime(2000, 1, 1)
            db.session.commit()
        refused = auth_client.patch('/api/v2/tsa/config',
                                    json={'ca_refid': '', 'signer_cert_refid': signer['refid']})
        assert refused.status_code == 400, refused.data
        r = auth_client.patch('/api/v2/tsa/config', json={'enabled': False, 'ca_refid': ''})
        assert r.status_code == 200, r.data
        # What still holds the CA is the signer it issued, as for any certificate
        r = auth_client.delete(f"/api/v2/certificates/{signer['id']}")
        assert r.status_code in (200, 204), r.data
        r = auth_client.delete(f"/api/v2/cas/{ca['id']}")
        assert r.status_code == 204, r.data
    finally:
        with app.app_context():
            SystemConfig.query.filter(SystemConfig.key.in_(keys)).delete()
            for key, value in before.items():
                db.session.add(SystemConfig(key=key, value=value))
            db.session.commit()


def test_a_cleared_ca_stays_cleared_through_a_backup(app, auth_client, create_ca):
    from services.backup import manifest
    from services.backup_service import BackupService
    ca = create_ca(cn='Backed up cleared CA')
    _off_with(auth_client, ca)
    assert auth_client.put(SETTINGS, json={'trusted_ca_id': None}).status_code == 200
    password = 'Correct-Horse-Battery-9'
    with app.app_context():
        include = {name: name == 'configuration' for name in manifest.SECTIONS}
        blob = BackupService().create_backup(password, include=include)
    _store(app, mtls_trusted_ca_id=ca['refid'])
    with app.app_context():
        BackupService().restore_backup(blob, password)
    assert _stored(app) == ''
    assert auth_client.get(SETTINGS).get_json()['data']['trusted_ca_id'] is None
    assert auth_client.delete(f"/api/v2/cas/{ca['id']}").status_code == 204
