"""Every route that reaches certificates, CAs, approvals or key recovery, classed for the CA scope (#464).

A route is in the grid when its ``require_auth`` names a limitable permission (D4), or when its
module imports ``Certificate``, ``CA``, ``ApprovalRequest`` or ``KeyRecoveryRequest`` (MODULES,
checked against the imports themselves). Each one has a class:

* SCOPED: declared ``ca_scoped``; a holder limited to AC1 reaches it, and the route filters.
* GLOBAL_ONLY: a holder limited to some CAs is refused (403) before the view runs.
* REFERENCE: fixed data, no certificate: the limited holder reaches it, nothing to filter.
* NOT_LIMITABLE: names no limitable permission (another resource, the audit log): out of #464.
* PROTOCOL: no ``require_auth``, its own authentication (D10: ACME, SCEP, EST, OCSP, ...).

A route without a row fails, which is what catches the next parallel path. In a listed module a
route whose decorator names permissions outside D4 is NOT_LIMITABLE, one without any decorator in
a protocol module is PROTOCOL; every other route needs its row.

The rows of the other lot (B2) carry the class the study gives them and an expected failure per
route, strict and named ("pending B2: <route>"), until B2 makes them pass. B2 may write its rows
and probes in ``tests/ca_scope_grid_b2.py`` (``ROWS``: label -> class, ``PROBES``: label -> list of
Probe); they replace the pending rows here.

The gate check swaps the view for a recorder (nothing runs); the probes call the real views with
the ids of AC2 and of AC1, by session and by API key, and look for AC2's marker in every byte.
"""
import ast
import base64
import contextlib
import hashlib
import io
import pathlib
import re
import zipfile
from dataclasses import dataclass

import pytest
from sqlalchemy import text

from auth.permissions import CA_SCOPABLE_PERMISSIONS
from auth.unified import require_auth
from models import db
from tests.ca_scope_scene import scene  # noqa: F401 (fixture)

SCOPED, GLOBAL_ONLY, REFERENCE, NOT_LIMITABLE, PROTOCOL = (
    'SCOPED', 'GLOBAL_ONLY', 'REFERENCE', 'NOT_LIMITABLE', 'PROTOCOL')
PENDING_B2 = 'pending B2'

# Modules that import Certificate, CA, ApprovalRequest or KeyRecoveryRequest (api/ only)
MODULES = frozenset({
    'api.acme.acme_api', 'api.acme.acme_proxy_api', 'api.aia_routes', 'api.cdp_routes',
    'api.est_protocol', 'api.ocsp_routes', 'api.scep_protocol', 'api.tsa_protocol',
    'api.wstep_protocol',
    'api.v2.acme', 'api.v2.acme.orders', 'api.v2.acme.settings', 'api.v2.acme_client.orders',
    'api.v2.acme_domains', 'api.v2.acme_local_domains',
    'api.v2.cas.bulk', 'api.v2.cas.certificates', 'api.v2.cas.cross_certificates', 'api.v2.cas.crud',
    'api.v2.cas.export', 'api.v2.cas.external', 'api.v2.cas.import_', 'api.v2.cas.key', 'api.v2.cas.ocsp',
    'api.v2.cas.parent', 'api.v2.cas.serial_reissue',
    'api.v2.certificates.bulk', 'api.v2.certificates.cert_create', 'api.v2.certificates.cert_get',
    'api.v2.certificates.cert_import', 'api.v2.certificates.cert_lifecycle',
    'api.v2.certificates.cert_list', 'api.v2.certificates.cert_renew', 'api.v2.certificates.cert_upload',
    'api.v2.certificates.ct', 'api.v2.certificates.export', 'api.v2.certificates.stats',
    'api.v2.crl', 'api.v2.csrs', 'api.v2.dashboard', 'api.v2.deploy', 'api.v2.est',
    'api.v2.import_opnsense', 'api.v2.key_recovery', 'api.v2.msca', 'api.v2.mtls', 'api.v2.policies',
    'api.v2.scep', 'api.v2.search', 'api.v2.settings.general', 'api.v2.sso', 'api.v2.sso.saml_routes',
    'api.v2.sso.saml_sp', 'api.v2.system.database', 'api.v2.system.https', 'api.v2.system.security',
    'api.v2.templates', 'api.v2.truststore', 'api.v2.tsa', 'api.v2.user_certificates',
    'api.v2.users.crud', 'api.v2.users.mtls', 'api.v2.windows_profiles',
})
# Authenticated by their protocol, never by an account of UCM (D10), or sign-in flows
PROTOCOL_MODULES = frozenset({
    'api.acme.acme_api', 'api.acme.acme_proxy_api', 'api.aia_routes', 'api.cdp_routes',
    'api.est_protocol', 'api.ocsp_routes', 'api.scep_protocol', 'api.tsa_protocol',
    'api.wstep_protocol', 'api.v2.sso', 'api.v2.sso.saml_routes', 'api.v2.sso.saml_sp',
})
_MODELS = {'Certificate', 'CA', 'ApprovalRequest', 'KeyRecoveryRequest'}


def _b2(cls):
    return (cls, PENDING_B2)


ROWS = {
    # --- B1: certificates (study 3.1)
    'GET /api/v2/certificates': SCOPED,
    'POST /api/v2/certificates': SCOPED,
    'GET /api/v2/certificates/<int:cert_id>': SCOPED,
    'PATCH /api/v2/certificates/<int:cert_id>': SCOPED,
    'DELETE /api/v2/certificates/<int:cert_id>': SCOPED,
    'POST /api/v2/certificates/import': SCOPED,
    'POST /api/v2/certificates/<int:cert_id>/key': SCOPED,
    'POST /api/v2/certificates/<int:cert_id>/revoke': SCOPED,
    'POST /api/v2/certificates/<int:cert_id>/unhold': SCOPED,
    'POST /api/v2/certificates/<int:cert_id>/lift-local-revocation': GLOBAL_ONLY,
    'POST /api/v2/certificates/<int:cert_id>/renew': SCOPED,
    'POST /api/v2/certificates/<int:cert_id>/submit-ct': SCOPED,
    'GET /api/v2/certificates/<int:cert_id>/lint': SCOPED,
    'GET /api/v2/certificates/lint/status': REFERENCE,
    'GET /api/v2/certificates/<int:cert_id>/export': SCOPED,
    'POST /api/v2/certificates/<int:cert_id>/export': SCOPED,
    'GET /api/v2/certificates/export': SCOPED,
    'POST /api/v2/certificates/export': SCOPED,
    'GET /api/v2/export/password-policy': REFERENCE,
    'POST /api/v2/certificates/bulk/export': SCOPED,
    'POST /api/v2/certificates/bulk/revoke': SCOPED,
    'POST /api/v2/certificates/bulk/renew': SCOPED,
    'POST /api/v2/certificates/bulk/delete': SCOPED,
    'GET /api/v2/certificates/stats': SCOPED,
    'GET /api/v2/certificates/compliance': SCOPED,
    'GET /api/v2/eku/known': REFERENCE,
    'GET /api/v2/revocation-reasons': REFERENCE,
    # --- B1: signing requests (study 3.2)
    'GET /api/v2/csrs': SCOPED,
    'GET /api/v2/csrs/history': SCOPED,
    'GET /api/v2/csrs/<int:csr_id>': SCOPED,
    'POST /api/v2/csrs': SCOPED,
    'POST /api/v2/csrs/upload': SCOPED,
    'POST /api/v2/csrs/import': SCOPED,
    'POST /api/v2/csrs/<int:csr_id>/resubmit': SCOPED,
    'GET /api/v2/csrs/<int:csr_id>/export': SCOPED,
    'POST /api/v2/csrs/<int:csr_id>/export': SCOPED,
    'DELETE /api/v2/csrs/<int:csr_id>': SCOPED,
    'POST /api/v2/csrs/bulk/delete': SCOPED,
    'POST /api/v2/csrs/<int:csr_id>/key': SCOPED,
    'POST /api/v2/csrs/preview-sans': SCOPED,
    'POST /api/v2/csrs/<int:csr_id>/sign': SCOPED,
    'POST /api/v2/csrs/bulk/sign': SCOPED,
    # --- B2: CAs (study 3.3)
    'GET /api/v2/cas': _b2(SCOPED),
    'GET /api/v2/cas/<int:ca_id>': _b2(SCOPED),
    'GET /api/v2/cas/<int:ca_id>/certificates': _b2(SCOPED),
    'GET /api/v2/cas/<int:ca_id>/chain-usage': _b2(SCOPED),
    'GET /api/v2/cas/export': _b2(SCOPED),
    'POST /api/v2/cas/export': _b2(SCOPED),
    'POST /api/v2/cas/bulk/export': _b2(SCOPED),
    'GET /api/v2/cas/<int:ca_id>/export': _b2(SCOPED),
    'POST /api/v2/cas/<int:ca_id>/export': _b2(SCOPED),
    'GET /api/v2/cas/<int:ca_id>/cross-certificates': _b2(SCOPED),
    'GET /api/v2/cas/<int:ca_id>/cross-certificates/<int:xid>': _b2(SCOPED),
    'GET /api/v2/cas/<int:ca_id>/cross-certificates/<int:xid>/export': _b2(SCOPED),
    'GET /api/v2/cas/<int:ca_id>/chain-variants': _b2(SCOPED),
    'GET /api/v2/cas/cross-findings': _b2(SCOPED),
    'GET /api/v2/cas/<int:ca_id>/csr': _b2(SCOPED),
    'GET /api/v2/cas/<int:ca_id>/ocsp-responder': _b2(SCOPED),
    'GET /api/v2/cas/<int:ca_id>/eligible-ocsp-responders': _b2(SCOPED),
    'GET /api/v2/cas/<int:ca_id>/previous-certificates/<int:row_id>': _b2(SCOPED),
    'GET /api/v2/cas/<int:ca_id>/templates': _b2(SCOPED),
    # read:cas outside the study's tables: the chain repair status lists CAs
    'GET /api/v2/system/chain-repair': _b2(SCOPED),
    # --- B2: search, dashboard (study 3.4)
    'GET /api/v2/search': _b2(SCOPED),
    'GET /api/v2/stats/overview': _b2(SCOPED),
    'GET /api/v2/dashboard/stats': _b2(SCOPED),
    'GET /api/v2/dashboard/certificate-trend': _b2(SCOPED),
    'GET /api/v2/dashboard/system-status': _b2(SCOPED),
    'GET /api/v2/dashboard/expiring-certs': _b2(SCOPED),
    'GET /api/v2/dashboard/recent-cas': _b2(SCOPED),
    # The journal: own lines without read:audit, global in 3.5 (Q7)
    'GET /api/v2/dashboard/activity': NOT_LIMITABLE,
    'GET /api/v2/ocsp/status': GLOBAL_ONLY,
    'GET /api/v2/ocsp/stats': GLOBAL_ONLY,
    # --- B2: global only (study 3.5)
    'GET /api/v2/discovery': GLOBAL_ONLY,
    'GET /api/v2/discovery/stats': GLOBAL_ONLY,
    'GET /api/v2/discovery/<int:disc_id>': GLOBAL_ONLY,
    'DELETE /api/v2/discovery/<int:disc_id>': GLOBAL_ONLY,
    'GET /api/v2/discovery/export': GLOBAL_ONLY,
    'GET /api/v2/discovery/profiles': GLOBAL_ONLY,
    'GET /api/v2/discovery/profiles/<int:profile_id>': GLOBAL_ONLY,
    'GET /api/v2/discovery/runs': GLOBAL_ONLY,
    'GET /api/v2/discovery/runs/<int:run_id>': GLOBAL_ONLY,
    'GET /api/v2/microsoft-cas/enabled': GLOBAL_ONLY,
    'GET /api/v2/microsoft-cas/<int:msca_id>/templates': GLOBAL_ONLY,
    'POST /api/v2/microsoft-cas/<int:msca_id>/sign/<int:csr_id>': GLOBAL_ONLY,
    'GET /api/v2/microsoft-cas/<int:msca_id>/requests/<int:request_id>': GLOBAL_ONLY,
    'GET /api/v2/microsoft-cas/requests/pending': GLOBAL_ONLY,
    'POST /api/v2/microsoft-cas/<int:msca_id>/sync-crl': GLOBAL_ONLY,
    'GET /api/v2/microsoft-cas/<int:msca_id>/reconciliation': GLOBAL_ONLY,
    'GET /api/v2/microsoft-cas/<int:msca_id>/ca/health': GLOBAL_ONLY,
    'GET /api/v2/microsoft-cas/<int:msca_id>/ca/pending': GLOBAL_ONLY,
    'POST /api/v2/import/opnsense/test': GLOBAL_ONLY,
    'POST /api/v2/import/opnsense/import': GLOBAL_ONLY,
    'POST /api/v2/import/analyze': GLOBAL_ONLY,
    'POST /api/v2/import/execute': GLOBAL_ONLY,
    'POST /api/v2/tsa/signer-certificate': GLOBAL_ONLY,
    # --- B2: approvals and key recovery (study 3.6)
    'GET /api/v2/approvals': _b2(SCOPED),
    'GET /api/v2/approvals/<int:request_id>': _b2(SCOPED),
    'GET /api/v2/approvals/stats': _b2(SCOPED),
    'POST /api/v2/approvals/<int:request_id>/approve': _b2(SCOPED),
    'POST /api/v2/approvals/<int:request_id>/reject': _b2(SCOPED),
    'POST /api/v2/certificates/<int:cert_id>/key-recovery': _b2(SCOPED),
    'GET /api/v2/key-recovery': _b2(SCOPED),
    'GET /api/v2/key-recovery/<int:rid>': _b2(SCOPED),
    'POST /api/v2/key-recovery/<int:rid>/recover': _b2(SCOPED),
    # The effective algorithms of the policies: policies are global (study 2.3)
    'GET /api/v2/policies/effective': NOT_LIMITABLE,
    # --- user certificates (mTLS): another resource, the caller's own (study 3.6, out of #464)
    'GET /api/v2/mtls/certificates': NOT_LIMITABLE,
    'DELETE /api/v2/mtls/certificates/<int:cert_id>': NOT_LIMITABLE,
    'GET /api/v2/mtls/certificates/<int:cert_id>/download': NOT_LIMITABLE,
    'POST /api/v2/mtls/certificates/<int:cert_id>/download': NOT_LIMITABLE,
    'POST /api/v2/mtls/enroll': NOT_LIMITABLE,
    'POST /api/v2/mtls/enroll-import': NOT_LIMITABLE,
    'GET /api/v2/mtls/available-certificates': NOT_LIMITABLE,
    'POST /api/v2/mtls/assign': NOT_LIMITABLE,
}


# ------------------------------------------------------------------ probes on the real views

@dataclass
class Probe:
    """``call(client, ids, scene)`` sent with AC2's ids (``out``) must answer ``out_status`` and
    change nothing; ``kind`` 'read' also sends AC1's (``in``) expecting ``in_status``; 'list' has
    no id: 2xx, no byte of AC2."""
    kind: str
    call: object
    out_status: tuple = (404,)
    in_status: tuple = (200,)


def _read(url, **kw):
    return Probe('read', lambda c, o, s: c.get(url.format(**o)), **kw)


def _list(url):
    return Probe('list', lambda c, o, s: c.get(url))


def _write(method, url, body=None, out_status=(404,)):
    def call(c, o, s):
        payload = body(o, s) if callable(body) else body
        return c.open(url.format(**o), method=method, json=payload)
    return Probe('write', call, out_status=out_status)


PEM = {'format': 'pem'}
PROBES = {
    'GET /api/v2/certificates': [_list('/api/v2/certificates?per_page=100'),
                                 _list('/api/v2/certificates?search=hors-portee')],
    'POST /api/v2/certificates': [_write('POST', '/api/v2/certificates',
                                         lambda o, s: {'cn': 'grid.example.test', 'ca_id': o['ca']})],
    'GET /api/v2/certificates/<int:cert_id>': [_read('/api/v2/certificates/{cert}')],
    'PATCH /api/v2/certificates/<int:cert_id>': [_write('PATCH', '/api/v2/certificates/{cert}', {'comment': 'x'})],
    'DELETE /api/v2/certificates/<int:cert_id>': [_write('DELETE', '/api/v2/certificates/{cert}')],
    'POST /api/v2/certificates/import': [Probe('write', lambda c, o, s: c.post(
        '/api/v2/certificates/import', data={'pem_content': s.extra['pem_out']},
        content_type='multipart/form-data'), out_status=(400,))],
    'POST /api/v2/certificates/<int:cert_id>/key': [_write('POST', '/api/v2/certificates/{cert}/key', {'key': 'x'})],
    'POST /api/v2/certificates/<int:cert_id>/revoke': [_write('POST', '/api/v2/certificates/{cert}/revoke',
                                                              {'reason': 'superseded'})],
    'POST /api/v2/certificates/<int:cert_id>/unhold': [_write('POST', '/api/v2/certificates/{cert}/unhold')],
    'POST /api/v2/certificates/<int:cert_id>/renew': [_write('POST', '/api/v2/certificates/{cert}/renew', {})],
    'POST /api/v2/certificates/<int:cert_id>/submit-ct': [_write('POST', '/api/v2/certificates/{cert}/submit-ct')],
    'GET /api/v2/certificates/<int:cert_id>/lint': [_read('/api/v2/certificates/{cert}/lint', in_status=(200, 422))],
    'GET /api/v2/certificates/lint/status': [_list('/api/v2/certificates/lint/status')],
    'GET /api/v2/certificates/<int:cert_id>/export': [_read('/api/v2/certificates/{cert}/export?format=pem')],
    'POST /api/v2/certificates/<int:cert_id>/export': [Probe('read', lambda c, o, s: c.post(
        f"/api/v2/certificates/{o['cert']}/export", json={'format': 'pem', 'include_chain': True}))],
    'GET /api/v2/certificates/export': [_list('/api/v2/certificates/export?format=pem'),
                                        _list('/api/v2/certificates/export?format=p7b')],
    'POST /api/v2/certificates/export': [Probe('list', lambda c, o, s: c.post('/api/v2/certificates/export', json=PEM))],
    'GET /api/v2/export/password-policy': [_list('/api/v2/export/password-policy')],
    'POST /api/v2/certificates/bulk/export': [_write('POST', '/api/v2/certificates/bulk/export',
                                                     lambda o, s: {'ids': [o['cert']], 'format': 'pem'})],
    'POST /api/v2/certificates/bulk/revoke': [_write('POST', '/api/v2/certificates/bulk/revoke',
                                                     lambda o, s: {'ids': [o['cert']]}, out_status=(200,))],
    'POST /api/v2/certificates/bulk/renew': [_write('POST', '/api/v2/certificates/bulk/renew',
                                                    lambda o, s: {'ids': [o['cert']]}, out_status=(200,))],
    'POST /api/v2/certificates/bulk/delete': [_write('POST', '/api/v2/certificates/bulk/delete',
                                                     lambda o, s: {'ids': [o['cert']]}, out_status=(200,))],
    'GET /api/v2/certificates/stats': [_list('/api/v2/certificates/stats')],
    'GET /api/v2/certificates/compliance': [_list('/api/v2/certificates/compliance')],
    'GET /api/v2/eku/known': [_list('/api/v2/eku/known')],
    'GET /api/v2/revocation-reasons': [_list('/api/v2/revocation-reasons')],
    'GET /api/v2/csrs': [_list('/api/v2/csrs?per_page=100')],
    'GET /api/v2/csrs/history': [_list('/api/v2/csrs/history?per_page=100'),
                                 _list('/api/v2/csrs/history?search=hors-portee')],
    'GET /api/v2/csrs/<int:csr_id>': [_read('/api/v2/csrs/{pending}'), _read('/api/v2/csrs/{signed}')],
    # A request bound to no CA yet: the only out-of-scope object is a related certificate
    'POST /api/v2/csrs': [_write('POST', '/api/v2/csrs',
                                 lambda o, s: {'cn': 'grid-related.example.test', 'related_to': o['cert']})],
    'POST /api/v2/csrs/<int:csr_id>/resubmit': [_write('POST', '/api/v2/csrs/{signed}/resubmit')],
    'GET /api/v2/csrs/<int:csr_id>/export': [_read('/api/v2/csrs/{pending}/export'),
                                             _read('/api/v2/csrs/{signed}/export')],
    'POST /api/v2/csrs/<int:csr_id>/export': [Probe('read', lambda c, o, s: c.post(
        f"/api/v2/csrs/{o['pending']}/export", json={'format': 'csr'}))],
    'DELETE /api/v2/csrs/<int:csr_id>': [_write('DELETE', '/api/v2/csrs/{pending}')],
    'POST /api/v2/csrs/bulk/delete': [_write('POST', '/api/v2/csrs/bulk/delete',
                                             lambda o, s: {'ids': [o['pending']]}, out_status=(200,))],
    'POST /api/v2/csrs/<int:csr_id>/key': [_write('POST', '/api/v2/csrs/{pending}/key', {'key': 'x'})],
    'POST /api/v2/csrs/<int:csr_id>/sign': [
        _write('POST', '/api/v2/csrs/{pending}/sign', lambda o, s: {'ca_id': s.ca1}),
        Probe('write', lambda c, o, s: c.post(f'/api/v2/csrs/{s.pending_own}/sign', json={'ca_id': o['ca']}))],
    'POST /api/v2/csrs/bulk/sign': [_write('POST', '/api/v2/csrs/bulk/sign',
                                           lambda o, s: {'ids': [s.pending_own], 'ca_id': o['ca']})],
}
# No object of a CA in these: the gate check is their whole part of the grid
UNPROBED_SCOPED = {'POST /api/v2/csrs/upload', 'POST /api/v2/csrs/import', 'POST /api/v2/csrs/preview-sans'}

try:  # the other lot's rows and probes, when present
    from tests.ca_scope_grid_b2 import PROBES as _B2_PROBES, ROWS as _B2_ROWS
except ImportError:
    _B2_ROWS, _B2_PROBES = {}, {}
ROWS.update(_B2_ROWS)
PROBES.update(_B2_PROBES)


def _class(label):
    row = ROWS[label]
    return row if isinstance(row, str) else row[0]


def _pending(label):
    return not isinstance(ROWS[label], str)


# ------------------------------------------------------------------ the routes

_GATE_CODE = require_auth()(lambda: None).__code__
_PLACEHOLDER = re.compile(r'<(?:(\w+)(?:\([^)]*\))?:)?(\w+)>')
SENTINEL = {'grid_probe': 'view reached'}


def _gate(view):
    while view is not None:
        if getattr(view, '__code__', None) is _GATE_CODE:
            return view
        view = getattr(view, '__wrapped__', None)
    return None


def _cell(gate, name):
    return gate.__closure__[gate.__code__.co_freevars.index(name)].cell_contents


def _covered(app):
    """label -> (endpoint, module, gate) for every route of the grid."""
    found = {}
    for rule in app.url_map.iter_rules():
        view = app.view_functions.get(rule.endpoint)
        gate = _gate(view)
        perms = set(_cell(gate, 'permissions') or ()) if gate else set()
        module = getattr(view, '__module__', '')
        if not (perms & CA_SCOPABLE_PERMISSIONS or module in MODULES):
            continue
        for method in rule.methods - {'HEAD', 'OPTIONS'}:
            found[f'{method} {rule.rule}'] = (rule.endpoint, module, gate)
    return found


def _default_class(module, gate):
    """The class a route of a listed module takes without a row, or None when it needs one."""
    if gate is None:
        return PROTOCOL if module in PROTOCOL_MODULES else None
    perms = set(_cell(gate, 'permissions') or ())
    return NOT_LIMITABLE if perms and not perms & CA_SCOPABLE_PERMISSIONS else None


def test_every_route_of_the_grid_has_a_class(app):
    covered = _covered(app)
    missing = sorted(label for label, (_e, module, gate) in covered.items()
                     if label not in ROWS and _default_class(module, gate) is None)
    assert not missing, f'routes without a row in the CA scope grid: {missing}'
    stale = sorted(set(ROWS) - set(covered))
    assert not stale, f'rows naming no route: {stale}'


def _imports_of(path):
    names = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.module and (
                node.module == 'models' or node.module.startswith('models.')):
            names.update(alias.name for alias in node.names)
    return names


def test_the_module_list_is_every_module_that_imports_the_models():
    api = pathlib.Path(__file__).resolve().parent.parent / 'api'
    found = set()
    for path in api.rglob('*.py'):
        if _imports_of(path) & _MODELS:
            dotted = '.'.join(path.relative_to(api.parent).with_suffix('').parts)
            found.add(dotted.removesuffix('.__init__'))
    assert found == MODULES, {'missing': sorted(found - MODULES), 'not importing': sorted(MODULES - found)}


# ------------------------------------------------------------------ the gate

def _url(rule):
    return _PLACEHOLDER.sub(lambda m: '1' if m.group(1) in ('int', 'float') else 'grid-probe', rule)


@contextlib.contextmanager
def _recorded(app, endpoint):
    gate = _gate(app.view_functions[endpoint])
    cell = gate.__closure__[gate.__code__.co_freevars.index('f')]
    original, calls = cell.cell_contents, []

    def recorder(*args, **kwargs):
        calls.append(True)
        return SENTINEL, 200
    cell.cell_contents = recorder
    try:
        yield calls
    finally:
        cell.cell_contents = original


def _gate_rows():
    params = []
    for label in sorted(ROWS):
        marks = [pytest.mark.xfail(strict=True, reason=f'{PENDING_B2}: {label}')] if _pending(label) else []
        params.append(pytest.param(label, marks=marks, id=label))
    return params


@pytest.mark.parametrize('label', _gate_rows())
def test_the_gate_of_each_row(app, scene, label):  # noqa: F811
    endpoint, _module, gate = _covered(app)[label]
    cls = _class(label)
    if cls == PROTOCOL:
        assert gate is None
        return
    assert gate is not None, f'{label} has no require_auth'
    perms = set(_cell(gate, 'permissions') or ())
    scoped = _cell(gate, 'ca_scoped')
    method, rule = label.split(' ', 1)
    for client in (scene.extra['client'], scene.extra['keyed']):
        with _recorded(app, endpoint) as calls:
            body = {} if method in ('POST', 'PUT', 'PATCH') else None
            r = client.open(_url(rule), method=method, json=body)
        if cls in (SCOPED, REFERENCE):
            # Fixed data behind a bare require_auth needs no declaration; anything else does
            assert scoped or (cls == REFERENCE and not perms), f'{label} is not declared ca_scoped'
            assert calls and r.status_code == 200, (label, r.status_code, r.data[:200])
        elif cls == GLOBAL_ONLY:
            assert not scoped, label
            assert not calls and r.status_code == 403, (label, r.status_code)
        else:  # NOT_LIMITABLE
            assert not scoped and not perms & CA_SCOPABLE_PERMISSIONS, label


def test_the_routes_without_a_row_keep_their_default_class(app, scene):  # noqa: F811
    """NOT_LIMITABLE by default: the limited holder, holding nothing else, is refused."""
    for label, (endpoint, module, gate) in sorted(_covered(app).items()):
        if label in ROWS or _default_class(module, gate) != NOT_LIMITABLE:
            continue
        method, rule = label.split(' ', 1)
        with _recorded(app, endpoint) as calls:
            r = scene.extra['client'].open(_url(rule), method=method,
                                           json={} if method in ('POST', 'PUT', 'PATCH') else None)
        assert not calls and r.status_code in (401, 403), (label, r.status_code)


# ------------------------------------------------------------------ the probes

def _fingerprint():
    """Rows of the tables a refused write must leave as they were."""
    digest = hashlib.sha256()
    for table in ('certificates', 'approval_requests', 'key_recovery_requests'):
        for row in db.session.execute(text(f'SELECT * FROM {table} ORDER BY id')):
            digest.update(repr(tuple(row)).encode())
    top = db.session.execute(text('SELECT COALESCE(MAX(id), 0) FROM audit_logs')).scalar()
    db.session.rollback()
    return digest.hexdigest(), top


def _audited_since(top, ids, marker):
    """Audit lines written since ``top`` that name an object of AC2 as done."""
    rows = db.session.execute(text('SELECT resource_id, resource_name, details, success FROM audit_logs '
                                   'WHERE id > :top'), {'top': top}).all()
    db.session.rollback()
    named = {str(i) for i in ids}
    return [r for r in rows if (r.success and named & set((r.resource_id or '').split(',')))
            or marker in f'{r.resource_name} {r.details}']


def _all_bytes(r):
    """The body, the PEM blocks decoded, the members of a zip."""
    raw = r.data
    parts = [raw]
    for block in re.findall(rb'-----BEGIN [A-Z0-9 ]+-----(.+?)-----END', raw, re.S):
        with contextlib.suppress(ValueError):
            parts.append(base64.b64decode(b''.join(block.split())))
    if raw[:2] == b'PK':
        with contextlib.suppress(zipfile.BadZipFile), zipfile.ZipFile(io.BytesIO(raw)) as bundle:
            parts.extend(bundle.read(name) for name in bundle.namelist())
    return b''.join(parts)


@pytest.fixture(scope='module')
def probed(scene, auth_client):  # noqa: F811
    r = auth_client.get(f'/api/v2/certificates/{scene.cert2}/export?format=pem')
    assert r.status_code == 200
    scene.extra['pem_out'] = r.data.decode()
    return scene


def _probe_params():
    return [pytest.param(label, at, id=f'{label} #{at}') for label in sorted(PROBES)
            for at in range(len(PROBES[label]))]


@pytest.mark.parametrize('label, at', _probe_params())
def test_each_probe(app, probed, label, at):
    scene_ = probed
    probe = PROBES[label][at]
    out, inside = scene_.ids('out'), scene_.ids('in')
    answers = []
    for client in (scene_.extra['client'], scene_.extra['keyed']):
        with app.app_context():
            before, top = _fingerprint()
        r = probe.call(client, out, scene_)
        assert scene_.marker.encode() not in _all_bytes(r), (label, r.data[:300])
        if probe.kind == 'list':
            assert 200 <= r.status_code < 300, (label, r.status_code, r.data[:300])
        else:
            assert r.status_code in probe.out_status, (label, r.status_code, r.data[:300])
        with app.app_context():
            assert _fingerprint()[0] == before, f'{label} changed a row for an object of AC2'
            assert not _audited_since(top, out.values(), scene_.marker), label
        if probe.kind == 'read':
            r_in = probe.call(client, inside, scene_)
            assert r_in.status_code in probe.in_status, (label, r_in.status_code, r_in.data[:300])
        answers.append(r.status_code)
    assert answers[0] == answers[1], f'{label}: the session and the API key answer differently {answers}'


def test_every_scoped_row_of_b1_has_its_probes():
    b1 = {label for label, row in ROWS.items() if row in (SCOPED, REFERENCE)}
    assert not b1 - set(PROBES) - UNPROBED_SCOPED, sorted(b1 - set(PROBES) - UNPROBED_SCOPED)


# ------------------------------------------------------------------ totals

def _pages(client, url):
    rows, page = [], 1
    while True:
        body = client.get(f'{url}?per_page=50&page={page}').get_json()
        rows += body['data']
        if page * 50 >= body['meta']['total']:
            return rows, body['meta']['total']
        page += 1


@pytest.mark.parametrize('url', ['/api/v2/certificates', '/api/v2/csrs', '/api/v2/csrs/history'])
def test_a_list_total_counts_the_visible_rows(scene, url):  # noqa: F811
    rows, total = _pages(scene.extra['client'], url)
    assert total == len(rows) and rows


def test_the_certificate_counters_equal_the_filtered_list(scene):  # noqa: F811
    client = scene.extra['client']
    stats = client.get('/api/v2/certificates/stats').get_json()['data']
    assert stats['total'] == _pages(client, '/api/v2/certificates')[1]


def test_the_compliance_population_is_the_filtered_live_list(scene, auth_client):  # noqa: F811
    client = scene.extra['client']
    total = client.get('/api/v2/certificates/compliance').get_json()['data']['total']
    live = client.get('/api/v2/certificates?live=true&per_page=1').get_json()['meta']['total']
    assert total == live and total < auth_client.get('/api/v2/certificates/compliance').get_json()['data']['total']


@pytest.mark.xfail(strict=True, reason=f'{PENDING_B2}: GET /api/v2/dashboard/stats')
def test_the_dashboard_counters_equal_the_filtered_lists(scene):  # noqa: F811
    client = scene.extra['client']
    dash = client.get('/api/v2/dashboard/stats')
    assert dash.status_code == 200
    assert dash.get_json()['data']['total_certificates'] == _pages(client, '/api/v2/certificates')[1]
