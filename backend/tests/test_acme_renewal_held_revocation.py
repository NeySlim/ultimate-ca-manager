"""A renewal asked of the ACME client does not go round the approval a policy requires to revoke: the replaced
certificate is kept, and only an administrator or the schedule follows ``acme.revoke_on_renewal``."""
import pytest

from models import ApprovalRequest, Certificate, db
from tests.test_acme_renewal_in_place import bench, revoke_on_renewal  # noqa: F401  (fixtures)
from tests.test_approval_revoke_renew import _json, _login, scoped  # noqa: F401  (fixture)

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates', 'bench',
                                     'revoke_on_renewal')


@pytest.fixture
def held(bench, scoped):  # noqa: F811
    """The bench's certificate, issued by a CA whose revocations need an approval."""
    ca, _pid = scoped('acme-held')
    bench.row().caref = ca['refid']
    db.session.commit()
    yield bench
    db.session.rollback()
    for request in ApprovalRequest.query.filter_by(request_type='revocation', status='pending'):
        db.session.delete(request)
    db.session.commit()


def _renewed_by(bench, client):  # noqa: F811
    r = bench.renew(call=lambda: _json(client, 'post', f'/api/v2/acme/client/orders/{bench.parent_id}/renew'))
    assert r.status_code == 200, r.data
    return bench.replaced()


def test_an_operator_keeps_what_a_policy_submits_to_approval(app, held, create_user):
    operator, _user = _login(app, create_user)
    asked = _json(operator, 'post', f'/api/v2/certificates/{held.cert_id}/revoke', {'reason': 'superseded'})
    approval_id = asked.get_json()['data']['approval_id']
    old = _renewed_by(held, operator)
    assert (old.revoked, old.old_certificate_policy, old.planned_revocation_at) == (False, 'keep', None)
    assert not held.client.revoke_certificate.called
    assert db.session.get(ApprovalRequest, approval_id).status == 'pending'


def test_an_administrator_follows_the_setting(held, auth_client):
    assert _renewed_by(held, auth_client).revoked and held.client.revoke_certificate.called


def test_the_schedule_follows_the_setting(held):
    assert held.renew()[0]
    assert held.replaced().revoked and held.client.revoke_certificate.called


def test_an_operator_follows_the_setting_without_a_policy(app, bench, create_user):  # noqa: F811
    operator, _user = _login(app, create_user)
    assert _renewed_by(bench, operator).revoked and bench.client.revoke_certificate.called


@pytest.mark.parametrize('state, told', [('certificateHold', False), ('affiliationChanged', True)])
def test_a_row_revoked_already_is_told_to_the_ca_only_for_good(app, held, create_user, state, told):
    """Renewed into another row: the CA is told a revocation decided here, never one still to approve."""
    row = held.row()
    row.revoked, row.revoke_reason = True, state
    db.session.commit()
    operator, _user = _login(app, create_user)
    r = held.renew(call=lambda: _json(operator, 'post', f'/api/v2/acme/client/orders/{held.parent_id}/renew'))
    assert r.status_code == 200, r.data
    assert held.client.revoke_certificate.called is told


def test_a_certificate_deleted_meanwhile_is_not_revoked_by_an_operator(app, held, create_user):
    operator, _user = _login(app, create_user)

    def deleted(*_a, **_k):
        held.parent().certificate_id = None
        db.session.delete(db.session.get(Certificate, held.cert_id))
        db.session.commit()
        return {'ok': True, 'missing': [], 'waited': 0}
    r = held.renew(wait=deleted,
                   call=lambda: _json(operator, 'post', f'/api/v2/acme/client/orders/{held.parent_id}/renew'))
    assert r.status_code == 200, r.data
    assert not held.client.revoke_certificate.called
