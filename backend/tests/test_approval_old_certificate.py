"""A renewal held for approval carries what becomes of the replaced certificate: the approver reads it, and
the approval applies it whatever the instance's setting has become since."""
import pytest

from models import Certificate, SystemConfig, db
from services.cert import versions
from tests.test_approval_revoke_renew import _cert, _json, _login, _request, scoped  # noqa: F401  (fixture)

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')
CERTS = '/api/v2/certificates'


@pytest.fixture
def setting(app):
    def save(policy):
        with app.app_context():
            SystemConfig.query.filter_by(key=versions.DEFAULT_KEY).delete()
            db.session.add(SystemConfig(key=versions.DEFAULT_KEY, value=policy))
            db.session.commit()
    yield save
    with app.app_context():
        SystemConfig.query.filter_by(key=versions.DEFAULT_KEY).delete()
        db.session.commit()


def _queued(client, cid, action, body):
    r = _json(client, 'post', f'{CERTS}/{cid}/{action}', body)
    assert r.status_code in (200, 202) and r.get_json()['data']['approval_required'], r.data
    return r.get_json()['data']['approval_id']


@pytest.mark.parametrize('body, told, stored', [
    ({'old_certificate': 'after_days', 'old_certificate_days': 14}, {'policy': 'after_days', 'days': 14}, 'after_days'),
    ({}, {'policy': 'keep', 'days': None}, 'keep'),
])
def test_the_choice_is_read_then_applied(app, auth_client, create_user, scoped, setting, body, told, stored):  # noqa: F811
    ca, _pid = scoped('old-choice', ('renewal',))
    cid = scoped.cert(ca, 'old-choice.example.test')
    operator, _user = _login(app, create_user)
    setting('keep')
    approval_id = _queued(operator, cid, 'renew', body)
    setting('now')
    summary = auth_client.get(f'/api/v2/approvals/{approval_id}').get_json()['data']['request_summary']
    assert summary['terms']['old_certificate'] == told
    r = _json(auth_client, 'post', f'/api/v2/approvals/{approval_id}/approve')
    assert r.status_code == 200, r.data
    with app.app_context():
        old = Certificate.query.filter_by(version_of_id=cid).one()
        assert (old.old_certificate_policy, old.revoked) == (stored, False)


def test_an_approved_revocation_reaches_the_certificate_it_named(app, auth_client, create_user, scoped):  # noqa: F811
    """Renewed since the request: the earlier certificate is revoked, the current one is not."""
    ca, _pid = scoped('named-old', ('revocation',))
    cid = scoped.cert(ca, 'named-old.example.test')
    operator, _user = _login(app, create_user)
    named = _cert(app, cid)['serial']
    approval_id = _queued(operator, cid, 'revoke', {'reason': 'affiliationChanged'})
    assert _json(auth_client, 'post', f'{CERTS}/{cid}/renew', {'old_certificate': 'keep'}).status_code == 200
    if _request(app, approval_id).status != 'pending':
        pytest.fail('the renewal closed a request about the certificate it replaced')
    r = _json(auth_client, 'post', f'/api/v2/approvals/{approval_id}/approve')
    assert r.status_code == 200, r.data
    assert _cert(app, cid)['revoked'] is False
    with app.app_context():
        old = Certificate.query.filter_by(version_of_id=cid).one()
        assert (old.serial_number, old.revoked, old.revoke_reason) == (named, True, 'affiliationChanged')


def test_keeping_the_earlier_ones_is_not_queued(app, auth_client, create_user, scoped):  # noqa: F811
    """An approved revocation takes them all: a request that asks otherwise is refused."""
    ca, _pid = scoped('keep-old', ('revocation',))
    cid = scoped.cert(ca, 'keep-old.example.test')
    operator, _user = _login(app, create_user)
    assert _json(auth_client, 'post', f'{CERTS}/{cid}/renew', {'old_certificate': 'keep'}).status_code == 200
    r = _json(operator, 'post', f'{CERTS}/{cid}/revoke', {'reason': 'superseded', 'revoke_previous': False})
    assert r.status_code == 400 and 'revoke_previous' in r.get_json()['message']
    _json(auth_client, 'post', f"/api/v2/approvals/{_queued(operator, cid, 'revoke', {'reason': 'superseded'})}/approve")
    with app.app_context():
        assert {c.revoked for c in Certificate.query.filter((Certificate.id == cid) | (Certificate.version_of_id == cid))} == {True}
