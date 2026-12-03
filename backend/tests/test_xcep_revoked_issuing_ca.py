"""GetPolicies under a revoked issuing CA (SQLite, and PostgreSQL with UCM_TEST_APP_PG_URL): the
UsernamePassword, Kerberos and Certificate CEP bindings answer the same 503 naming the CA, serve no
policy and audit the refusal; a healthy profile is served as before."""
import logging

import pytest

from models import CA, AuditLog, db
from services.windows_profiles import revoked_issuing_ca_refusal
from tests.test_windows_profile_routing import (  # noqa: F401
    CEP_USERNAME, _fault, _get_policies, _policy, _policy_of, _profile, default_profile_without_realm, world,
)
from tests.test_windows_profile_renewal import directory  # noqa: F401
from tests.test_xcep_certificate_policy import _cep, held  # noqa: F401
from tests.windows_profile_support import default_profile
from tests.windows_profile_support import windows_profiles_restored  # noqa: F401

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _revoked(name, ca):
    return (f'The issuing CA {ca} of the Windows enrollment profile {name} is revoked, '
            'itself or up its chain')


def _top(app):
    with app.app_context():
        return db.session.query(db.func.max(AuditLog.id)).scalar() or 0


def _refusals(app, floor):
    with app.app_context():
        return [(a.username, a.resource_name, a.details) for a in AuditLog.query.filter(
            AuditLog.id > floor, AuditLog.action == 'windows_enrollment.refused').order_by(AuditLog.id)]


def _set_revoked(app, ca_id, value):
    with app.app_context():
        db.session.get(CA, ca_id).revoked = value
        db.session.commit()


@pytest.fixture
def revoke(app):
    """Revokes CAs by id for one test, unrevoked afterwards."""
    done = []

    def _revoke(ca_id):
        _set_revoked(app, ca_id, True)
        done.append(ca_id)
    yield _revoke
    for ca_id in done:
        _set_revoked(app, ca_id, False)


def _username_policies(client):
    return client.post(CEP_USERNAME, data=_get_policies(username='c04-cep', password='c04-cep-password'))


def test_username_password_refuses_the_policy_of_a_revoked_issuing_ca(
        app, client, world, default_profile_without_realm, revoke):
    with app.app_context():
        name = default_profile().name
    revoke(world['cas']['S']['id'])
    floor = _top(app)
    r = _username_policies(client)
    assert _fault(r) == (503, 's:Receiver', _revoked(name, 'C04 S CA'))
    assert b'policyID' not in r.data
    ((user, profile, details),) = _refusals(app, floor)
    assert (user, profile) == ('c04-cep', name)
    assert details.startswith('CEP UsernamePassword request from 127.0.0.1 refused: ' + _revoked(name, 'C04 S CA'))


def _served_lines(caplog):
    return [r.getMessage() for r in caplog.records if r.name == 'api.xcep_protocol' and 'served to' in r.getMessage()]


def test_kerberos_refuses_the_policy_of_a_revoked_issuing_ca_and_serves_the_other_realm(
        app, client, world, revoke, caplog):
    revoke(world['cas']['A']['id'])
    floor = _top(app)
    with caplog.at_level(logging.INFO, logger='api.xcep_protocol'):
        r = _policy_of(client, world, 'hosta$@C04A.TEST')
    # Logged as served only once the policy is: a refused one leaves no such line
    assert _served_lines(caplog) == []
    assert _fault(r) == (503, 's:Receiver', _revoked('c04-a', 'C04 A CA'))
    assert b'policyID' not in r.data
    ((user, profile, details),) = _refusals(app, floor)
    assert (user, profile) == ('hosta$@C04A.TEST', 'c04-a')
    assert details.startswith('CEP Kerberos request from 127.0.0.1 refused: ' + _revoked('c04-a', 'C04 A CA'))
    # The other realm's profile, its CA healthy, is served as before
    with caplog.at_level(logging.INFO, logger='api.xcep_protocol'):
        policy_id, names = _policy(_policy_of(client, world, 'hostb$@C04B.TEST'))
    assert _served_lines(caplog) == ['XCEP: policy of profile c04-b served to hostb$@C04B.TEST']
    with app.app_context():
        assert policy_id == _profile('c04-b').policy_id
    assert names == ['C04 B User']


def test_a_revoked_ancestor_refuses_like_the_issuing_ca_itself(app, client, world, create_ca, revoke):
    root = create_ca(cn='CEPREV Root')
    sub = create_ca(cn='CEPREV Sub', type='intermediate', parentCAId=root['id'])
    with app.app_context():
        profile = _profile('c04-a')
        saved, profile.issuing_ca_refid = profile.issuing_ca_refid, sub['refid']
        db.session.commit()
    try:
        assert _policy_of(client, world, 'hosta$@C04A.TEST').status_code == 200
        revoke(root['id'])
        assert _fault(_policy_of(client, world, 'hosta$@C04A.TEST')) == (
            503, 's:Receiver', _revoked('c04-a', 'CEPREV Sub'))
    finally:
        with app.app_context():
            _profile('c04-a').issuing_ca_refid = saved
            db.session.commit()


def test_healthy_profiles_are_served_on_both_bindings(app, client, world, default_profile_without_realm):
    with app.app_context():
        assert revoked_issuing_ca_refusal(_profile('c04-a')) is None
        policy_id = default_profile().policy_id
    floor = _top(app)
    assert _policy(_username_policies(client))[0] == policy_id
    assert _policy(_policy_of(client, world, 'hosta$@C04A.TEST'))[1] == ['C04 A User']
    assert _refusals(app, floor) == []


def test_the_three_bindings_ask_one_decision(app, client, world, held, default_profile_without_realm,
                                             monkeypatch, revoke):
    """Invariant 3: each binding's refusal is the shared decision's, none keeps a copy of its own."""
    from services import windows_profiles
    _w, old, _k = held
    revoke(world['cas']['A']['id'])
    revoke(world['cas']['S']['id'])
    monkeypatch.setattr(windows_profiles, 'revoked_issuing_ca_refusal',
                        lambda profile, ca=None: f'shared refusal of {profile.name}')
    with app.app_context():
        name = default_profile().name
    assert _fault(_username_policies(client)) == (503, 's:Receiver', f'shared refusal of {name}')
    assert _fault(_policy_of(client, world, 'hosta$@C04A.TEST')) == (503, 's:Receiver', 'shared refusal of c04-a')
    assert _fault(_cep(client, old)) == (503, 's:Receiver', 'shared refusal of c04-a')
