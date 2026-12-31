"""No export asked for a chain leaves with an incomplete one without saying so.

The matrix is route x format x what UCM knows of the chain; the routes are read from the application,
so a route added under an export-like path fails here until it is classified.
"""
import re
from urllib.parse import unquote

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.serialization import pkcs7, pkcs12

from models import AuditLog, CA, db
from models.auth_certificate import AuthCertificate
from models.key_recovery import KeyRecoveryRequest
from models.truststore import TrustedCertificate
from tests.chain_pki_support import PASSWORD, Pki, dn
from tests.test_key_recovery import _open_request, _set_dual_control

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'dual_control_at_its_default')

TOLD, MISSING = 'X-Chain-Incomplete', 'X-Chain-Missing-Issuer'

# The routes that send a chain, by the name the matrix gives them
CHAIN_ROUTES = {
    '/api/v2/certificates/<int:cert_id>/export': 'certificate',
    '/api/v2/user-certificates/<int:cert_id>/export': 'user_certificate',
    '/api/v2/cas/<int:ca_id>/export': 'ca',
    '/api/v2/mtls/certificates/<int:cert_id>/download': 'mtls',
    '/api/v2/key-recovery/<int:rid>/recover': 'key_recovery',
}
# Certificates or CAs of several objects at once: no chain of any of them
SEVERAL_ROUTES = ('/api/v2/certificates/export', '/api/v2/certificates/bulk/export',
                  '/api/v2/cas/export', '/api/v2/cas/bulk/export')
# No certificate of UCM's with a chain above it
OTHER_ROUTES = {
    '/api/v2/audit/export', '/api/v2/csrs/<int:csr_id>/export', '/api/v2/discovery/export',
    '/api/v2/discovery/runs/<int:run_id>/hosts/export', '/api/v2/reports/download/<report_type>',
    '/api/v2/settings/backup/<filename>/download', '/api/v2/system/backup/<filename>/download',
    '/api/v2/ssh/certificates/<int:cert_id>/export', '/api/v2/system/database/export',
    '/api/v2/system/logs/bundle', '/api/v2/system/security/master-key/download',
    '/api/v2/templates/<int:template_id>/export', '/api/v2/templates/export', '/api/v2/truststore/export',
    # One cross-certificate, alone by definition
    '/api/v2/cas/<int:ca_id>/cross-certificates/<int:xid>/export',
}


@pytest.fixture
def pki(app):
    made = Pki()
    yield made
    with app.app_context():
        db.session.rollback()
        for enrolment in AuthCertificate.query.filter_by(name=f'enrol-{made.tag}'):
            db.session.delete(enrolment)
        TrustedCertificate.query.filter(TrustedCertificate.name.like(f'%{made.tag}')).delete()
        KeyRecoveryRequest.query.filter(KeyRecoveryRequest.cert_id.in_(made.cert_ids)).delete()
        db.session.commit()


def _hold(app, pki, known):
    """What UCM holds of the chain; returns the caref the certificate gets."""
    with app.app_context():
        root = pki.hold(pki.root) if known in ('all', 'root') else None
        return pki.hold(pki.inter, key=pki.inter_key, parent=root) if known in ('all', 'inter') else None


def _url(app, client, pki, kind, known):
    caref = _hold(app, pki, known)
    if kind == 'ca':
        from models import CA
        with app.app_context():
            return f'/api/v2/cas/{CA.query.filter_by(refid=caref).first().id}/export'
    with app.app_context():
        cert_id = pki.store_leaf(caref)
        if kind in ('user_certificate', 'mtls'):
            enrolment = pki.enrol()
    if kind == 'user_certificate':
        return f'/api/v2/user-certificates/{enrolment}/export'
    if kind == 'mtls':
        return f'/api/v2/mtls/certificates/{enrolment}/download'
    if kind == 'key_recovery':
        _set_dual_control(app, False)
        rid = _open_request(client, cert_id)
        assert client.post(f'/api/v2/key-recovery/{rid}/approve', json={}).status_code == 200
        return f'/api/v2/key-recovery/{rid}/recover'
    return f'/api/v2/certificates/{cert_id}/export'


def _body(kind, fmt, **extra):
    body = {'include_chain': True, 'format': fmt, **extra} if kind != 'key_recovery' else dict(extra)
    if fmt in ('pkcs12', 'p12', 'pfx', 'jks'):
        body['password'] = PASSWORD
    return body


def _held(data, fmt):
    """The subjects of the certificates in the file, in its order."""
    if fmt == 'pem':
        return [dn(c) for c in x509.load_pem_x509_certificates(data)]
    if fmt in ('pkcs7', 'p7b'):
        load = pkcs7.load_pem_pkcs7_certificates if data.startswith(b'-----') else pkcs7.load_der_pkcs7_certificates
        return [dn(c) for c in load(data)]
    if fmt == 'jks':
        import jks
        entry = next(iter(jks.KeyStore.loads(data, PASSWORD).private_keys.values()))
        return [dn(x509.load_der_x509_certificate(der)) for _kind, der in entry.cert_chain]
    _key, cert, more = pkcs12.load_key_and_certificates(data, PASSWORD.encode())
    return [dn(cert), *(dn(c) for c in more)]


CASES = [(kind, fmt) for kind, formats in {
    'certificate': ('pem', 'pkcs7', 'p7b', 'pkcs12', 'pfx', 'jks'),
    'user_certificate': ('pem', 'pkcs7', 'p7b', 'pkcs12', 'p12', 'pfx', 'jks'),
    'ca': ('pem', 'pkcs7', 'p7b', 'pkcs12', 'pfx', 'jks'),
    'mtls': ('pem', 'pkcs12', 'p12', 'pfx'),
    'key_recovery': ('pkcs12',),
}.items() for fmt in formats]


def test_every_export_route_is_classified(app):
    """A route added under such a path is classified above, and one that sends a chain is in the matrix."""
    exportish = re.compile(r'(export|download|recover|bundle|fullchain|chain)$')
    found = {str(r) for r in app.url_map.iter_rules()
             if str(r).startswith('/api/') and exportish.search(re.sub(r'/<[^>]+>$', '', str(r)))}
    assert found == {*CHAIN_ROUTES, *SEVERAL_ROUTES, *OTHER_ROUTES}
    assert {kind for kind, _fmt in CASES} == set(CHAIN_ROUTES.values())


def test_every_route_taking_a_chain_can_require_it():
    from api.v2 import key_recovery, mtls, user_certificates
    from api.v2.cas import export as ca_export
    from api.v2.certificates import export
    for options in (export.EXPORT_OPTIONS, user_certificates.EXPORT_OPTIONS, ca_export.EXPORT_OPTIONS,
                    mtls.DOWNLOAD_OPTIONS, key_recovery.RECOVER_OPTIONS):
        assert 'require_chain' in options


@pytest.mark.parametrize('kind, fmt', CASES)
def test_a_complete_chain_says_nothing(app, auth_client, pki, kind, fmt):
    url = _url(app, auth_client, pki, kind, 'all')
    r = auth_client.post(url, json=_body(kind, fmt, require_chain=True))
    assert r.status_code == 200, r.data[:300]
    assert TOLD not in r.headers and MISSING not in r.headers
    assert dn(pki.inter) in _held(r.data, fmt)


@pytest.mark.parametrize('kind, fmt', CASES)
def test_an_unknown_root_is_told_as_the_upper_end(app, auth_client, pki, kind, fmt):
    url = _url(app, auth_client, pki, kind, 'inter')
    r = auth_client.post(url, json=_body(kind, fmt))
    assert r.status_code == 200, r.data[:300]
    assert r.headers[TOLD] == 'upper'
    assert unquote(r.headers[MISSING]) == dn(pki.root)
    assert dn(pki.inter) in _held(r.data, fmt)


@pytest.mark.parametrize('kind, fmt', [c for c in CASES if c[0] != 'ca'])
@pytest.mark.parametrize('known', ['none', 'root'])
def test_an_unknown_intermediate_is_told_as_the_issuer(app, auth_client, pki, kind, fmt, known):
    url = _url(app, auth_client, pki, kind, known)
    r = auth_client.post(url, json=_body(kind, fmt))
    assert r.status_code == 200, r.data[:300]
    assert r.headers[TOLD] == 'direct'
    assert unquote(r.headers[MISSING]) == dn(pki.inter)
    assert _held(r.data, fmt) == [dn(pki.leaf)]


@pytest.mark.parametrize('kind, fmt', CASES)
@pytest.mark.parametrize('known', ['none', 'inter'])
def test_require_chain_refuses_before_anything_leaves(app, auth_client, pki, kind, fmt, known):
    if kind == 'ca' and known == 'none':
        pytest.skip('the CA exported is held')
    url = _url(app, auth_client, pki, kind, known)
    with app.app_context():
        before = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
    r = auth_client.post(url, json=_body(kind, fmt, require_chain=True))
    assert r.status_code == 409, r.data[:300]
    missing, position = (pki.inter, 'direct') if known == 'none' else (pki.root, 'upper')
    details = r.get_json()['details']
    assert (details['code'], details['missing_issuer'], details['position']) == (
        'chain_incomplete', dn(missing), position)
    assert dn(missing) in r.get_json()['message']
    assert b'PRIVATE KEY' not in r.data
    with app.app_context():
        written = [a.action for a in AuditLog.query.filter(AuditLog.id > before)
                   if 'export' in a.action or 'download' in a.action or 'recover' in a.action]
        assert written == []


def test_a_refused_recovery_keeps_its_approval(app, auth_client, pki):
    url = _url(app, auth_client, pki, 'key_recovery', 'inter')
    assert auth_client.post(url, json=_body('key_recovery', 'pkcs12', require_chain=True)).status_code == 409
    r = auth_client.post(url, json=_body('key_recovery', 'pkcs12'))
    assert r.status_code == 200, r.data[:300]


def test_a_get_says_it_too(app, auth_client, pki):
    url = _url(app, auth_client, pki, 'certificate', 'inter')
    r = auth_client.get(f'{url}?format=pem&include_chain=true')
    assert r.headers[TOLD] == 'upper'
    assert auth_client.get(f'{url}?format=pem&include_chain=true&require_chain=true').status_code == 409


def test_without_a_chain_asked_nothing_is_told(app, auth_client, pki):
    url = _url(app, auth_client, pki, 'certificate', 'none')
    for body in ({'format': 'pem'}, {'format': 'der'}, {'format': 'pkcs12', 'password': PASSWORD}):
        r = auth_client.post(url, json=body)
        assert r.status_code == 200 and TOLD not in r.headers, body


@pytest.mark.parametrize('fmt', ['pem', 'der', 'key'])
def test_require_chain_without_a_chain_is_refused(app, auth_client, pki, fmt):
    url = _url(app, auth_client, pki, 'certificate', 'all')
    r = auth_client.post(url, json={'format': fmt, 'require_chain': True})
    assert r.status_code == 400 and 'require_chain' in r.get_json()['message']


def test_a_format_without_room_for_the_chain_says_it_is_left_out(app, auth_client, pki):
    url = _url(app, auth_client, pki, 'certificate', 'all')
    r = auth_client.post(url, json={'format': 'key', 'include_chain': True})
    assert r.status_code == 200 and r.headers[TOLD] == 'not-included'
    r = auth_client.post(url, json={'format': 'key', 'include_chain': True, 'require_chain': True})
    assert r.status_code == 400 and b'PRIVATE KEY' not in r.data


@pytest.mark.parametrize('route', SEVERAL_ROUTES)
def test_an_export_of_several_says_it_carries_no_chain(app, auth_client, pki, route):
    from models import CA
    refid = _hold(app, pki, 'inter')
    with app.app_context():
        ids = [CA.query.filter_by(refid=refid).first().id] if '/cas/' in route else [pki.store_leaf(refid)]
    body = {'format': 'pem', 'ids': ids}
    assert TOLD not in auth_client.post(route, json=body).headers
    r = auth_client.post(route, json={**body, 'include_chain': True})
    assert r.status_code == 200 and r.headers[TOLD] == 'not-included'
    r = auth_client.post(route, json={**body, 'include_chain': True, 'require_chain': True})
    assert r.status_code == 400 and 'require_chain' in r.get_json()['message']
    if not route.endswith('bulk/export'):
        assert auth_client.get(f'{route}?include_chain=true').headers[TOLD] == 'not-included'


def test_a_root_of_the_trust_store_completes_the_chain_of_a_ca_too(app, auth_client, pki):
    url = _url(app, auth_client, pki, 'ca', 'inter')
    with app.app_context():
        pki.trust(pki.root)
    r = auth_client.post(url, json=_body('ca', 'pem', require_chain=True))
    assert r.status_code == 200, r.data[:300]
    assert _held(r.data, 'pem') == [dn(pki.inter), dn(pki.root)]


def test_a_recovered_key_leaves_with_the_chain_stored_with_the_certificate(app, auth_client, pki):
    _set_dual_control(app, False)
    with app.app_context():
        cert_id = pki.store_leaf(inline=(pki.inter,))
    rid = _open_request(auth_client, cert_id)
    auth_client.post(f'/api/v2/key-recovery/{rid}/approve', json={})
    r = auth_client.post(f'/api/v2/key-recovery/{rid}/recover', json={'password': PASSWORD})
    assert r.status_code == 200, r.data[:300]
    assert _held(r.data, 'pkcs12') == [dn(pki.leaf), dn(pki.inter)]
    assert r.headers[TOLD] == 'upper'


def test_a_hole_inside_the_chain_is_told(app, auth_client, pki):
    """The issuing CA lost its certificate, the root is held: the file jumps from the leaf to the root."""
    from models import CA
    url = _url(app, auth_client, pki, 'certificate', 'all')
    with app.app_context():
        CA.query.filter_by(subject=dn(pki.inter)).first().crt = 'bm90IGEgY2VydGlmaWNhdGU='
        db.session.commit()
    r = auth_client.post(url, json=_body('certificate', 'pem', include_root=True))
    assert r.headers[TOLD] == 'direct' and unquote(r.headers[MISSING]) == dn(pki.inter)


def test_a_chain_whose_root_is_left_out_on_request_is_complete(app, auth_client, pki):
    url = _url(app, auth_client, pki, 'certificate', 'all')
    r = auth_client.post(url, json=_body('certificate', 'pem', include_root=False))
    assert _held(r.data, 'pem') == [dn(pki.leaf), dn(pki.inter)] and TOLD not in r.headers


def test_the_name_in_the_header_is_ascii_and_bounded(app):
    from utils.delivered_chain import ChainGap
    value = ChainGap('CN=Autorité\r\nX-Evil: 1,O=' + 'é' * 5000, 'direct').headers()[MISSING]
    assert value.isascii() and value.isprintable() and len(value) < 4096
    assert unquote(value).startswith('CN=Autorité\r\nX-Evil: 1,O=é')


def test_the_headers_are_readable_from_another_origin(app, auth_client, pki, monkeypatch):
    url = _url(app, auth_client, pki, 'certificate', 'inter')
    r = auth_client.get(f'{url}?format=pem&include_chain=true', headers={'Origin': 'https://localhost:8443'})
    exposed = r.headers.get('Access-Control-Expose-Headers', '')
    assert TOLD in exposed and MISSING in exposed


@pytest.mark.parametrize('known, expected', [('all', None), ('inter', 'upper'), ('none', 'direct')])
def test_the_details_say_it_before_the_export(app, auth_client, pki, known, expected):
    url = _url(app, auth_client, pki, 'certificate', known)
    status = auth_client.get(url.rsplit('/', 1)[0]).get_json()['data']['chain_status']
    assert (status['chain_gap'] or {}).get('position') == expected
    assert all((v['chain_gap'] or {}).get('position') == expected for v in status['variants'])
    with app.app_context():
        enrolment = pki.enrol()
    data = auth_client.get(f'/api/v2/user-certificates/{enrolment}').get_json()['data']
    assert (data['chain_gap'] or {}).get('position') == expected


def test_the_variants_of_a_ca_say_it_before_the_export(app, auth_client, pki):
    url = _url(app, auth_client, pki, 'ca', 'inter')
    variants = auth_client.get(url.replace('/export', '/chain-variants')).get_json()['data']
    assert [v['chain_gap'] for v in variants] == [{'missing_issuer': dn(pki.root), 'position': 'upper'}]


@pytest.mark.parametrize('error', [RuntimeError, ValueError])
def test_a_chain_that_cannot_be_judged_never_reads_as_complete(app, auth_client, pki, monkeypatch, error):
    from api.v2.cas import export as ca_export
    from api.v2.certificates import export as cert_export

    def broken(*_a, **_k):
        raise error('no chain')
    cert, ca = _url(app, auth_client, pki, 'certificate', 'all'), None
    with app.app_context():
        enrolment = pki.enrol()
        ca = CA.query.filter_by(subject=dn(pki.inter)).first().id
    for module in (cert_export, ca_export):
        monkeypatch.setattr(module, 'chain_gap', broken)
    monkeypatch.setattr(cert_export, 'chain_and_gap', broken)
    status = auth_client.get(cert.rsplit('/', 1)[0]).get_json()['data']['chain_status']
    of_user = auth_client.get(f'/api/v2/user-certificates/{enrolment}').get_json()['data']
    of_ca = auth_client.get(f'/api/v2/cas/{ca}/chain-variants').get_json()['data']
    assert status['chain_gap'] == of_user['chain_gap'] == {'missing_issuer': dn(pki.inter), 'position': 'not-built'}
    assert [v['chain_gap'] for v in of_ca] == [{'missing_issuer': dn(pki.root), 'position': 'not-built'}]
