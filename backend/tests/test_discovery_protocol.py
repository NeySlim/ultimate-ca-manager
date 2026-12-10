"""The STARTTLS protocol of a discovery profile (#496): set and read through the API (auto when
absent), handed by every scan path to the probe, and the protocol used kept on each result."""
import csv
import io
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from models import db, DiscoveredCertificate, ScanProfile, ScanRun
from services.discovery import DiscoveryService
from services.discovery_scheduler_task import DiscoverySchedulerTask

PROFILES = '/api/v2/discovery/profiles'


def _name():
    return f'starttls-{uuid.uuid4().hex[:8]}'


@pytest.fixture
def quiet(monkeypatch):
    for name in ('on_discovery_scan_started', 'on_discovery_scan_progress', 'on_discovery_scan_complete',
                 'on_discovery_new_cert', 'on_discovery_cert_changed'):
        monkeypatch.setattr(f'websocket.emitters.{name}', lambda *a, **k: None)
    monkeypatch.setattr(DiscoveryService, '_send_notifications', lambda self, *a, **k: None)


def test_a_profile_is_auto_unless_told_otherwise(app, auth_client):
    r = auth_client.post(PROFILES, json={'name': _name(), 'targets': ['192.0.2.70']})
    assert r.status_code == 201, r.data
    profile = r.get_json()['data']
    assert profile['protocol'] == 'auto'
    with app.app_context():
        assert db.session.get(ScanProfile, profile['id']).protocol is None


def test_a_profile_keeps_its_protocol_and_changes_it(app, auth_client):
    r = auth_client.post(PROFILES, json={'name': _name(), 'targets': ['192.0.2.71'], 'ports': [2525],
                                         'protocol': 'smtp'})
    assert r.status_code == 201, r.data
    pid = r.get_json()['data']['id']
    assert r.get_json()['data']['protocol'] == 'smtp'
    r = auth_client.put(f'{PROFILES}/{pid}', json={'protocol': 'IMAP'})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['protocol'] == 'imap'
    r = auth_client.put(f'{PROFILES}/{pid}', json={'protocol': 'auto'})
    assert r.get_json()['data']['protocol'] == 'auto'
    with app.app_context():
        assert db.session.get(ScanProfile, pid).protocol is None


@pytest.mark.parametrize('value', ['smtps', 'gopher', 5, ['smtp']])
def test_an_unknown_protocol_is_refused_everywhere(auth_client, value):
    r = auth_client.post(PROFILES, json={'name': _name(), 'targets': ['192.0.2.72'], 'protocol': value})
    assert r.status_code == 400 and 'protocol' in r.get_json()['message']
    r = auth_client.post('/api/v2/discovery/scan', json={'targets': ['192.0.2.72'], 'protocol': value})
    assert r.status_code == 400 and 'protocol' in r.get_json()['message']
    ok = auth_client.post(PROFILES, json={'name': _name(), 'targets': ['192.0.2.72']})
    r = auth_client.put(f"{PROFILES}/{ok.get_json()['data']['id']}", json={'protocol': value})
    assert r.status_code == 400 and 'protocol' in r.get_json()['message']


@pytest.fixture
def profile(app):
    with app.app_context():
        p = ScanProfile(name=_name(), targets=json.dumps(['192.0.2.73']), ports=json.dumps([2525]),
                        protocol='smtp', schedule_enabled=True, schedule_interval_minutes=60,
                        next_scan_at=datetime.now(timezone.utc) - timedelta(minutes=5))
        db.session.add(p)
        db.session.commit()
        pid = p.id
    yield pid
    with app.app_context():
        ScanProfile.query.filter_by(id=pid).delete()
        db.session.commit()


def test_a_manual_scan_of_a_profile_passes_its_protocol(auth_client, profile, monkeypatch):
    calls = []
    monkeypatch.setattr(DiscoveryService, 'start_scan', lambda self, **kw: calls.append(kw) or 1)
    r = auth_client.post(f'{PROFILES}/{profile}/scan')
    assert r.status_code == 200, r.data
    assert [c['protocol'] for c in calls] == ['smtp']


def test_a_scheduled_scan_of_a_profile_passes_its_protocol(app, profile, monkeypatch):
    calls = []
    monkeypatch.setattr(DiscoveryService, 'start_scan', lambda self, **kw: calls.append(kw) or 1)
    with app.app_context():
        DiscoverySchedulerTask.execute()
    assert [c['protocol'] for c in calls if c['profile_id'] == profile] == ['smtp']


def test_an_ad_hoc_scan_passes_its_protocol(auth_client, monkeypatch):
    calls = []
    monkeypatch.setattr(DiscoveryService, 'start_scan', lambda self, **kw: calls.append(kw) or 1)
    monkeypatch.setattr(DiscoveryService, 'start_subnet_scan', lambda self, **kw: calls.append(kw) or 1)
    for body in ({'targets': ['192.0.2.74']}, {'subnet': '192.0.2.76/30'}, {'targets': ['192.0.2.75']}):
        protocol = {'targets': ['192.0.2.75']} == body and 'ldap' or 'pop3'
        r = auth_client.post('/api/v2/discovery/scan', json={**body, 'ports': [1110], 'protocol': protocol})
        assert r.status_code == 200, r.data
    assert [c['protocol'] for c in calls] == ['pop3', 'pop3', 'ldap']


def test_start_scan_hands_the_protocol_to_the_scan_thread(app, monkeypatch):
    captured = {}

    class _Thread:
        def __init__(self, target=None, args=(), daemon=None):
            captured['args'] = args

        def start(self):
            from services.discovery.helpers import _scan_semaphore
            _scan_semaphore.release()
    monkeypatch.setattr('services.discovery.scanner.threading.Thread', _Thread)
    with app.app_context():
        DiscoveryService().start_scan(['192.0.2.77'], ports=[587], protocol='imap')
    assert 'imap' in captured['args']


def test_the_scan_keeps_the_protocol_used_and_re_probes_with_it(app, quiet, monkeypatch):
    seen = []
    base = f'198.51.100.{uuid.uuid4().int % 200 + 1}'

    def probe(self, host, port, timeout=None, resolve_dns=False, sni_hostname=None, protocol='auto'):
        seen.append((host, sni_hostname, protocol))
        r = {'target': host, 'port': port, 'protocol': 'smtp'}
        if sni_hostname:
            r['sni_hostname'] = sni_hostname
            r.update({'error': 'the server does not offer STARTTLS on SMTP', 'error_type': 'starttls'})
            return r
        r.update({'subject': 'CN=mx.test', 'issuer': 'CN=CA', 'serial_number': '1',
                  'not_before': '2026-01-01T00:00:00+00:00', 'not_after': '2027-01-01T00:00:00+00:00',
                  'fingerprint_sha256': uuid.uuid4().hex.upper() * 2, 'pem_certificate': 'x',
                  'san_dns_names': ['mx.test'], 'san_ip_addresses': [], 'san_emails': [], 'san_uris': []})
        return r
    monkeypatch.setattr(DiscoveryService, 'probe_tls', probe)
    with app.app_context():
        run = ScanRun(total_targets=1, triggered_by='manual')
        db.session.add(run)
        db.session.commit()
        DiscoveryService()._do_scan(run.id, [(base, 2525)], None, timeout=1, max_workers=1, protocol='smtp')
        assert seen == [(base, None, 'smtp'), (base, 'mx.test', 'smtp')]
        row = DiscoveredCertificate.query.filter_by(target=base, port=2525, sni_hostname='').one()
        assert row.protocol == 'smtp' and row.to_dict()['protocol'] == 'smtp'
        DiscoveredCertificate.query.filter_by(target=base).delete()
        db.session.commit()


def test_a_starttls_error_is_kept_with_its_protocol(app, quiet, monkeypatch):
    base = f'198.51.100.{uuid.uuid4().int % 200 + 1}'

    def probe(self, host, port, timeout=None, resolve_dns=False, sni_hostname=None, protocol='auto'):
        return {'target': host, 'port': port, 'protocol': 'imap', 'error_type': 'starttls',
                'error': 'the server does not offer STARTTLS on IMAP'}
    monkeypatch.setattr(DiscoveryService, 'probe_tls', probe)
    with app.app_context():
        run = ScanRun(total_targets=1, triggered_by='manual')
        db.session.add(run)
        db.session.commit()
        DiscoveryService()._do_scan(run.id, [(base, 143)], None, timeout=1, max_workers=1)
        row = DiscoveredCertificate.query.filter_by(target=base, port=143).one()
        assert (row.status, row.protocol, row.scan_error) == (
            'error', 'imap', 'the server does not offer STARTTLS on IMAP')
        DiscoveredCertificate.query.filter_by(target=base).delete()
        db.session.commit()


def test_a_row_from_before_reads_as_direct_tls(app):
    with app.app_context():
        row = DiscoveredCertificate(target='192.0.2.79', port=443)
        assert row.to_dict()['protocol'] == 'tls'


def test_the_list_and_the_export_show_the_protocol(app, auth_client):
    target = f'mx-{uuid.uuid4().hex[:6]}.test'
    with app.app_context():
        db.session.add(DiscoveredCertificate(target=target, port=587, protocol='smtp', status='unmanaged',
                                             subject='CN=mx'))
        db.session.commit()
    try:
        r = auth_client.get(f'/api/v2/discovery?search={target}')
        assert [i['protocol'] for i in r.get_json()['data']['items']] == ['smtp']
        r = auth_client.get(f'/api/v2/discovery/export?format=csv&search={target}')
        header = next(csv.reader(io.StringIO(r.get_data(as_text=True))))
        rows = list(csv.DictReader(io.StringIO(r.get_data(as_text=True))))
        assert [row['protocol'] for row in rows] == ['smtp']
        # The columns from before keep their place; protocol comes last
        assert header == ['target', 'port', 'sni_hostname', 'dns_hostname', 'subject', 'issuer', 'serial_number',
                          'not_before', 'not_after', 'fingerprint_sha256', 'status',
                          'first_seen', 'last_seen', 'is_expired', 'days_until_expiry',
                          'san_dns_names', 'san_ip_addresses', 'scan_error', 'protocol']
    finally:
        with app.app_context():
            DiscoveredCertificate.query.filter_by(target=target).delete()
            db.session.commit()


def test_an_unknown_protocol_is_an_error_on_its_result_only(app, quiet):
    """A protocol no check stopped (an edited archive) fails each probe, not the run."""
    base = f'198.51.100.{uuid.uuid4().int % 200 + 1}'
    r = DiscoveryService().probe_tls(base, 443, 1, protocol='gopher')
    assert r['error_type'] == 'protocol' and 'protocol must be one of' in r['error']
    assert r.get('protocol') is None
    with app.app_context():
        run = ScanRun(total_targets=1, triggered_by='manual')
        db.session.add(run)
        db.session.commit()
        DiscoveryService()._do_scan(run.id, [(base, 443)], None, timeout=1, max_workers=1, protocol='gopher')
        assert db.session.get(ScanRun, run.id).status == 'completed'
        row = DiscoveredCertificate.query.filter_by(target=base, port=443).one()
        assert (row.status, row.protocol) == ('error', None)
        DiscoveredCertificate.query.filter_by(target=base).delete()
        db.session.commit()


@pytest.mark.parametrize('archived, stored', [('gopher', None), ('SMTP', 'smtp'), ('auto', None), (None, None),
                                              ('tls', 'tls')])
def test_a_restored_profile_keeps_a_known_protocol_only(app, archived, stored):
    from collections import defaultdict
    from services.backup.restore import RestorePlan, single_transaction
    from services.backup_service import BackupService
    name = _name()
    payload = {'scan_profiles': [{'name': name, 'targets': '["mx.example.com"]', 'ports': '[25]',
                                  'protocol': archived}]}
    with app.app_context():
        plan = RestorePlan.build(payload)
        try:
            with single_transaction():
                BackupService()._restore_scan_profiles(payload, defaultdict(int), plan)
            assert ScanProfile.query.filter_by(name=name).one().protocol == stored
            assert any(name in w for w in plan.warnings) == (archived == 'gopher')
        finally:
            ScanProfile.query.filter_by(name=name).delete()
            db.session.commit()


@pytest.mark.parametrize('archived, stored', [('gopher', None), ('SMTP', 'smtp'), ('tls', 'tls'), (None, None)])
def test_a_restored_result_keeps_a_known_protocol_only(app, archived, stored):
    """A result row of an edited archive with a protocol UCM does not speak comes back without one."""
    from services.backup import manifest
    from services.backup_service import BackupService
    target = f'{_name()}.example.com'
    with app.app_context():
        db.session.add(DiscoveredCertificate(target=target, port=587, status='error', protocol=archived))
        db.session.commit()
        service = BackupService()
        blob = service.create_backup('Correct-Horse-Battery-9',
                                     include={n: n == 'discovered_certificates' for n in manifest.SECTIONS})
        DiscoveredCertificate.query.filter_by(target=target).delete()
        db.session.commit()
        try:
            results = service.restore_backup(blob, 'Correct-Horse-Battery-9', mode='merge')
            assert DiscoveredCertificate.query.filter_by(target=target).one().protocol == stored
            assert any(target in w for w in results.get('warnings', [])) == (archived == 'gopher')
        finally:
            DiscoveredCertificate.query.filter_by(target=target).delete()
            db.session.commit()


def test_a_full_restore_names_a_profile_with_an_unknown_protocol(app):
    """Through restore_backup, not the restorer alone: the warning reaches the result (#496)."""
    from services.backup import manifest
    from services.backup_service import BackupService
    name = _name()
    with app.app_context():
        db.session.add(ScanProfile(name=name, targets='["mx.example.com"]', ports='[25]', protocol='gopher'))
        db.session.commit()
        service = BackupService()
        blob = service.create_backup('Correct-Horse-Battery-9',
                                     include={n: n == 'scan_profiles' for n in manifest.SECTIONS})
        ScanProfile.query.filter_by(name=name).delete()
        db.session.commit()
        try:
            results = service.restore_backup(blob, 'Correct-Horse-Battery-9', mode='merge')
            assert ScanProfile.query.filter_by(name=name).one().protocol is None
            assert any(name in w for w in results.get('warnings', []))
        finally:
            ScanProfile.query.filter_by(name=name).delete()
            db.session.commit()


def test_a_recovered_orphan_run_ends_with_scan_complete(app, monkeypatch):
    """A page or retry chain waiting on a run lost to a restart is told it ended (#496)."""
    sent = []
    monkeypatch.setattr('websocket.emitters.on_discovery_scan_complete', lambda rid, summary: sent.append((rid, summary)))
    with app.app_context():
        run = ScanRun(status='running', triggered_by='manual')
        db.session.add(run)
        db.session.commit()
        assert DiscoverySchedulerTask.recover_stale_runs() >= 1
        assert (run.id, {'status': 'failed'}) in sent


def test_a_run_that_ends_during_the_recovery_is_not_announced_failed(app, monkeypatch):
    """Only the rows the recovery actually failed are announced (#496)."""
    from sqlalchemy import event, text
    sent = []
    monkeypatch.setattr('websocket.emitters.on_discovery_scan_complete', lambda rid, summary: sent.append((rid, summary)))
    with app.app_context():
        lost, alive = ScanRun(status='running', triggered_by='manual'), ScanRun(status='running', triggered_by='manual')
        db.session.add_all([lost, alive])
        db.session.commit()
        lost_id, alive_id, fired = lost.id, alive.id, []

        def finish_alive(state):
            if state.is_update and not fired:
                fired.append(1)
                state.session.execute(text(f"UPDATE {ScanRun.__tablename__} SET status = 'completed' WHERE id = :i"),
                                      {'i': alive_id})

        event.listen(db.session, 'do_orm_execute', finish_alive)
        try:
            DiscoverySchedulerTask.recover_stale_runs()
        finally:
            event.remove(db.session, 'do_orm_execute', finish_alive)
        assert db.session.get(ScanRun, alive_id).status == 'completed'
        assert (lost_id, {'status': 'failed'}) in sent
        assert (alive_id, {'status': 'failed'}) not in sent
