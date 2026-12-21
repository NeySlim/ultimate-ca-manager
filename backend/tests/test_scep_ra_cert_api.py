"""The RA certificate through the SCEP profile API (#481): `ra_enabled` turns it on and issues it
at once, refused while an older node runs in HA; the profile carries the current and previous RA;
an administrator renews it on demand with write:scep."""
import json
import uuid

import pytest

from models import AuditLog, db
from models.scep import ScepProfile
from models.scep_ra_cert import ScepRaCert
from services.scep import ra_cert
from tests.cluster_clock_support import freeze_cluster_clock
from tests.conftest import get_json

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')

JSON = 'application/json'


@pytest.fixture(scope='module')
def ca_id(create_ca):
    return create_ca(cn='SCEP RA API root')['id']


def _name():
    return f'ra-api-{uuid.uuid4().hex[:8]}'


def _create(client, ca_id, **fields):
    body = {'name': _name(), 'ca_id': ca_id, 'auto_approve': True, 'challenge_password': 'ra-challenge'}
    body.update(fields)
    return client.post('/api/v2/scep/profiles', data=json.dumps(body), content_type=JSON)


def _patch(client, profile_id, **fields):
    return client.patch(f'/api/v2/scep/profiles/{profile_id}', data=json.dumps(fields),
                        content_type=JSON)


def _profile(client, profile_id):
    listed = get_json(client.get('/api/v2/scep/profiles'))['data']
    return next(p for p in listed if p['id'] == profile_id)


def _links(app, profile_id):
    with app.app_context():
        return {link.role: (link.certificate_id, link.serial_number)
                for link in ScepRaCert.query.filter_by(profile_id=profile_id).all()}


@pytest.fixture
def issuance_fails(monkeypatch):
    def refuse(*args, **kwargs):
        raise RuntimeError('the CA is offline')
    monkeypatch.setattr(ra_cert, '_issue', refuse)


@pytest.fixture
def cluster(app, monkeypatch):
    """HA, this node 'ra-a'; add(name, version) makes another node beat."""
    from datetime import timedelta
    from config.settings import Config
    from models.cluster import ClusterNode
    from services.scheduler_leader import cluster_utc_now
    monkeypatch.setattr(Config, 'HA_MODE', True)
    monkeypatch.setattr(Config, 'NODE_ID', 'ra-a')
    freeze_cluster_clock(monkeypatch)
    added = []

    def add(name, version):
        with app.app_context():
            now = cluster_utc_now()
            db.session.add(ClusterNode(node_id=name, started_at=now - timedelta(minutes=10),
                                       heartbeat_at=now, is_leader=False, pid=1, version=version))
            db.session.commit()
        added.append(name)
    yield add
    with app.app_context():
        ClusterNode.query.filter(ClusterNode.node_id.in_(added)).delete(synchronize_session=False)
        db.session.commit()


class TestTurningItOn:

    def test_a_profile_created_with_the_ra_has_it_issued_at_once(self, app, auth_client, ca_id):
        r = _create(auth_client, ca_id, ra_enabled=True)
        assert r.status_code == 200, r.data
        data = get_json(r)['data']
        assert data['ra_enabled'] is True
        links = _links(app, data['id'])
        assert set(links) == {'current'}
        ra = data['ra_certificate']
        assert ra['id'] == links['current'][0] and ra['serial_number'] == links['current'][1]
        assert ra['subject'].startswith('CN=SCEP RA ') and ra['status'] == 'valid'
        assert len(ra['thumbprint_sha256'].split(':')) == 32 and len(ra['thumbprint_sha1'].split(':')) == 20
        assert ra['valid_from'] and ra['valid_to']
        assert data['previous_ra_certificate'] is None

    def test_turning_it_on_issues_it_and_the_update_names_it(self, app, auth_client, ca_id):
        pid = get_json(_create(auth_client, ca_id))['data']['id']
        assert _links(app, pid) == {}
        assert _profile(auth_client, pid)['ra_certificate'] is None
        r = _patch(auth_client, pid, ra_enabled=True)
        assert r.status_code == 200, r.data
        assert set(_links(app, pid)) == {'current'}
        listed = _profile(auth_client, pid)
        assert listed['ra_enabled'] is True and listed['ra_certificate']['id'] == _links(app, pid)['current'][0]
        with app.app_context():
            entry = AuditLog.query.filter_by(action='scep_profile_update', resource_id=str(pid)) \
                .order_by(AuditLog.id.desc()).first()
            assert 'RA certificate turned on' in entry.details

    def test_an_ra_that_cannot_be_issued_leaves_the_profile_untouched(self, app, auth_client, ca_id,
                                                                      issuance_fails):
        pid = get_json(_create(auth_client, ca_id, description='before'))['data']['id']
        r = _patch(auth_client, pid, ra_enabled=True, description='after')
        assert r.status_code == 503
        assert 'the CA is offline' in get_json(r)['message']
        with app.app_context():
            profile = db.session.get(ScepProfile, pid)
            assert profile.ra_enabled is False and profile.description == 'before'
        assert _links(app, pid) == {}

    def test_a_profile_whose_ra_cannot_be_issued_is_not_created(self, app, auth_client, ca_id,
                                                                issuance_fails):
        name = _name()
        r = _create(auth_client, ca_id, name=name, ra_enabled=True)
        assert r.status_code == 503
        with app.app_context():
            assert ScepProfile.query.filter_by(name=name).first() is None

    def test_a_profile_whose_ra_cannot_be_issued_leaves_no_intune_app(self, app, auth_client,
                                                                      ca_id, issuance_fails):
        from models import IntuneApp
        tenant = f'tenant-{uuid.uuid4().hex[:8]}'
        r = _create(auth_client, ca_id, ra_enabled=True, intune_enabled=True,
                    intune_tenant_id=tenant, intune_client_id='client', intune_client_secret='secret')
        assert r.status_code == 503
        with app.app_context():
            assert IntuneApp.query.filter_by(tenant_id=tenant).count() == 0

    def test_an_update_refused_after_the_ra_check_issues_no_ra(self, app, auth_client, ca_id):
        pid = get_json(_create(auth_client, ca_id))['data']['id']
        r = _patch(auth_client, pid, ra_enabled=True, intune_app_id=999999)
        assert r.status_code == 400 and 'app registration not found' in get_json(r)['message']
        assert _links(app, pid) == {}
        with app.app_context():
            assert db.session.get(ScepProfile, pid).ra_enabled is False

    @pytest.mark.parametrize('value', ['yes', 1, None])
    def test_ra_enabled_must_be_a_boolean(self, auth_client, ca_id, value):
        r = _create(auth_client, ca_id, ra_enabled=value)
        assert r.status_code == 400
        assert 'ra_enabled' in get_json(r)['message']

    def test_turning_it_off_keeps_the_certificate_for_later(self, app, auth_client, ca_id):
        pid = get_json(_create(auth_client, ca_id, ra_enabled=True))['data']['id']
        before = _links(app, pid)
        assert _patch(auth_client, pid, ra_enabled=False).status_code == 200
        assert _links(app, pid) == before
        off = _profile(auth_client, pid)
        assert off['ra_enabled'] is False
        assert _patch(auth_client, pid, ra_enabled=True).status_code == 200
        assert _links(app, pid) == before  # still usable: reused, not replaced


class TestHighAvailability:

    def test_refused_while_a_node_older_than_3_7_runs(self, app, auth_client, ca_id, cluster):
        pid = get_json(_create(auth_client, ca_id))['data']['id']
        cluster('ra-b', '3.6')
        r = _patch(auth_client, pid, ra_enabled=True)
        assert r.status_code == 409
        body = get_json(r)
        assert 'ra-b (3.6)' in body['message']
        assert 'ra-b (3.6)' in json.dumps(body)
        with app.app_context():
            assert db.session.get(ScepProfile, pid).ra_enabled is False
        assert _links(app, pid) == {}
        created = _create(auth_client, ca_id, ra_enabled=True)
        assert created.status_code == 409
        # Nothing else of the profile depends on the other node
        assert _patch(auth_client, pid, description='still editable').status_code == 200

    @pytest.mark.parametrize('version', ['3.7', '3.7-rc1', '3.7~rc2-1', '3.8'])
    def test_accepted_once_every_node_runs_3_7(self, auth_client, ca_id, cluster, version):
        cluster(f'ra-c-{uuid.uuid4().hex[:4]}', version)
        assert _create(auth_client, ca_id, ra_enabled=True).status_code == 200


class TestRenewNow:

    def test_renews_it_and_keeps_the_former_one_as_previous(self, app, auth_client, ca_id):
        pid = get_json(_create(auth_client, ca_id, ra_enabled=True))['data']['id']
        first = _links(app, pid)['current']
        r = auth_client.post(f'/api/v2/scep/profiles/{pid}/ra/rotate')
        assert r.status_code == 200, r.data
        data = get_json(r)['data']
        links = _links(app, pid)
        assert links['previous'] == first and links['current'] != first
        assert data['ra_certificate']['id'] == links['current'][0]
        assert data['previous_ra_certificate']['id'] == first[0]
        with app.app_context():
            (entry,) = AuditLog.query.filter_by(action='scep_ra.rotate_now', resource_id=str(pid)).all()
            assert entry.username == 'admin' and entry.success

    def test_needs_write_scep(self, app, auth_client, viewer_client, ca_id):
        pid = get_json(_create(auth_client, ca_id, ra_enabled=True))['data']['id']
        before = _links(app, pid)
        assert viewer_client.post(f'/api/v2/scep/profiles/{pid}/ra/rotate').status_code == 403
        assert _links(app, pid) == before

    def test_a_profile_without_the_ra_has_none_to_renew(self, app, auth_client, ca_id):
        pid = get_json(_create(auth_client, ca_id))['data']['id']
        r = auth_client.post(f'/api/v2/scep/profiles/{pid}/ra/rotate')
        assert r.status_code == 409
        assert _links(app, pid) == {}
        assert auth_client.post('/api/v2/scep/profiles/999999/ra/rotate').status_code == 404

    def test_a_renewal_that_cannot_be_issued_is_a_503(self, app, auth_client, ca_id, monkeypatch):
        pid = get_json(_create(auth_client, ca_id, ra_enabled=True))['data']['id']
        before = _links(app, pid)
        monkeypatch.setattr(ra_cert, '_issue', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('CA offline')))
        r = auth_client.post(f'/api/v2/scep/profiles/{pid}/ra/rotate')
        assert r.status_code == 503
        message = get_json(r)['message']
        assert 'CA offline' in message and message.count('could not be issued') == 1, message
        assert _links(app, pid) == before


class TestTheState:

    def test_a_revoked_ra_reads_revoked(self, app, auth_client, ca_id):
        pid = get_json(_create(auth_client, ca_id, ra_enabled=True))['data']['id']
        cert_id = _links(app, pid)['current'][0]
        r = auth_client.post(f'/api/v2/certificates/{cert_id}/revoke',
                             data=json.dumps({'reason': 'keyCompromise'}), content_type=JSON)
        assert r.status_code == 200, r.data
        assert _profile(auth_client, pid)['ra_certificate']['status'] == 'revoked'

    def test_a_pointer_to_another_certificate_shows_nothing(self, app, auth_client, ca_id):
        """SQLite hands a deleted row's id to the next certificate, even another RA: the serial decides."""
        pid = get_json(_create(auth_client, ca_id, ra_enabled=True))['data']['id']
        other = get_json(_create(auth_client, ca_id, ra_enabled=True))['data']['ra_certificate']['id']
        with app.app_context():
            link = ScepRaCert.query.filter_by(profile_id=pid, role='current').one()
            link.certificate_id = other
            db.session.commit()
        assert _profile(auth_client, pid)['ra_certificate'] is None
