"""Tests for the dual-control key recovery (escrow) workflow."""
import json
import pytest

from models import db, SystemConfig, KeyRecoveryRequest

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _set_dual_control(app, enabled):
    with app.app_context():
        row = SystemConfig.query.filter_by(key='key_recovery_dual_control').first()
        if not row:
            row = SystemConfig(key='key_recovery_dual_control', value='')
            db.session.add(row)
        row.value = 'true' if enabled else 'false'
        db.session.commit()


@pytest.fixture(autouse=True)
def _dual_control_back_to_its_default(app):
    """No test leaves the setting behind: the next file reads the default (on)."""
    yield
    with app.app_context():
        SystemConfig.query.filter_by(key='key_recovery_dual_control').delete()
        db.session.commit()


@pytest.fixture
def archived_cert(app, create_cert):
    info = create_cert(cn='escrow-test.example.com', validity_days=365)
    return info['id']


class TestRequest:
    def test_requires_auth(self, client, archived_cert):
        r = client.post(f'/api/v2/certificates/{archived_cert}/key-recovery',
                        data=json.dumps({'reason': 'x'}), content_type='application/json')
        assert r.status_code == 401, r.data

    def test_reason_required(self, auth_client, archived_cert):
        r = auth_client.post(f'/api/v2/certificates/{archived_cert}/key-recovery',
                             data=json.dumps({}), content_type='application/json')
        assert r.status_code == 400

    def test_unknown_cert_404(self, auth_client):
        r = auth_client.post('/api/v2/certificates/999999/key-recovery',
                             data=json.dumps({'reason': 'lost laptop'}), content_type='application/json')
        assert r.status_code == 404

    def test_creates_pending(self, auth_client, archived_cert):
        r = auth_client.post(f'/api/v2/certificates/{archived_cert}/key-recovery',
                             data=json.dumps({'reason': 'employee offboarding'}),
                             content_type='application/json')
        assert r.status_code == 201
        body = json.loads(r.data)['data']
        assert body['status'] == 'pending'
        assert body['cert_id'] == archived_cert
        assert body['requested_by']


def _open_request(auth_client, cert_id, reason='offboarding'):
    r = auth_client.post(f'/api/v2/certificates/{cert_id}/key-recovery',
                         data=json.dumps({'reason': reason}), content_type='application/json')
    return json.loads(r.data)['data']['id']


class TestDualControl:
    def test_requester_cannot_approve_own(self, app, auth_client, archived_cert):
        _set_dual_control(app, True)
        rid = _open_request(auth_client, archived_cert)
        r = auth_client.post(f'/api/v2/key-recovery/{rid}/approve',
                             data=json.dumps({}), content_type='application/json')
        assert r.status_code == 403  # admin requested AND tried to approve

    def test_self_approve_when_dual_control_off(self, app, auth_client, archived_cert):
        _set_dual_control(app, False)
        rid = _open_request(auth_client, archived_cert)
        r = auth_client.post(f'/api/v2/key-recovery/{rid}/approve',
                             data=json.dumps({'note': 'ok'}), content_type='application/json')
        assert r.status_code == 200
        assert json.loads(r.data)['data']['status'] == 'approved'


class TestRecover:
    def test_full_flow_returns_pkcs12(self, app, auth_client, archived_cert):
        _set_dual_control(app, False)
        rid = _open_request(auth_client, archived_cert)
        auth_client.post(f'/api/v2/key-recovery/{rid}/approve',
                         data=json.dumps({}), content_type='application/json')
        r = auth_client.post(f'/api/v2/key-recovery/{rid}/recover',
                             data=json.dumps({'password': 'recover-pw-123'}),
                             content_type='application/json')
        assert r.status_code == 200
        assert r.headers['Content-Type'] == 'application/x-pkcs12'
        assert r.data[:1] == b'\x30'  # DER SEQUENCE — a PKCS12 blob
        with app.app_context():
            assert db.session.get(KeyRecoveryRequest, rid).status == 'recovered'

    def test_cannot_recover_before_approval(self, app, auth_client, archived_cert):
        _set_dual_control(app, False)
        rid = _open_request(auth_client, archived_cert)
        r = auth_client.post(f'/api/v2/key-recovery/{rid}/recover',
                             data=json.dumps({'password': 'recover-pw-123'}),
                             content_type='application/json')
        assert r.status_code == 409  # not approved

    def test_recover_requires_password(self, app, auth_client, archived_cert):
        _set_dual_control(app, False)
        rid = _open_request(auth_client, archived_cert)
        auth_client.post(f'/api/v2/key-recovery/{rid}/approve',
                         data=json.dumps({}), content_type='application/json')
        r = auth_client.post(f'/api/v2/key-recovery/{rid}/recover',
                             data=json.dumps({'password': 'short'}), content_type='application/json')
        assert r.status_code == 400

    def test_cannot_recover_twice(self, app, auth_client, archived_cert):
        _set_dual_control(app, False)
        rid = _open_request(auth_client, archived_cert)
        auth_client.post(f'/api/v2/key-recovery/{rid}/approve',
                         data=json.dumps({}), content_type='application/json')
        ok = auth_client.post(f'/api/v2/key-recovery/{rid}/recover',
                              data=json.dumps({'password': 'recover-pw-123'}), content_type='application/json')
        assert ok.status_code == 200
        again = auth_client.post(f'/api/v2/key-recovery/{rid}/recover',
                                 data=json.dumps({'password': 'recover-pw-123'}), content_type='application/json')
        assert again.status_code == 409  # already recovered


class TestANumberNowHeldByAnotherCertificate:
    """A request names its certificate by number and by refid: both must agree."""

    @staticmethod
    def _repoint(app, rid, cert_id):
        with app.app_context():
            db.session.get(KeyRecoveryRequest, rid).cert_id = cert_id
            db.session.commit()

    def test_approval_is_refused(self, app, auth_client, archived_cert, create_cert):
        _set_dual_control(app, False)
        rid = _open_request(auth_client, archived_cert)
        self._repoint(app, rid, create_cert(cn='escrow-other.example.com')['id'])
        r = auth_client.post(f'/api/v2/key-recovery/{rid}/approve',
                             data=json.dumps({}), content_type='application/json')
        assert r.status_code == 410, r.data
        with app.app_context():
            assert db.session.get(KeyRecoveryRequest, rid).status == 'pending'

    def test_recovery_is_refused(self, app, auth_client, archived_cert, create_cert):
        _set_dual_control(app, False)
        rid = _open_request(auth_client, archived_cert)
        auth_client.post(f'/api/v2/key-recovery/{rid}/approve',
                         data=json.dumps({}), content_type='application/json')
        self._repoint(app, rid, create_cert(cn='escrow-other.example.com')['id'])
        r = auth_client.post(f'/api/v2/key-recovery/{rid}/recover',
                             data=json.dumps({'password': 'recover-pw-123'}),
                             content_type='application/json')
        assert r.status_code == 410, r.data
        assert r.headers['Content-Type'] != 'application/x-pkcs12'


class TestReject:
    def test_reject(self, app, auth_client, archived_cert):
        rid = _open_request(auth_client, archived_cert)
        r = auth_client.post(f'/api/v2/key-recovery/{rid}/reject',
                             data=json.dumps({'note': 'not justified'}), content_type='application/json')
        assert r.status_code == 200
        assert json.loads(r.data)['data']['status'] == 'rejected'


class TestList:
    def test_list_requires_auth(self, client):
        response = client.get('/api/v2/key-recovery')
        assert response.status_code == 401, response.data

    def test_list(self, auth_client, archived_cert):
        _open_request(auth_client, archived_cert)
        r = auth_client.get('/api/v2/key-recovery')
        assert r.status_code == 200
        body = json.loads(r.data)['data']
        assert 'requests' in body and 'dual_control' in body


class TestDualControlEnvOverride:
    """#137: KEY_RECOVERY_DUAL_CONTROL in the env overrides the DB row."""

    def test_env_false_overrides_db_on(self, app, monkeypatch):
        from api.v2.key_recovery import _dual_control_enabled
        _set_dual_control(app, True)  # DB says ON
        monkeypatch.setenv('KEY_RECOVERY_DUAL_CONTROL', 'false')
        with app.app_context():
            assert _dual_control_enabled() is False

    def test_env_lowercase_key_accepted(self, app, monkeypatch):
        from api.v2.key_recovery import _dual_control_enabled
        _set_dual_control(app, True)
        monkeypatch.delenv('KEY_RECOVERY_DUAL_CONTROL', raising=False)
        monkeypatch.setenv('key_recovery_dual_control', 'no')
        with app.app_context():
            assert _dual_control_enabled() is False

    def test_db_used_when_env_absent(self, app, monkeypatch):
        from api.v2.key_recovery import _dual_control_enabled
        monkeypatch.delenv('KEY_RECOVERY_DUAL_CONTROL', raising=False)
        monkeypatch.delenv('key_recovery_dual_control', raising=False)
        _set_dual_control(app, False)
        with app.app_context():
            assert _dual_control_enabled() is False
        _set_dual_control(app, True)
        with app.app_context():
            assert _dual_control_enabled() is True


if __name__ == '__main__':
    pytest.main([__file__, '-v'])


def _audited(app, rid):
    from models import AuditLog
    with app.app_context():
        rows = AuditLog.query.filter_by(resource_type='key_recovery', resource_id=str(rid)).all()
        return sorted(row.action for row in rows)


class TestWhatTheAuditTrailKeeps:
    """The in-app help names which refusals are audited: these are the two sides of that sentence."""

    def test_a_self_approval_refused_by_dual_control_is_audited(self, app, auth_client, archived_cert):
        _set_dual_control(app, True)
        rid = _open_request(auth_client, archived_cert)
        r = auth_client.post(f'/api/v2/key-recovery/{rid}/approve',
                             data=json.dumps({}), content_type='application/json')
        assert r.status_code == 403
        assert _audited(app, rid) == ['key_recovery.approve_denied', 'key_recovery.requested']

    def test_a_call_refused_for_the_state_of_the_request_is_not(self, app, auth_client, archived_cert):
        _set_dual_control(app, False)
        rid = _open_request(auth_client, archived_cert)
        r = auth_client.post(f'/api/v2/key-recovery/{rid}/recover',
                             data=json.dumps({'password': 'recover-pw-123'}),
                             content_type='application/json')
        assert r.status_code == 409
        assert _audited(app, rid) == ['key_recovery.requested']

    def test_an_approval_and_a_download_are_audited(self, app, auth_client, archived_cert):
        _set_dual_control(app, False)
        rid = _open_request(auth_client, archived_cert)
        auth_client.post(f'/api/v2/key-recovery/{rid}/approve',
                         data=json.dumps({}), content_type='application/json')
        r = auth_client.post(f'/api/v2/key-recovery/{rid}/recover',
                             data=json.dumps({'password': 'recover-pw-123'}),
                             content_type='application/json')
        assert r.status_code == 200
        assert _audited(app, rid) == ['key_recovery.approved', 'key_recovery.recovered',
                                      'key_recovery.requested']

    def test_a_rejection_is_audited(self, app, auth_client, archived_cert):
        _set_dual_control(app, False)
        rid = _open_request(auth_client, archived_cert)
        r = auth_client.post(f'/api/v2/key-recovery/{rid}/reject',
                             data=json.dumps({'reason': 'not justified'}), content_type='application/json')
        assert r.status_code == 200
        assert _audited(app, rid) == ['key_recovery.rejected', 'key_recovery.requested']


class TestTimesNameTheirZone:
    """A browser reads a time without zone as local: each one the routes send ends in 'Z'."""

    def test_every_route_sends_utc_times(self, app, auth_client, archived_cert):
        from tests.api_contract import assert_contract
        from tests.iso_dates import naive_times
        _set_dual_control(app, False)
        r = auth_client.post(f'/api/v2/certificates/{archived_cert}/key-recovery',
                             data=json.dumps({'reason': 'zone'}), content_type='application/json')
        created = json.loads(r.data)['data']
        assert created['requested_at'].endswith('Z') and naive_times(created) == []
        rid = created['id']
        auth_client.post(f'/api/v2/key-recovery/{rid}/approve',
                         data=json.dumps({}), content_type='application/json')
        r = auth_client.post(f'/api/v2/key-recovery/{rid}/recover',
                             data=json.dumps({'password': 'recover-pw-123'}), content_type='application/json')
        assert r.status_code == 200
        detail = json.loads(auth_client.get(f'/api/v2/key-recovery/{rid}').data)['data']
        assert all(detail[k].endswith('Z') for k in ('requested_at', 'decided_at', 'recovered_at'))
        assert_contract('key_recovery_detail', detail)
        listed = json.loads(auth_client.get('/api/v2/key-recovery').data)['data']
        mine = [x for x in listed['requests'] if x['id'] == rid]
        assert naive_times(mine) == []
        assert_contract('key_recovery_list', {**listed, 'requests': mine})
