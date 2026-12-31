"""A certificate found by a scan is shown as the SSL Checker shows it, from what the scan kept, and an
import of it, by any route, shows in the discovery at once (#531)."""
import json
import uuid

import pytest

from models import CA, Certificate, DiscoveredCertificate, ScanRun, db
from services.discovery import DiscoveryService
from tests.api_contract import assert_contract
from tests.test_ssl_checker_chain import _check, _issue, _pem, pki, serve  # noqa: F401 - fixtures

IMPORT = '/api/v2/certificates/import'


@pytest.fixture
def found(app, serve, pki, monkeypatch):  # noqa: F811
    """A scan of a local server: (server, id of the certificate found)."""
    for name in ('scan_started', 'scan_progress', 'scan_complete', 'new_cert', 'cert_changed'):
        monkeypatch.setattr(f'websocket.emitters.on_discovery_{name}', lambda *a, **k: None)
    ids = []

    def scan(key, certs):
        server = serve(key, certs)
        with app.app_context():
            run = ScanRun(total_targets=1, triggered_by='manual')
            db.session.add(run)
            db.session.commit()
            DiscoveryService()._do_scan(run.id, [('127.0.0.1', server.port)], None, timeout=5, max_workers=2)
            row = DiscoveredCertificate.query.filter_by(target='127.0.0.1', port=server.port, sni_hostname='').one()
            ids.append(row.id)
            return server, row.id
    yield scan
    with app.app_context():
        db.session.rollback()
        for row in DiscoveredCertificate.query.filter_by(target='127.0.0.1').all():
            db.session.delete(row)
        db.session.commit()


def _detail(client, row_id):
    r = client.get(f'/api/v2/discovery/{row_id}')
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _import(client, pem, **form):
    return client.post(IMPORT, data={'pem_content': pem, 'import_key': 'false', 'update_existing': 'false', **form},
                       content_type='multipart/form-data')


def _forget(app, pem):
    with app.app_context():
        import base64
        stored = base64.b64encode(pem.encode()).decode()
        for model in (Certificate, CA):
            for row in model.query.filter_by(crt=stored).all():
                db.session.delete(row)
        db.session.commit()


def test_the_detail_is_the_ssl_checkers_answer(auth_client, found, pki):  # noqa: F811
    server, row_id = found(pki['leaf'][1], [pki['leaf'][0], pki['inter'][0], pki['root'][0]])
    checked = _check(auth_client, server.port)
    shown = _detail(auth_client, row_id)['inspection']
    assert shown['handshake_kept'] is True and shown['tls_version'] == checked['tls_version']
    assert shown['cipher']['name'] == checked['cipher']['name']
    assert [c['pem'] for c in shown['chain']] == [_pem(pki[n][0]) for n in ('leaf', 'inter', 'root')]
    # The one difference: an address scanned is no name the certificate should carry
    same = set(checked) - {'cipher', 'issues', 'has_issues', 'hostname_match'}
    assert {k: shown[k] for k in same} == {k: checked[k] for k in same}
    assert shown['hostname_match'] is None and shown['issues'] == []
    assert_contract('discovery_found', _detail(auth_client, row_id))


def test_a_name_scanned_is_compared_with_the_certificate(app, auth_client, found, pki):  # noqa: F811
    _server, row_id = found(pki['leaf'][1], [pki['leaf'][0]])
    with app.app_context():
        DiscoveredCertificate.query.filter_by(id=row_id).update({'target': 'other.test'})
        db.session.commit()
        try:
            assert _detail(auth_client, row_id)['inspection']['issues'] == [
                'Hostname mismatch: other.test not in SANs']
        finally:
            DiscoveredCertificate.query.filter_by(id=row_id).update({'target': '127.0.0.1'})
            db.session.commit()


@pytest.mark.parametrize('kept', [None, 'AA' * 32])
def test_a_certificate_whose_handshake_was_not_kept_says_so(app, auth_client, found, pki, kept):  # noqa: F811
    """A row of before (NULL), and one a node of the release before gave another certificate since."""
    _server, row_id = found(pki['leaf'][1], [pki['leaf'][0], pki['inter'][0]])
    with app.app_context():
        DiscoveredCertificate.query.filter_by(id=row_id).update({'handshake_fingerprint': kept})
        db.session.commit()
    shown = _detail(auth_client, row_id)['inspection']
    assert (shown['handshake_kept'], shown['tls_version'], shown['cipher']) == (False, None, None)
    assert [c['pem'] for c in shown['chain']] == [_pem(pki['leaf'][0])], 'the leaf can still be imported'


def test_an_unreadable_certificate_has_no_inspection(app, auth_client, found, pki):  # noqa: F811
    _server, row_id = found(pki['leaf'][1], [pki['leaf'][0]])
    with app.app_context():
        DiscoveredCertificate.query.filter_by(id=row_id).update({'pem_certificate': 'garbage'})
        db.session.commit()
    assert _detail(auth_client, row_id)['inspection'] is None


def test_an_import_shows_at_once_and_after_the_next_scan(app, auth_client, found, pki):  # noqa: F811
    pem = _pem(pki['leaf'][0])
    _server, row_id = found(pki['leaf'][1], [pki['leaf'][0]])
    assert _detail(auth_client, row_id)['status'] == 'unmanaged'
    r = _import(auth_client, pem)
    assert r.status_code == 201, r.data
    try:
        shown = _detail(auth_client, row_id)
        assert (shown['status'], shown['ucm_certificate_id']) == ('managed', r.get_json()['data']['id'])
        _server, again = found(pki['leaf'][1], [pki['leaf'][0]])
        assert _detail(auth_client, again)['status'] == 'managed'
    finally:
        _forget(app, pem)


def test_a_ca_certificate_served_and_imported_shows_its_ca(app, auth_client, found):
    authority = _issue(f'Served CA {uuid.uuid4().hex[:6]}', ca=True)
    pem = _pem(authority[0])
    _server, row_id = found(authority[1], [authority[0]])
    assert _detail(auth_client, row_id)['status'] == 'unmanaged'
    r = _import(auth_client, pem)
    assert r.status_code == 201, r.data
    try:
        for held in (row_id, found(authority[1], [authority[0]])[1]):  # at once, and by the next scan
            shown = _detail(auth_client, held)
            assert (shown['status'], shown['ucm_certificate_id'], shown['ucm_ca_id']) == (
                'managed', None, r.get_json()['data']['id'])
    finally:
        _forget(app, pem)


def test_a_certificate_stored_in_an_existing_row_shows_at_once(app, found, pki):  # noqa: F811
    """A request completed, or a record updated by an import: the row was there before its certificate."""
    import base64
    _server, row_id = found(pki['leaf'][1], [pki['leaf'][0]])
    with app.app_context():
        request = Certificate(refid=uuid.uuid4().hex, descr='waiting')
        db.session.add(request)
        db.session.commit()
        assert db.session.get(DiscoveredCertificate, row_id).status == 'unmanaged'
        DiscoveryService().inventory()  # the index is built before the row holds a certificate
        request.crt = base64.b64encode(_pem(pki['leaf'][0]).encode()).decode()
        db.session.commit()
        row = db.session.get(DiscoveredCertificate, row_id)
        assert (row.status, row.ucm_certificate_id) == ('managed', request.id)
        # And the index a scan reads knows it, although no row was added
        assert DiscoveryService().inventory().certificate(row.fingerprint_sha256) == request.id
        db.session.delete(request)
        db.session.commit()


def test_an_endpoint_that_failed_since_stays_an_error(app, auth_client, found, pki):  # noqa: F811
    _server, row_id = found(pki['leaf'][1], [pki['leaf'][0]])
    with app.app_context():
        DiscoveredCertificate.query.filter_by(id=row_id).update({'status': 'error', 'scan_error': 'x'})
        db.session.commit()
    try:
        _import(auth_client, _pem(pki['leaf'][0]))
        assert _detail(auth_client, row_id)['status'] == 'error'
    finally:
        _forget(app, _pem(pki['leaf'][0]))


def test_the_index_reads_only_the_certificates_added(app, monkeypatch):
    import base64
    from services.discovery import fingerprint
    read = []
    real = fingerprint._prints
    monkeypatch.setattr(fingerprint, '_prints', lambda rows: (read.append({r[0] for r in rows}), real(rows))[1])
    with app.app_context():
        rows = []
        for n in range(3):
            rows.append(Certificate(refid=uuid.uuid4().hex, descr=f'n{n}', crt=base64.b64encode(
                _pem(_issue(f'index{n}.test')[0]).encode()).decode()))
        fingerprint.FingerprintMixin.invalidate_fingerprint_cache()
        db.session.add(rows[0])
        db.session.commit()
        service = DiscoveryService()
        service.inventory()
        db.session.add_all(rows[1:])
        db.session.commit()
        read.clear()
        service.inventory()
        service.inventory()
        # A certificate renewed by an earlier test may be read again, one already indexed never is
        added = {row.id for row in rows[1:]}
        assert len(read) == 1 and added <= read[0] and rows[0].id not in read[0]
        # Renewed in place: that one alone, and its former certificate is no longer held
        from utils.datetime_utils import utc_now
        former = fingerprint._fingerprint(rows[0].crt)
        read.clear()
        renewed = _pem(_issue('renewed.test')[0])
        rows[0].crt, rows[0].renewed_at = base64.b64encode(renewed.encode()).decode(), utc_now()
        db.session.commit()
        held = service.inventory()
        assert len(read) == 1 and not added & read[0]
        assert held.certificate(former) is None
        assert held.certificate(fingerprint._fingerprint(rows[0].crt)) == rows[0].id
        for row in rows:
            db.session.delete(row)
        db.session.commit()


def test_the_json_of_the_list_carries_no_chain(auth_client, found, pki):  # noqa: F811
    found(pki['leaf'][1], [pki['leaf'][0], pki['inter'][0]])
    text = json.dumps(auth_client.get('/api/v2/discovery?per_page=10').get_json())
    assert 'BEGIN CERTIFICATE' not in text
