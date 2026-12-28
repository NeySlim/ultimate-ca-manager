"""An earlier certificate of a renewed one is told apart everywhere: out of the ordinary list and of every
count, found by its serial, tracked by the alerts and the discovery until its replacement is proven."""
import json
from datetime import timedelta

import pytest

from models import CA, Certificate, KeyRecoveryRequest, db
from models.discovered_certificate import DiscoveredCertificate
from models.email_notification import NotificationConfig, NotificationLog
from services import expiry_alert_service
from services.cert import versions
from services.cert_service import CertificateService
from services.notification.scheduler import NotificationSchedulerMixin
from services.notification.sender import NotificationSenderMixin
from tests.test_import_issuer_signature import _gen, _leaf as external_leaf
from tests.test_previous_versions import _versions, default  # noqa: F401  (fixture)
from tests.test_renewal_in_place import _renew, _state, ca, leaf, rows  # noqa: F401
from utils.datetime_utils import utc_now


def _get(client, url):
    r = client.get(url)
    assert r.status_code == 200, r.data
    return r.get_json()


def _figures(app, client, ca_id):
    """Every count a service enters, by where it is read."""
    from services.report_service import ReportService
    from services.reporting.formatters import collect_report_data
    stats = _get(client, '/api/v2/certificates/stats')['data']
    found = {f'stats.{k}': stats[k] for k in ('total', 'valid', 'expiring', 'revoked')}
    board = _get(client, '/api/v2/dashboard/stats')['data']
    found.update({f'dashboard.{k}': v for k, v in board.items() if isinstance(v, int) and 'renew' not in k})
    found['list'] = _get(client, '/api/v2/certificates?per_page=1')['meta']['total']
    found['ca'] = _get(client, f'/api/v2/cas/{ca_id}')['data']['certs']
    found['ca list'] = _get(client, f'/api/v2/cas/{ca_id}/certificates')['meta']['total']
    found['expiring widget'] = len(_get(client, '/api/v2/dashboard/expiring-certs?limit=50')['data'])
    trend = _get(client, '/api/v2/dashboard/certificate-trend?days=30')['data']
    rows = trend['trend'] if isinstance(trend, dict) else trend
    found['trend issued'] = sum(day['issued'] for day in rows)
    with app.app_context():
        found['inventory'] = ReportService._generate_certificate_inventory({})['summary']['total']
        found['expiring report'] = ReportService._generate_expiring_certificates({'days': 90})['summary']['total_expiring']
        found['report'] = len(collect_report_data().get('all_certs', [])) or None
    return found


def test_a_renewed_certificate_counts_once(app, auth_client, ca, leaf):  # noqa: F811
    cid = leaf(days=80)
    before = _figures(app, auth_client, ca['id'])
    _renew(app, cid)
    assert _figures(app, auth_client, ca['id']) == before


def test_the_list_hides_it_and_its_serial_finds_it(app, auth_client, leaf):  # noqa: F811
    cn = 'apart-list.renew.test'
    cid = leaf(cn)
    old_serial = _state(app, cid)['serial']
    _renew(app, cid)
    [version] = _versions(app, cid)

    def ids(query):
        return {row['id'] for row in _get(auth_client, f'/api/v2/certificates?per_page=100&{query}')['data']}
    assert version['id'] not in ids('') and version['id'] not in ids(f'search={cn}') and cid in ids(f'search={cn}')
    assert ids(f'search={old_serial}') == ids(f'search={int(old_serial):x}') == {version['id']}
    assert ids(f'search={old_serial[:20]}') == {version['id']}  # part of it, as for any certificate
    assert version['id'] in ids('status=archived')
    assert version['id'] not in ids('status=valid&status=expiring')

    def found(query):
        return {row['id'] for row in _get(auth_client, f'/api/v2/search?q={query}&limit=20')['data']['certificates']}
    assert found(cn) == {cid} and found(old_serial) == {version['id']}


def test_it_is_exported_when_it_is_chosen(app, auth_client, leaf):  # noqa: F811
    cid = leaf()
    _renew(app, cid)
    [version] = _versions(app, cid)
    r = auth_client.post('/api/v2/certificates/bulk/export', json={'ids': [version['id']], 'format': 'pem'})
    assert r.status_code == 200 and r.headers['X-Exported-Count'] == '1'


# --------------------------------------------------------------- alerts

@pytest.fixture
def alerts(app):
    with app.app_context():
        NotificationConfig.query.filter_by(type='cert_expiring').delete()
        db.session.add(NotificationConfig(type='cert_expiring', enabled=True, days_before=30,
                                          recipients=json.dumps(['ops@example.test'])))
        db.session.commit()
    yield
    with app.app_context():
        NotificationConfig.query.filter_by(type='cert_expiring').delete()
        NotificationLog.query.delete()
        db.session.commit()


def _alerted(app):
    with app.app_context():
        return {item['cert'].id for item in NotificationSchedulerMixin.check_expiring_certificates()}


def _reminded(app):
    with app.app_context():
        return {row['id']: row for row in expiry_alert_service.get_expiring_certificates(days=30)}


def test_an_unproven_replacement_is_still_alerted_and_says_what_it_is(app, leaf, alerts, monkeypatch):  # noqa: F811
    name = 'apart-alert.renew.test'
    cid = leaf(name, days=10)
    _renew(app, cid, validity_days=365)
    [version] = _versions(app, cid)
    assert version['id'] in _alerted(app) and cid not in _alerted(app)
    assert _reminded(app)[version['id']]['previous_version_of'] == {'id': cid, 'name': name}
    sent = []
    monkeypatch.setattr('services.notification.sender.EmailService.send_email', lambda **kw: sent.append(kw) or (True, ''))
    with app.app_context():
        NotificationSenderMixin.send_cert_expiring_notification(db.session.get(Certificate, version['id']), 10, ['a@b.test'])
    day = version['replaced_at'][:10]
    assert sent[0]['subject'] == f'UCM Alert: Previous version of {name}, replaced on {day}, expires in 10 days'
    assert 'renew or replace this certificate' not in sent[0]['body_html']


def test_a_proven_replacement_is_alerted_no_more(app, leaf, alerts):  # noqa: F811
    cid = leaf(days=10)
    _renew(app, cid, validity_days=365)
    [version] = _versions(app, cid)
    with app.app_context():
        db.session.get(Certificate, version['id']).replacement_deployed_at = utc_now()
        db.session.commit()
    assert version['id'] not in _alerted(app) and version['id'] not in _reminded(app)


def test_a_certificate_its_enrolment_replaced_is_not_alerted(app, leaf, alerts):  # noqa: F811
    """SCEP, EST and WSTEP archive the certificate a device renewed: it has its successor."""
    cid = leaf(days=10, source='scep')
    assert cid in _alerted(app) and cid in _reminded(app)
    with app.app_context():
        db.session.get(Certificate, cid).archived = True
        db.session.commit()
    assert cid not in _alerted(app) and cid not in _reminded(app)


def test_the_expired_event_follows_the_same_rule(app, leaf):  # noqa: F811
    cid = leaf(days=10, source='scep')
    with app.app_context():
        row = db.session.get(Certificate, cid)
        window = (row.valid_to - timedelta(minutes=1), row.valid_to + timedelta(minutes=1))
        counted = expiry_alert_service.count_expired_between(*window)
        row.archived = True
        db.session.commit()
        assert expiry_alert_service.count_expired_between(*window) == counted - 1


def test_the_expired_event_says_it_was_replaced(app, leaf, monkeypatch):  # noqa: F811
    cid = leaf('apart-expired.renew.test', days=10)
    _renew(app, cid, validity_days=365)
    [version] = _versions(app, cid)
    sent = {}
    monkeypatch.setattr('services.webhook_service.emit_cert_expired', lambda cert, **_kw: sent.update({cert.get('id'): cert}))
    with app.app_context():
        end = db.session.get(Certificate, version['id']).valid_to
        assert expiry_alert_service._emit_expiry_webhooks(expiring=False, now=end + timedelta(minutes=1))
    assert sent[version['id']]['previous_version_of'] == {'id': cid, 'name': 'apart-expired.renew.test'}
    assert sent[version['id']]['replaced_at']


# --------------------------------------------------------------- discovery

def test_discovery_recognises_the_replaced_certificate(app, leaf):  # noqa: F811
    from services.discovery_service import DiscoveryService
    name = 'apart-seen.renew.test'
    cid = leaf(name)
    with app.app_context():
        service = DiscoveryService()
        service._build_fingerprint_index()  # the index another scan left in this process
        digest = versions.certificate_digest(db.session.get(Certificate, cid).crt).upper()
        seen = DiscoveredCertificate(target='192.0.2.7', port=443, fingerprint_sha256=digest, status='managed',
                                     ucm_certificate_id=cid)
        db.session.add(seen)
        db.session.commit()
        seen_id = seen.id
    try:
        _renew(app, cid)
        [version] = _versions(app, cid)
        with app.app_context():
            index = service._build_fingerprint_index()
            new = versions.certificate_digest(db.session.get(Certificate, cid).crt).upper()
            assert (index[digest], index[new]) == (version['id'], cid)
            rows, _ = service.get_all()
            [shown] = [r for r in rows if r['id'] == seen_id]
            assert shown['status'] == 'managed' and shown['ucm_certificate_id'] == version['id']
            assert shown['previous_version_of'] == {'id': cid, 'name': name, 'replaced_at': version['replaced_at']}
    finally:
        with app.app_context():
            DiscoveredCertificate.query.filter_by(id=seen_id).delete()
            db.session.commit()


# --------------------------------------------------------------- purge, hold

def test_the_purge_keeps_the_key_of_an_earlier_version(app, ca, leaf):  # noqa: F811
    from services.crl import CRLService
    kept, keyless, alone, asked = leaf(), leaf(), leaf(), leaf()
    for cid in (kept, keyless, alone):
        _renew(app, cid, old_certificate=versions.Choice(versions.NOW))
    with app.app_context():
        ids = [versions.versions_of(cid)[0].id for cid in (kept, keyless, alone)] + [asked]
        past = utc_now() - timedelta(days=1)
        CertificateService.revoke_certificate(asked, reason='superseded', username='purge-test')
        for cert_id in ids:
            db.session.get(Certificate, cert_id).valid_to = past
        db.session.get(Certificate, ids[1]).prv = None
        # Its record was deleted: still the only holder of its key
        db.session.get(Certificate, ids[2]).version_of_id = None
        # Never renewed, but a recovery of its key is open
        db.session.add(KeyRecoveryRequest(cert_id=asked, cert_refid=db.session.get(Certificate, asked).refid, reason='r',
                                          status='approved', requested_by='purge-test', requested_at=past))
        db.session.commit()
        assert CRLService.purge_expired_revoked_certificates(ca['id']) == 1
        assert [db.session.get(Certificate, i) is not None for i in ids] == [True, False, True, True]
        KeyRecoveryRequest.query.filter_by(requested_by='purge-test').delete()
        db.session.commit()


def test_lifting_a_hold_lifts_what_was_held_with_it(app, auth_client, leaf):  # noqa: F811
    cid = leaf()
    _renew(app, cid)
    _renew(app, cid)
    [late, early] = _versions(app, cid)
    base = '/api/v2/certificates'
    # One held on its own before the record stays held
    assert auth_client.post(f"{base}/{early['id']}/revoke", json={'reason': 'certificateHold'}).status_code == 200
    with app.app_context():
        db.session.get(Certificate, early['id']).revoked_at = utc_now() - timedelta(hours=1)
        db.session.commit()
    assert auth_client.post(f'{base}/{cid}/revoke', json={'reason': 'certificateHold'}).status_code == 200
    assert [v['revoked'] for v in _versions(app, cid)] == [True, True]
    assert auth_client.post(f'{base}/{cid}/unhold').status_code == 200
    assert not _state(app, cid)['revoked']
    assert [v['revoked'] for v in _versions(app, cid)] == [False, True]


# --------------------------------------------------------------- import

def test_importing_again_reaches_the_right_row(app, ca, leaf):  # noqa: F811
    import base64
    from cryptography import x509
    from services.import_service import find_existing_certificate
    cid = leaf()
    _renew(app, cid)
    with app.app_context():
        version = versions.versions_of(cid)[0]
        for row in (version, db.session.get(Certificate, cid)):
            cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
            found = find_existing_certificate({'subject': row.subject, 'issuer': row.issuer}, cert)
            assert found.id == row.id
        # One of the same names under another key belongs to the record, not to what it replaced
        record = db.session.get(Certificate, cid)
        issuer = x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca['id']).crt))
        namesake, _key = external_leaf(record.subject_cn, issuer, _gen())
        assert find_existing_certificate({'subject': record.subject, 'issuer': record.issuer}, namesake).id == cid


def test_an_mtls_sign_in_is_not_offered_the_replaced_certificate(app, auth_client, leaf):  # noqa: F811
    cid = leaf()
    with app.app_context():
        db.session.get(Certificate, cid).cert_type = 'usr_cert'
        db.session.commit()
    _renew(app, cid)
    offered = {row['id'] for row in _get(auth_client, '/api/v2/mtls/available-certificates')['data']}
    assert cid in offered and _versions(app, cid)[0]['id'] not in offered
