"""Required mode is accepted only when the requesting admin holds a certificate the listener's trust
takes: enrolled, enabled, not revoked, not expired, issued by the mTLS CA or by a CA under it."""
import json
from datetime import timedelta

import pytest

from models import Certificate, SystemConfig, User, db
from models.auth_certificate import AuthCertificate
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

KEYS = ('mtls_enabled', 'mtls_required', 'mtls_trusted_ca_id')
REFUSAL = 'valid client certificate issued under the mTLS CA'


@pytest.fixture
def guard(app, auth_client, create_ca, monkeypatch):
    """Two CAs (the mTLS one and another), settings and enrolments put back afterwards."""
    monkeypatch.setattr('utils.listener_tls.reload_or_restart', lambda: ('reloading', 'test'))
    with app.app_context():
        saved = {k: getattr(SystemConfig.query.filter_by(key=k).first(), 'value', None) for k in KEYS}
        last = db.session.query(db.func.max(AuthCertificate.id)).scalar() or 0
    mtls_ca, other_ca = create_ca(cn='Required guard mTLS CA'), create_ca(cn='Required guard other CA')
    yield mtls_ca, other_ca
    with app.app_context():
        AuthCertificate.query.filter(AuthCertificate.id > last).delete()
        for key, value in saved.items():
            row = SystemConfig.query.filter_by(key=key).first()
            if value is None and row is not None:
                db.session.delete(row)
            elif value is not None:
                if row is None:
                    db.session.add(SystemConfig(key=key, value=value))
                else:
                    row.value = value
        db.session.commit()


def _enrol(client, ca):
    """A certificate issued by ``ca`` and enrolled for the caller: its enrolment id."""
    r = client.post('/api/v2/mtls/certificates', data=json.dumps({
        'ca_id': ca['id'], 'name': f"guard {ca['id']}", 'password': 'changeme123',
    }), content_type='application/json')
    assert r.status_code in (200, 201), r.data
    return r.get_json()['data']['id']


def _require(client, ca):
    return client.put('/api/v2/mtls/settings', data=json.dumps({
        'enabled': True, 'required': True, 'trusted_ca_id': ca['refid'],
    }), content_type='application/json')


def _refused(r):
    assert r.status_code == 400, r.data
    assert REFUSAL in r.get_json()['message']


def test_a_valid_certificate_of_the_mtls_ca_lets_required_through(app, auth_client, guard):
    mtls_ca, _other = guard
    _enrol(auth_client, mtls_ca)
    r = _require(auth_client, mtls_ca)
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['required'] is True


def test_a_certificate_of_another_ca_is_refused(app, auth_client, guard):
    mtls_ca, other = guard
    _enrol(auth_client, other)
    _refused(_require(auth_client, mtls_ca))


def test_a_revoked_certificate_is_refused(app, auth_client, guard):
    from services.cert_service import CertificateService
    from services.mtls_enrollment import certificate_row_for
    mtls_ca, _other = guard
    enrolment = _enrol(auth_client, mtls_ca)
    with app.app_context():
        row = certificate_row_for(db.session.get(AuthCertificate, enrolment))
        CertificateService.revoke_certificate(row.id, reason='keyCompromise', username='admin')
        assert db.session.get(AuthCertificate, enrolment).enabled is True  # revoked, not disabled
    _refused(_require(auth_client, mtls_ca))


def test_an_expired_certificate_is_refused(app, auth_client, guard):
    mtls_ca, _other = guard
    enrolment = _enrol(auth_client, mtls_ca)
    with app.app_context():
        row = db.session.get(AuthCertificate, enrolment)
        row.valid_until = utc_now() - timedelta(minutes=1)
        db.session.commit()
    _refused(_require(auth_client, mtls_ca))


def test_a_disabled_enrolment_is_refused(app, auth_client, guard):
    mtls_ca, _other = guard
    enrolment = _enrol(auth_client, mtls_ca)
    with app.app_context():
        db.session.get(AuthCertificate, enrolment).enabled = False
        db.session.commit()
    _refused(_require(auth_client, mtls_ca))


def test_another_admins_certificate_does_not_count(app, auth_client, guard):
    """The admin asking would be locked out: someone else's certificate does not let them in."""
    from services.mtls_enrollment import certificate_row_for
    mtls_ca, _other = guard
    enrolment = _enrol(auth_client, mtls_ca)
    with app.app_context():
        other = User(username='guard-other-admin', email='guard-other@example.test', role='admin')
        other.set_password('Another-Passw0rd!')
        db.session.add(other)
        db.session.flush()
        row = db.session.get(AuthCertificate, enrolment)
        assert certificate_row_for(row) is not None
        row.user_id = other.id
        db.session.commit()
    try:
        _refused(_require(auth_client, mtls_ca))
    finally:
        with app.app_context():
            AuthCertificate.query.filter_by(id=enrolment).delete()
            User.query.filter_by(username='guard-other-admin').delete()
            db.session.commit()


def test_required_without_enabled_in_the_body_is_checked_too(app, auth_client, guard):
    """mTLS already on: a body naming only required is the same switch."""
    mtls_ca, other = guard
    _enrol(auth_client, other)
    r = auth_client.put('/api/v2/mtls/settings', data=json.dumps({
        'enabled': True, 'required': False, 'trusted_ca_id': mtls_ca['refid']}), content_type='application/json')
    assert r.status_code == 200, r.data
    _refused(auth_client.put('/api/v2/mtls/settings', data=json.dumps({'required': True}),
                             content_type='application/json'))


def test_turning_required_off_is_never_held(app, auth_client, guard):
    mtls_ca, _other = guard
    r = auth_client.put('/api/v2/mtls/settings', data=json.dumps({
        'enabled': True, 'required': False, 'trusted_ca_id': mtls_ca['refid']}), content_type='application/json')
    assert r.status_code == 200, r.data


def _put(client, body):
    return client.put('/api/v2/mtls/settings', data=json.dumps(body), content_type='application/json')


def test_turning_mtls_on_with_required_already_stored_is_checked(app, auth_client, guard):
    """Required stored while mTLS is off, then mTLS turned on: the final state is Required."""
    mtls_ca, other = guard
    _enrol(auth_client, other)
    r = _put(auth_client, {'enabled': False, 'required': True, 'trusted_ca_id': mtls_ca['refid']})
    assert r.status_code == 200, r.data
    _refused(_put(auth_client, {'enabled': True}))


def test_turning_mtls_on_while_clearing_the_ca_is_not_judged_on_the_former_one(app, auth_client, guard):
    """The certificate held under the stored CA does not count once the request clears that CA."""
    mtls_ca, _other = guard
    _enrol(auth_client, mtls_ca)
    r = _put(auth_client, {'enabled': False, 'required': True, 'trusted_ca_id': mtls_ca['refid']})
    assert r.status_code == 200, r.data
    _refused(_put(auth_client, {'enabled': True, 'trusted_ca_id': None}))
    assert auth_client.get('/api/v2/mtls/settings').get_json()['data']['trusted_ca_id'] == mtls_ca['refid']


def test_changing_the_anchor_alone_under_required_is_checked(app, auth_client, guard):
    """Required on with a certificate of the mTLS CA, then the anchor moved to another CA."""
    mtls_ca, other = guard
    _enrol(auth_client, mtls_ca)
    assert _require(auth_client, mtls_ca).status_code == 200
    _refused(_put(auth_client, {'trusted_ca_id': other['refid']}))


def _sub_ca(client, parent, cn):
    r = client.post('/api/v2/cas', data=json.dumps({
        'type': 'intermediate', 'parentCAId': parent['id'], 'commonName': cn, 'organization': 'Test Org',
        'country': 'US', 'keyAlgo': 'RSA', 'keySize': 2048, 'validityYears': 5, 'hashAlgorithm': 'sha256',
    }), content_type='application/json')
    assert r.status_code in (200, 201), r.data
    return r.get_json()['data']


def test_a_certificate_of_a_ca_under_the_anchor_lets_required_through(app, auth_client, guard):
    """The chain held in UCM climbs from the issuer to the anchor: the listener's own rule."""
    mtls_ca, _other = guard
    sub = _sub_ca(auth_client, mtls_ca, 'Required guard sub CA')
    _enrol(auth_client, sub)
    r = _require(auth_client, mtls_ca)
    assert r.status_code == 200, r.data


def test_a_certificate_under_a_revoked_sub_ca_is_refused(app, auth_client, guard):
    from models import CA
    mtls_ca, _other = guard
    sub = _sub_ca(auth_client, mtls_ca, 'Required guard revoked sub CA')
    _enrol(auth_client, sub)
    with app.app_context():
        row = db.session.get(CA, sub['id'])
        row.revoked = True
        row.revoked_at = utc_now()
        db.session.commit()
    _refused(_require(auth_client, mtls_ca))


def test_a_certificate_of_a_ca_above_the_anchor_is_refused(app, auth_client, guard):
    mtls_ca, _other = guard
    sub = _sub_ca(auth_client, mtls_ca, 'Required guard anchor sub CA')
    _enrol(auth_client, mtls_ca)
    _refused(_require(auth_client, sub))
