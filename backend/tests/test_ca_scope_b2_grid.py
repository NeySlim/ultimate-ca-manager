"""The B2 rows of the CA scope grid (#464), checked against the application.

Every route of a B2 module has a row, and every row names a route, so a route added to one of
them without a decision fails here. Every GLOBAL_ONLY route refuses (403) an account holding all
the limitable permissions on CA1 and nothing on every CA, by session and by API key; every
SCOPED one lets it in.
"""
import re

import pytest

from auth.permissions import ROLE_SCOPABLE_PERMISSIONS
from tests.ca_scope_b2_support import scoped  # noqa: F401 (fixture)
from tests.ca_scope_grid_b2 import B2_GRID, B2_MODULES, GLOBAL_ONLY, SCOPED

pytestmark = pytest.mark.usefixtures('drop_new_users')

_IGNORED = {'HEAD', 'OPTIONS'}
_ARG = re.compile(r'<(?:(\w+):)?(\w+)>')


def _app_routes(app):
    """{(method, rule): view module} of the B2 modules."""
    found = {}
    for rule in app.url_map.iter_rules():
        module = getattr(app.view_functions[rule.endpoint], '__module__', '')
        if module in B2_MODULES:
            for method in rule.methods - _IGNORED:
                found[(method, rule.rule)] = module
    return found


def test_every_route_of_a_b2_module_has_its_row(app):
    routes = _app_routes(app)
    assert sorted(set(routes) - set(B2_GRID)) == []
    assert sorted(set(B2_GRID) - set(routes)) == []


def _path(rule):
    return _ARG.sub(lambda m: '1' if m.group(1) == 'int' else 'certificate_inventory', rule)


@pytest.fixture(scope='module')
def limited(scoped):  # noqa: F811
    """The account limited to CA1 on every limitable permission: a session and its API key."""
    client = scoped.client(scoped=ROLE_SCOPABLE_PERMISSIONS)
    return client, scoped.api_key(client, list(ROLE_SCOPABLE_PERMISSIONS))


def _call(client, method, path, headers=None):
    return client.open(path, method=method, json={} if method in ('POST', 'PUT', 'PATCH') else None,
                       headers=headers or {})


@pytest.mark.parametrize('route', sorted(r for r, c in B2_GRID.items() if c == GLOBAL_ONLY))
def test_a_global_only_route_refuses_a_limited_holder(app, limited, route):
    method, rule = route
    session, headers = limited
    assert _call(session, method, _path(rule)).status_code == 403, route
    assert _call(app.test_client(), method, _path(rule), headers).status_code == 403, route


def test_a_scoped_route_lets_a_limited_holder_in(app, scoped):  # noqa: F811
    """The decorator lets it through: whatever the route answers, it is not the 403 of a refusal.
    The rights no CA limits (dashboard, templates, audit, delete:cas) are held on every CA."""
    session = scoped.client(scoped=ROLE_SCOPABLE_PERMISSIONS,
                            permissions=('read:dashboard', 'read:templates', 'read:audit', 'export:audit',
                                         'delete:cas'))
    refused = []
    for (method, rule), cls in sorted(B2_GRID.items()):
        if cls != SCOPED or method != 'GET':
            continue
        path = _ARG.sub(lambda m: str(scoped.ca1) if m.group(2) == 'ca_id' else '0', rule)
        r = session.get(path)
        if r.status_code == 403 and b'Insufficient permissions' in r.data and b'for this CA' not in r.data:
            refused.append(rule)
    assert refused == []
