"""require_auth and the CA scope (#464): closed unless a route declares it.

A permission held on some CAs only never enters `g.permissions`. A route that does not declare
`ca_scoped=True` refuses such a holder with 403, as if the permission were not held, so a route
not yet adapted to the scope cannot show another CA's rows. A declared route lets them through
with `g.ca_scope`, and auth/ca_scope.py answers 404 for what the caller cannot read and 403 for
what it can read but not act on.
"""
import pytest
from flask import g, session

from auth import ca_scope
from auth.unified import require_auth
from models import CA, Certificate, User, db
from tests.ca_scope_support import world  # noqa: F401 (fixture)
from tests.session_support import pose_signed_in


@pytest.fixture
def limited(app, world):  # noqa: F811
    """A `none` account reading and writing certificates on CA1 only, reading CA2 too."""
    ca1, ca2, ca3 = world.ca(), world.ca(), world.ca()
    role = world.role(permissions=['read:templates'], scoped=['read:certificates', 'write:certificates'],
                      ca_ids=[ca1])
    user = world.user(custom_role=role)
    world.group(scoped=['read:certificates', 'read:cas'], ca_ids=[ca2], members=[user])
    return {'user': user, 'ca1': ca1, 'ca2': ca2, 'ca3': ca3}


def _call(app, user_id, decorator, view=None):
    """``view`` behind ``decorator``, in a request signed in as ``user_id``: (status, g state)."""
    seen = {}

    def _view():
        seen.update(permissions=list(g.permissions), ca_scope=dict(g.ca_scope))
        return (view() if view else 'ok'), 200
    with app.test_request_context('/api/v2/scope-probe'):
        pose_signed_in(session, db.session.get(User, user_id))
        result = decorator(_view)()
        status = result[1] if isinstance(result, tuple) else result.status_code
        return status, seen


def test_an_undeclared_route_refuses_a_limited_holder(app, limited):
    status, _ = _call(app, limited['user'], require_auth(['read:certificates']))
    assert status == 403


def test_a_declared_route_lets_the_holder_in_with_its_cas(app, limited):
    status, seen = _call(app, limited['user'], require_auth(['read:certificates'], ca_scoped=True))
    assert status == 200
    assert seen['ca_scope'] == {'read:certificates': {limited['ca1'], limited['ca2']},
                                'write:certificates': {limited['ca1']}, 'read:cas': {limited['ca2']}}
    assert seen['permissions'] == ['read:templates']


def test_a_global_permission_still_passes_an_undeclared_route_with_an_empty_scope(app, limited):
    status, seen = _call(app, limited['user'], require_auth(['read:templates']))
    assert status == 200 and seen['ca_scope'] == {}


def test_a_declared_route_still_refuses_a_permission_held_nowhere(app, limited):
    status, _ = _call(app, limited['user'], require_auth(['delete:certificates'], ca_scoped=True))
    assert status == 403


def test_a_real_business_route_stays_closed_to_a_limited_holder(app, world, limited):  # noqa: F811
    client, login = world.login(limited['user'])
    assert 'read:certificates' not in login['permissions']
    # Certificates (B1) and CAs (B2) are declared; discovery stays for the holders on every CA
    assert client.get('/api/v2/discovery').status_code == 403


def _helpers_in_scope(app, user_id, body):
    out = {}
    _call(app, user_id, require_auth(['read:certificates'], ca_scoped=True), lambda: out.update(body()))
    return out


def test_scope_of_and_the_filters(app, limited):
    ca1, ca2, ca3 = limited['ca1'], limited['ca2'], limited['ca3']

    def body():
        with db.session.no_autoflush:
            return {
                'read': ca_scope.scope_of('read:certificates'),
                'templates': ca_scope.scope_of('read:templates'),
                'none': ca_scope.scope_of('delete:certificates'),
                'cas': {row.id for row in CA.query.filter(ca_scope.ca_filter('read:cas'))
                        .filter(CA.id.in_([ca1, ca2, ca3]))},
            }
    out = _helpers_in_scope(app, limited['user'], body)
    assert out['read'] == {ca1, ca2}
    assert out['templates'] is ca_scope.ALL
    assert out['none'] == frozenset()
    assert out['cas'] == {ca2}


def test_the_certificate_filter_keeps_only_certificates_of_the_scope(app, limited):
    with app.app_context():
        refs = {c: db.session.get(CA, c).refid for c in (limited['ca1'], limited['ca2'], limited['ca3'])}
        made = [Certificate(refid=f'scope-cert-{c}', descr='x', caref=refs[c], crt='-') for c in refs]
        made.append(Certificate(refid=f"scope-cert-none-{limited['ca1']}", descr='x', caref=None, crt='-'))
        db.session.add_all(made)
        db.session.commit()
        ids = {cert.refid: cert.id for cert in made}
    try:
        def body():
            visible = Certificate.query.filter(ca_scope.certificate_filter('read:certificates'),
                                               Certificate.id.in_(ids.values()))
            outcome = {'visible': {c.refid for c in visible}}
            for name, cert_id, perm in (
                    ('own', ids[f"scope-cert-{limited['ca1']}"], 'write:certificates'),
                    ('read_only', ids[f"scope-cert-{limited['ca2']}"], 'write:certificates'),
                    ('other', ids[f"scope-cert-{limited['ca3']}"], 'read:certificates'),
                    ('no_ca', ids[f"scope-cert-none-{limited['ca1']}"], 'read:certificates'),
                    ('absent', max(ids.values()) + 10_000, 'read:certificates')):
                try:
                    outcome[name] = ca_scope.readable_certificate(cert_id, perm).id
                except ca_scope.OutOfScope as refused:
                    outcome[name] = (refused.status, refused.message)
            for name, ca_id in (('ca_write', limited['ca1']), ('ca_read', limited['ca2']),
                                ('ca_other', limited['ca3'])):
                try:
                    outcome[name] = ca_scope.usable_ca(ca_id, 'write:certificates').id
                except ca_scope.OutOfScope as refused:
                    outcome[name] = (refused.status, refused.message)
            return outcome
        out = _helpers_in_scope(app, limited['user'], body)
        assert out['visible'] == {f"scope-cert-{limited['ca1']}", f"scope-cert-{limited['ca2']}"}
        assert out['own'] == ids[f"scope-cert-{limited['ca1']}"]
        assert out['read_only'] == (403, 'Insufficient permissions for this CA')
        assert out['other'] == out['no_ca'] == out['absent'] == (404, 'Certificate not found')
        # CA1 is usable through write:certificates alone (as ?for= lists it); CA3 is not found;
        # CA2 readable, not writable
        assert out['ca_write'] == limited['ca1']
        assert out['ca_other'] == (404, 'CA not found')
        assert out['ca_read'] == (403, 'Insufficient permissions for this CA')
    finally:
        with app.app_context():
            Certificate.query.filter(Certificate.id.in_(ids.values())).delete(synchronize_session=False)
            db.session.commit()


def test_an_out_of_scope_refusal_is_the_problem_body_of_the_route(app):
    with app.test_request_context('/api/v2/scope-probe'):
        response, status = ca_scope.OutOfScope(404, 'Certificate not found').response()
        assert status == 404
        body = response.get_json()
        assert body['message'] == 'Certificate not found' if 'message' in body else body['detail']
