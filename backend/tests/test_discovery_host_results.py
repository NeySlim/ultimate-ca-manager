"""Every host of a scan has an outcome (#531): written while the scan runs, readable by page, outcome
and text, exported, kept for the last scans only, whatever ends the scan."""
import contextlib
import csv
import io
import json
import threading
import uuid
from datetime import datetime, timedelta

import pytest

from models import DiscoveredCertificate, DiscoveryHostResult, ScanProfile, ScanRun, db
from services.discovery import DiscoveryService, ledger
from tests.api_contract import assert_contract
from tests.test_restore_held_database import _on_sqlite, file_database

NOT_AFTER = '2031-01-01T00:00:00+00:00'


def cert(host, port, fingerprint, **more):
    return {'target': host, 'port': port, 'protocol': 'tls', 'subject': f'CN={host}', 'issuer': 'CN=Test CA',
            'serial_number': '1A', 'not_before': '2026-01-01T00:00:00+00:00', 'not_after': NOT_AFTER,
            'fingerprint_sha256': fingerprint, 'pem_certificate': None, 'san_dns_names': [],
            'san_ip_addresses': [], 'san_emails': [], 'san_uris': [], **more}


def failure(host, port, kind, text):
    return {'target': host, 'port': port, 'protocol': 'tls', 'error': text, 'error_type': kind}


@pytest.fixture
def events(monkeypatch):
    seen = []
    for name in ('scan_started', 'scan_progress', 'scan_complete', 'new_cert', 'cert_changed'):
        monkeypatch.setattr(f'websocket.emitters.on_discovery_{name}',
                            lambda *a, _name=name, **k: seen.append((_name, a)))
    return seen


@pytest.fixture
def tag(app, events):
    """A prefix for the hosts of one test; what the test stored is removed after it."""
    name = f'h{uuid.uuid4().hex[:8]}'
    yield name
    with app.app_context():
        db.session.rollback()
        runs = [r for (r,) in db.session.query(DiscoveryHostResult.run_id).filter(
            DiscoveryHostResult.target.like(f'{name}%')).distinct()]
        DiscoveryHostResult.query.filter(DiscoveryHostResult.run_id.in_(runs)).delete(synchronize_session=False)
        DiscoveredCertificate.query.filter(DiscoveredCertificate.target.like(f'{name}%')).delete(
            synchronize_session=False)
        ScanRun.query.filter(ScanRun.triggered_by_user == name).delete(synchronize_session=False)
        ScanProfile.query.filter(ScanProfile.name.like(f'{name}%')).delete(synchronize_session=False)
        db.session.commit()


def new_run(tag, total=1, profile_id=None):
    run = ScanRun(total_targets=total, triggered_by='manual', triggered_by_user=tag, scan_profile_id=profile_id)
    db.session.add(run)
    db.session.commit()
    return run.id


def scan(monkeypatch, tag, answers, profile_id=None, workers=4):
    """Runs a scan of the hosts of *answers* ({host: probe result or exception}); its run id."""
    def probe(self, host, port, timeout=None, resolve_dns=False, sni_hostname=None, protocol='auto'):
        answer = answers[(host, sni_hostname) if sni_hostname else host]
        if isinstance(answer, Exception):
            raise answer
        return {**answer, **({'sni_hostname': sni_hostname} if sni_hostname else {})}
    monkeypatch.setattr(DiscoveryService, 'probe_tls', probe)
    hosts = [h for h in answers if isinstance(h, str)]
    run_id = new_run(tag, len(hosts), profile_id)
    DiscoveryService()._do_scan(run_id, [(h, 443) for h in hosts], profile_id, timeout=1, max_workers=workers)
    return run_id


def rows_of(run_id):
    return {(r.target, r.sni_hostname): r for r in DiscoveryHostResult.query.filter_by(run_id=run_id)}


def test_every_host_has_its_outcome_and_the_run_its_counts(app, tag, events, monkeypatch):
    names = ('new', 'same', 'other', 'silent', 'closed', 'lost', 'cut', 'plain', 'sni', 'kept', 'odd', 'crash')
    h = {n: f'{tag}-{n}' for n in names}
    with app.app_context():
        for name in ('same', 'other'):
            db.session.add(DiscoveredCertificate(target=h[name], port=443, status='unmanaged',
                                                 fingerprint_sha256='AA' * 32, subject='CN=before'))
        db.session.commit()
        run_id = scan(monkeypatch, tag, {
            h['new']: cert(h['new'], 443, 'BB' * 32), h['same']: cert(h['same'], 443, 'AA' * 32),
            h['other']: cert(h['other'], 443, 'CC' * 32),
            h['silent']: failure(h['silent'], 443, 'timeout', 'Connection timed out'),
            h['closed']: failure(h['closed'], 443, 'refused', 'Connection refused'),
            h['lost']: failure(h['lost'], 443, 'dns', 'DNS resolution failed'),
            h['cut']: failure(h['cut'], 443, 'network', 'No route to host'),
            h['plain']: failure(h['plain'], 443, 'tls', 'WRONG_VERSION_NUMBER'),
            h['sni']: failure(h['sni'], 443, 'sni_rejected', 'server requires a name'),
            h['kept']: failure(h['kept'], 443, 'blocked', 'Target IP is in a restricted range'),
            h['odd']: failure(h['odd'], 443, 'protocol', 'unknown protocol'),
            h['crash']: RuntimeError('a defect of the probe'),
        })
        rows = rows_of(run_id)
        assert {n: rows[(h[n], '')].outcome for n in names} == {
            'new': 'found', 'same': 'unchanged', 'other': 'changed', 'silent': 'timeout', 'closed': 'refused',
            'lost': 'dns', 'cut': 'network', 'plain': 'tls', 'sni': 'tls', 'kept': 'blocked', 'odd': 'error',
            'crash': 'error'}
        assert rows[(h['plain'], '')].error == 'WRONG_VERSION_NUMBER'
        assert 'defect' not in rows[(h['crash'], '')].error, 'an internal error is logged, not shown'
        found = db.session.get(DiscoveredCertificate, rows[(h['new'], '')].discovered_certificate_id)
        assert found.target == h['new'] and rows[(h['silent'], '')].discovered_certificate_id is None
        run = db.session.get(ScanRun, run_id)
        assert run.outcomes == {'found': 1, 'unchanged': 1, 'changed': 1, 'timeout': 1, 'refused': 1, 'dns': 1,
                                'network': 1, 'tls': 2, 'blocked': 1, 'error': 2}
        assert (run.status, run.targets_scanned, run.certs_found, run.new_certs, run.changed_certs) == (
            'completed', 12, 3, 1, 1)
        # As before: one event for the new certificate, one for the changed one
        assert [(n, a[0]) for n, a in events if n in ('new_cert', 'cert_changed')] in (
            [('new_cert', h['new']), ('cert_changed', h['other'])],
            [('cert_changed', h['other']), ('new_cert', h['new'])])


def test_another_certificate_behind_the_same_address_has_a_row_of_its_own(app, tag, monkeypatch):
    address = '198.18.77.7'
    with app.app_context():
        DiscoveredCertificate.query.filter_by(target=address).delete()
        run_id = scan(monkeypatch, tag, {
            address: cert(address, 443, 'AB' * 32, san_dns_names=['a.example.test', 'b.example.test']),
            (address, 'a.example.test'): cert(address, 443, 'AB' * 32),
            (address, 'b.example.test'): cert(address, 443, 'CD' * 32)})
        assert {k: r.outcome for k, r in rows_of(run_id).items()} == {
            (address, ''): 'found', (address, 'b.example.test'): 'found'}
        run = db.session.get(ScanRun, run_id)
        assert (run.targets_scanned, run.total_targets) == (3, 3)
        DiscoveryHostResult.query.filter_by(run_id=run_id).delete()
        DiscoveredCertificate.query.filter_by(target=address).delete()
        db.session.commit()


@pytest.fixture
def two_connections(app, tmp_path):
    """The scan's thread and the test each on a connection, as in the product: on the tests' only one in
    memory, a rollback of the test undid what the thread was writing."""
    with file_database(app, str(tmp_path / 'scan.db')) if _on_sqlite(app) else contextlib.nullcontext():
        yield


def _held_scan(app, tag, monkeypatch, hosts, fail=None):
    """A scan in a thread whose last host waits for ``release``: (run id, thread, release)."""
    release = threading.Event()

    def probe(self, host, port, *a, **k):
        if host == hosts[-1]:
            release.wait(20)
            if fail:
                raise fail
        return cert(host, port, uuid.uuid4().hex.upper() * 2)
    monkeypatch.setattr(DiscoveryService, 'probe_tls', probe)
    monkeypatch.setattr(ledger, 'FLUSH_SECONDS', 0.1)
    run_id = new_run(tag, len(hosts))
    service = DiscoveryService()
    from services.discovery.helpers import _scan_semaphore
    _scan_semaphore.acquire()
    thread = threading.Thread(target=service._execute_scan,
                              args=(run_id, [(h, 443) for h in hosts], None, app, 1, 4))
    thread.start()
    return run_id, thread, release


def _until(condition):
    import time
    for _ in range(100):
        db.session.rollback()
        if condition():
            return True
        time.sleep(0.05)
    return False


def test_the_hosts_done_are_read_while_the_scan_runs(app, auth_client, two_connections, tag, monkeypatch):
    hosts = [f'{tag}-{n}' for n in range(5)]
    with app.app_context():
        run_id, thread, release = _held_scan(app, tag, monkeypatch, hosts)
        try:
            assert _until(lambda: DiscoveryHostResult.query.filter_by(run_id=run_id).count() == 4)
            run = auth_client.get(f'/api/v2/discovery/runs/{run_id}').get_json()['data']
            assert (run['status'], run['targets_scanned'], run['outcomes']) == ('running', 4, {'found': 4})
            data = auth_client.get(f'/api/v2/discovery/runs/{run_id}/hosts').get_json()['data']
            assert data['total'] == 4 and data['items'][0]['certificate']['id']
            # Nothing is held while the last host is waited for: another writer is served at once
            db.session.add(DiscoveredCertificate(target=f'{tag}-writer', port=1, status='unmanaged'))
            db.session.commit()
        finally:
            release.set()
            thread.join(20)
        db.session.rollback()
        assert db.session.get(ScanRun, run_id).outcomes == {'found': 5}


def test_a_scan_cut_short_keeps_what_it_handled(app, auth_client, two_connections, tag, monkeypatch):
    """The process dies: the recovery marks the run failed, its hosts and certificates stay."""
    from services.discovery_scheduler_task import DiscoverySchedulerTask
    hosts = [f'{tag}-{n}' for n in range(3)]
    with app.app_context():
        run_id, thread, release = _held_scan(app, tag, monkeypatch, hosts)
        try:
            assert _until(lambda: DiscoveryHostResult.query.filter_by(run_id=run_id).count() == 2)
            DiscoverySchedulerTask.recover_stale_runs()
            run = auth_client.get(f'/api/v2/discovery/runs/{run_id}').get_json()['data']
            assert (run['status'], run['targets_scanned'], run['outcomes']) == ('failed', 2, {'found': 2})
            assert auth_client.get(f'/api/v2/discovery/runs/{run_id}/hosts').get_json()['data']['total'] == 2
            assert DiscoveredCertificate.query.filter(DiscoveredCertificate.target.like(f'{tag}%')).count() == 2
        finally:
            release.set()
            thread.join(20)
        db.session.rollback()


def test_two_scans_of_the_same_new_host_both_end(app, tag, monkeypatch):
    """The second to write finds the row the first inserted meanwhile (unique endpoint)."""
    host = f'{tag}-both'
    with app.app_context():
        write, first = ledger.RunLedger._write, []

        def race(self, batch, run_values):
            if batch and not first:
                first.append(True)
                other = new_run(tag)
                DiscoveryService()._do_scan(other, [(host, 443)], None, timeout=1, max_workers=1)
                existing = ledger.RunLedger._known
                monkeypatch.setattr(ledger.RunLedger, '_known', lambda s, b: {})  # read before the other's commit
                try:
                    return write(self, batch, run_values)
                finally:
                    monkeypatch.setattr(ledger.RunLedger, '_known', existing)
            return write(self, batch, run_values)
        monkeypatch.setattr(ledger.RunLedger, '_write', race)
        run_id = scan(monkeypatch, tag, {host: cert(host, 443, 'EE' * 32)})
        assert db.session.get(ScanRun, run_id).status == 'completed'
        assert DiscoveredCertificate.query.filter_by(target=host).count() == 1
        assert rows_of(run_id)[(host, '')].outcome == 'unchanged'


def test_a_scan_whose_profile_is_deleted_meanwhile_ends(app, tag, monkeypatch):
    host = f'{tag}-a'
    with app.app_context():
        profile = ScanProfile(name=f'{tag}-p', targets='[]')
        db.session.add(profile)
        db.session.commit()
        run_id = new_run(tag, profile_id=profile.id)
        monkeypatch.setattr(DiscoveryService, 'probe_tls', lambda self, h, p, *a, **k: cert(h, p, 'AD' * 32))
        monkeypatch.setattr('websocket.emitters.on_discovery_scan_started',
                            lambda *a: DiscoveryService().delete_profile(profile_id))
        profile_id = profile.id
        DiscoveryService()._do_scan(run_id, [(host, 443)], profile_id, timeout=1, max_workers=1)
        assert db.session.get(ScanRun, run_id).status == 'completed'
        assert DiscoveredCertificate.query.filter_by(target=host).one().scan_profile_id is None


@pytest.fixture
def listed(app, tag, monkeypatch):
    with app.app_context():
        answers = {f'{tag}-c{n}': cert(f'{tag}-c{n}', 443, f'{n:064X}') for n in range(3)}
        answers.update({f'{tag}-t{n}': failure(f'{tag}-t{n}', 443, 'timeout', 'Connection timed out')
                        for n in range(4)})
        answers[f'{tag}-x'] = failure(f'{tag}-x', 443, 'tls', '=HYPERLINK("http://x")')
        return scan(monkeypatch, tag, answers)


def test_the_list_is_paged_and_filtered(auth_client, listed, tag):
    url = f'/api/v2/discovery/runs/{listed}/hosts'

    def get(query=''):
        r = auth_client.get(f'{url}{query}')
        assert r.status_code == 200, r.data
        return r.get_json()['data']
    assert get()['total'] == 8
    assert_contract('discovery_run_hosts', get('?sort_by=target'))
    assert_contract('discovery_run', auth_client.get(f'/api/v2/discovery/runs/{listed}').get_json()['data'])
    pages = [get(f'?page={n}&per_page=3')['items'] for n in (1, 2, 3)]
    assert [len(p) for p in pages] == [3, 3, 2]
    assert len({row['id'] for page in pages for row in page}) == 8
    assert get('?outcome=timeout')['total'] == 4
    assert get('?outcome=timeout&outcome=tls')['total'] == 5
    assert [i['target'] for i in get('?search=-c1')['items']] == [f'{tag}-c1']
    assert get('?search=hyperlink')['total'] == 1
    assert get('?search=100%25')['total'] == 0
    order = [i['target'] for i in get('?sort_by=target&sort_order=desc&per_page=50')['items']]
    assert order == sorted(order, reverse=True)
    assert [i['outcome'] for i in get('?sort_by=outcome')['items']] == ['found'] * 3 + ['tls'] + ['timeout'] * 4
    item = get('?search=-c1')['items'][0]
    assert item['outcome'] == 'found' and item['certificate']['subject'] == f'CN={tag}-c1'
    assert item['certificate']['not_after'].startswith('2031-01-01')
    assert auth_client.get(f'{url}?outcome=gone').status_code == 400
    assert auth_client.get(f'{url}?sort_by=color').status_code == 400
    assert auth_client.get('/api/v2/discovery/runs/99999999/hosts').status_code == 404


def test_the_export_holds_what_the_list_holds(auth_client, listed, tag, monkeypatch):
    monkeypatch.setattr('services.discovery.query.EXPORT_PAGE', 3)
    url = f'/api/v2/discovery/runs/{listed}/hosts/export'
    r = auth_client.get(f'{url}?format=json')
    assert len(json.loads(r.data)) == 8 and 'attachment' in r.headers['Content-Disposition']
    r = auth_client.get(f'{url}?format=csv&outcome=tls')
    rows = list(csv.DictReader(io.StringIO(r.get_data(as_text=True))))
    assert [row['target'] for row in rows] == [f'{tag}-x']
    assert rows[0]['error'].startswith("'="), 'a cell that opens with = is no formula'
    assert len(list(csv.DictReader(io.StringIO(auth_client.get(url).get_data(as_text=True))))) == 8
    assert auth_client.get(f'{url}?format=xml').status_code == 400


def test_reading_needs_read_certificates_only(viewer_client, listed):
    for path in ('', '/export'):
        assert viewer_client.get(f'/api/v2/discovery/runs/{listed}/hosts{path}').status_code == 200


def test_the_last_scans_keep_their_hosts_the_others_their_counts(app, auth_client, tag, monkeypatch):
    monkeypatch.setattr(ledger, 'KEPT_AD_HOC_RUNS', 2)
    host = f'{tag}-a'
    with app.app_context():
        profile = ScanProfile(name=f'{tag}-p', targets='[]')
        db.session.add(profile)
        db.session.commit()
        answers = {host: failure(host, 443, 'timeout', 'Connection timed out')}
        of_profile = [scan(monkeypatch, tag, answers, profile.id) for _ in range(3)]
        ad_hoc = [scan(monkeypatch, tag, answers) for _ in range(4)]
        kept = {r for r in of_profile + ad_hoc if DiscoveryHostResult.query.filter_by(run_id=r).count()}
        assert kept == {of_profile[-1], *ad_hoc[-2:]}
        gone = auth_client.get(f'/api/v2/discovery/runs/{ad_hoc[0]}').get_json()['data']
        assert gone['outcomes'] == {'timeout': 1} and gone['hosts_kept'] is False
        assert auth_client.get(f'/api/v2/discovery/runs/{ad_hoc[-1]}').get_json()['data']['hosts_kept'] is True


def test_a_running_scan_and_the_last_ended_one_both_keep_their_hosts(app, tag, monkeypatch):
    host = f'{tag}-a'
    with app.app_context():
        profile = ScanProfile(name=f'{tag}-p', targets='[]')
        db.session.add(profile)
        db.session.commit()
        ended = scan(monkeypatch, tag, {host: failure(host, 443, 'timeout', 'x')}, profile.id)
        running = new_run(tag, profile_id=profile.id)
        db.session.add(DiscoveryHostResult(run_id=running, target=host, port=443, outcome='refused'))
        db.session.commit()
        ledger.prune_host_results()
        assert {r for r in (ended, running) if DiscoveryHostResult.query.filter_by(run_id=r).count()} == {
            ended, running}


def test_deleting_a_certificate_leaves_the_host_without_its_link(app, auth_client, tag, monkeypatch):
    host = f'{tag}-a'
    with app.app_context():
        run_id = scan(monkeypatch, tag, {host: cert(host, 443, 'EF' * 32)})
        found = rows_of(run_id)[(host, '')].discovered_certificate_id
        assert auth_client.delete(f'/api/v2/discovery/{found}').status_code == 204
        db.session.rollback()
        assert rows_of(run_id)[(host, '')].discovered_certificate_id is None
        item = auth_client.get(f'/api/v2/discovery/runs/{run_id}/hosts').get_json()['data']['items'][0]
        assert item['certificate'] is None and item['outcome'] == 'found'


def test_purging_the_certificates_of_a_profile_unlinks_theirs_only(app, auth_client, tag, monkeypatch):
    with app.app_context():
        profile = ScanProfile(name=f'{tag}-p', targets='[]')
        db.session.add(profile)
        db.session.commit()
        profile_id, gone, kept = profile.id, f'{tag}-a', f'{tag}-b'
        of_profile = scan(monkeypatch, tag, {gone: cert(gone, 443, 'E1' * 32)}, profile_id)
        ad_hoc = scan(monkeypatch, tag, {kept: cert(kept, 443, 'E2' * 32)})
        assert auth_client.delete(f'/api/v2/discovery?profile_id={profile_id}').status_code == 200
        db.session.rollback()
        assert rows_of(of_profile)[(gone, '')].discovered_certificate_id is None
        assert rows_of(ad_hoc)[(kept, '')].discovered_certificate_id is not None


def test_a_run_from_before_says_it_kept_no_host(app, auth_client, tag):
    with app.app_context():
        run_id = new_run(tag)
        ScanRun.query.filter_by(id=run_id).update({'status': 'completed'})
        db.session.commit()
        run = auth_client.get(f'/api/v2/discovery/runs/{run_id}').get_json()['data']
        assert run['outcomes'] is None and run['hosts_kept'] is False
        ScanRun.query.filter_by(id=run_id).update({'outcome_counts': 'not json'})
        db.session.commit()
        assert auth_client.get(f'/api/v2/discovery/runs/{run_id}').get_json()['data']['outcomes'] is None


def test_the_dates_of_the_scan_are_those_of_before(app, tag, monkeypatch):
    """last_seen is the start of the scan, whenever the host was reached."""
    host = f'{tag}-a'
    with app.app_context():
        before = datetime(2026, 1, 1)
        db.session.add(DiscoveredCertificate(target=host, port=443, status='unmanaged',
                                             fingerprint_sha256='AA' * 32, first_seen=before, last_seen=before))
        db.session.commit()
        scan(monkeypatch, tag, {host: cert(host, 443, 'BB' * 32)})
        row = DiscoveredCertificate.query.filter_by(target=host).one()
        assert row.first_seen == before and row.previous_fingerprint == 'AA' * 32
        assert row.last_seen == row.last_changed_at > before + timedelta(days=1)


def test_what_a_server_sends_never_fails_the_scan(app, auth_client, tag, monkeypatch):
    """Longer than any column, a NUL, half a character: stored, or an error of that host alone."""
    odd = {'subject': 'CN=a\x00b' + 'x' * 9000, 'issuer': 'CN=\udce9', 'serial_number': 'F' * 120,
           'tls_version': 'TLSv1.3' * 40, 'cipher': 'C' * 300, 'san_dns_names': ['n\x00' * 900, '\udcff'],
           'san_ip_addresses': ['1' * 500], 'san_emails': ['e\x00'], 'san_uris': ['u' * 5000],
           'dns_hostname': 'p\x00' + 'd' * 2000}
    host, plain, banner, long = (f'{tag}-{n}' for n in ('odd', 'plain', 'banner', 'l' * 1500))
    with app.app_context():
        run_id = scan(monkeypatch, tag, {
            host: cert(host, 443, 'AA' * 32, **odd), plain: cert(plain, 443, 'BB' * 32),
            banner: failure(banner, 443, 'starttls', '500 go\x00away \udce9'),
            long: failure(long, 443, 'dns', 'x' * 9000)})
        run = db.session.get(ScanRun, run_id)
        assert (run.status, run.targets_scanned, run.certs_found, run.errors) == ('completed', 4, 2, 2)
        assert run.outcomes == {'found': 2, 'tls': 1, 'dns': 1}
        row = DiscoveredCertificate.query.filter_by(target=host).one()
        assert row.serial_number == 'F' * 120 and '\x00' not in row.subject
        assert auth_client.get(f'/api/v2/discovery/{row.id}').status_code == 200
        hosts = auth_client.get(f'/api/v2/discovery/runs/{run_id}/hosts').get_json()['data']
        assert hosts['total'] == 4


@pytest.mark.parametrize('refusal', ['value', 'database'])
def test_a_host_the_database_refuses_is_an_error_alone(app, tag, monkeypatch, refusal):
    """Whatever it is that the columns do not take: the others of its batch are written, each once."""
    good = [f'{tag}-{n}' for n in range(4)]
    bad = f'{tag}-bad'
    monkeypatch.setattr(ledger, 'FLUSH_SECONDS', 60)
    with app.app_context():
        if refusal == 'value':
            wrong = {'subject': object()}
        elif db.engine.dialect.name == 'postgresql':
            wrong = {'fingerprint_sha256': 'AB' * 80}  # VARCHAR(64)
        else:
            wrong = {'subject': 2 ** 70}  # no SQLite integer
        answers = {h: cert(h, 443, f'{n:02d}' * 32) for n, h in enumerate(good)}
        answers[bad] = {**cert(bad, 443, 'AB' * 32), **wrong}
        run_id = scan(monkeypatch, tag, answers)
        run = db.session.get(ScanRun, run_id)
        assert run.outcomes == {'found': 4, 'error': 1}
        assert (run.status, run.targets_scanned, run.certs_found, run.new_certs, run.errors) == (
            'completed', 5, 4, 4, 1)
        rows = rows_of(run_id)
        assert len(rows) == 5 and DiscoveryHostResult.query.filter_by(run_id=run_id).count() == 5
        assert rows[(bad, '')].outcome == 'error' and 'object' not in rows[(bad, '')].error


def test_a_run_that_failed_before_its_first_host_says_so(app, auth_client, tag):
    with app.app_context():
        for counts, recorded in (('{}', False), ('{"timeout": 3}', True), (None, None)):
            run_id = new_run(tag)
            ScanRun.query.filter_by(id=run_id).update({'status': 'failed', 'outcome_counts': counts})
            db.session.commit()
            shown = auth_client.get(f'/api/v2/discovery/runs/{run_id}').get_json()['data']
            assert shown['hosts_kept'] is False
            assert (None if shown['outcomes'] is None else bool(shown['outcomes'])) is recorded


def test_the_list_holds_what_the_counters_add_up_to(app, auth_client, tag):
    """'total' leaves the errors out and the list shows them: the page adds the two."""
    with app.app_context():
        profile = ScanProfile(name=f'{tag}-p')
        db.session.add(profile)
        db.session.flush()
        for n, status in enumerate(('managed', 'unmanaged', 'unmanaged', 'error')):
            db.session.add(DiscoveredCertificate(target=f'{tag}-{n}', port=443, status=status,
                                                 scan_profile_id=profile.id if n else None))
        db.session.commit()
        for query in ('', f'?profile_id={profile.id}'):
            stats = auth_client.get(f'/api/v2/discovery/stats{query}').get_json()['data']
            listed = auth_client.get(f'/api/v2/discovery{query}').get_json()['data']['total']
            assert listed == stats['total'] + stats['errors']
            assert stats['total'] == stats['managed'] + stats['unmanaged']
        assert (listed, stats['errors']) == (3, 1)
