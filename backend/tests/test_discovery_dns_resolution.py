"""The reverse DNS resolution of the certificates found, as a background job (#461).

202 with its state at once, read back by GET; its scopes (all but errors, a profile, ids);
the bound on lookups in flight and the deadline of each; a name found replaces the stored one,
"no name" clears it, a time-out or a failure keeps it; 409 while one runs; admin:system; the
audit line names the scope.
"""
import socket
import threading
import time
import uuid

import dns.resolver
import pytest

from models import AuditLog, DiscoveredCertificate, ScanProfile, db
from services.discovery import reverse_dns
from services.jobs import runner, store
from tests.api_contract import assert_contract
from tests.job_dispatch_support import DeferredDispatch

pytestmark = pytest.mark.usefixtures('drop_new_users')
URL = '/api/v2/discovery/bulk-resolve-dns'


@pytest.fixture
def dispatch(app, monkeypatch):
    deferred = DeferredDispatch(app, monkeypatch)
    yield deferred
    deferred.conclude_leftovers()


class Resolver:
    """socket.gethostbyaddr by table: a name, an h_errno to raise, or 'hang' (until released)."""

    def __init__(self, table):
        self.table = table
        self.asked = []
        self.in_flight = 0
        self.most = 0
        self.lock = threading.Lock()
        self.release = threading.Event()
        self.delay = 0.0

    def __call__(self, address):
        with self.lock:
            self.asked.append(address)
            self.in_flight += 1
            self.most = max(self.most, self.in_flight)
        try:
            if self.delay:
                time.sleep(self.delay)
            answer = self.table.get(address, 2)  # an address of another test: no answer, kept
            if answer == 'hang':
                self.release.wait(20)
                raise socket.herror(2, 'Host name lookup failure')
            if isinstance(answer, int):
                raise socket.herror(answer, 'lookup failed')
            return answer, [], [address]
        finally:
            with self.lock:
                self.in_flight -= 1


class Ptr:
    """dns.resolver.resolve_address by table: a name, an exception class to raise, or a callable
    (address, lifetime); NXDOMAIN when not in the table. Records (address, lifetime) of each query."""

    def __init__(self):
        self.table = {}
        self.asked = []

    def __call__(self, address, lifetime=None, **kwargs):
        self.asked.append((address, lifetime))
        answer = self.table.get(address, dns.resolver.NXDOMAIN)
        if isinstance(answer, str):
            return [f'{answer}.']
        if isinstance(answer, type):
            raise answer()
        return answer(address, lifetime)


@pytest.fixture
def ptr(monkeypatch):
    """The direct PTR query that confirms a "no name" of the system resolver."""
    fake = Ptr()
    monkeypatch.setattr(dns.resolver, 'resolve_address', fake)
    return fake


@pytest.fixture
def resolver(monkeypatch, ptr):
    made = []

    def install(table):
        r = Resolver(table)
        monkeypatch.setattr(socket, 'gethostbyaddr', r)
        made.append(r)
        return r
    yield install
    for r in made:
        r.release.set()


@pytest.fixture
def found(app):
    """Two profiles. A: .1 on two ports, .2 named, .3 named, a .4 in error. B: .5 named."""
    net = f'198.18.{uuid.uuid4().int % 250}'
    with app.app_context():
        a = ScanProfile(name=f'dns-a-{uuid.uuid4().hex[:6]}', targets='["x"]')
        b = ScanProfile(name=f'dns-b-{uuid.uuid4().hex[:6]}', targets='["x"]')
        db.session.add_all([a, b])
        db.session.commit()

        def row(host, port, profile, name=None, status='unmanaged'):
            return DiscoveredCertificate(
                target=f'{net}.{host}', port=port, scan_profile_id=profile.id, status=status,
                dns_hostname=name, subject=f'CN={host}-{port}',
                fingerprint_sha256=None if status == 'error' else uuid.uuid4().hex * 2)
        rows = [row(1, 443, a), row(1, 8443, a, 'stale.example.test'), row(2, 443, a, 'gone.example.test'),
                row(3, 443, a, 'kept.example.test'), row(4, 443, a, 'err.example.test', status='error'),
                row(5, 443, b, 'b.example.test')]
        db.session.add_all(rows)
        db.session.commit()
        info = {'net': net, 'a': a.id, 'b': b.id, 'ids': {f'{r.target}:{r.port}': r.id for r in rows}}
    yield info
    with app.app_context():
        DiscoveredCertificate.query.filter(DiscoveredCertificate.id.in_(info['ids'].values())).delete(
            synchronize_session=False)
        ScanProfile.query.filter(ScanProfile.id.in_([info['a'], info['b']])).delete(synchronize_session=False)
        db.session.commit()


def _names(app, info):
    with app.app_context():
        rows = DiscoveredCertificate.query.filter(DiscoveredCertificate.id.in_(info['ids'].values())).all()
        out = {f'{r.target}:{r.port}': r.dns_hostname for r in rows}
        db.session.rollback()
    return out


def _run(app, client, dispatch, body=None):
    r = client.post(URL, json=body or {})
    assert r.status_code == 202, r.data
    job = r.get_json()['data']['job']
    assert r.headers['Location'].endswith(job['id'])
    assert job['kind'] == 'discovery_dns' and job['state'] in ('pending', 'running')
    assert runner.join_local(job['id'], 30)
    return job


def test_a_profile_is_resolved_in_the_background_and_read_back(app, auth_client, found, resolver, dispatch):
    n = found['net']
    r = resolver({f'{n}.1': 'one.example.test', f'{n}.2': 1, f'{n}.3': 2, f'{n}.5': 'five.example.test'})
    job = _run(app, auth_client, dispatch, {'profile_id': found['a']})
    names = _names(app, found)
    # Found: replaces (both ports of .1, one lookup); NXDOMAIN: clears; no answer: keeps
    assert names[f'{n}.1:443'] == 'one.example.test' and names[f'{n}.1:8443'] == 'one.example.test'
    assert names[f'{n}.2:443'] is None
    assert names[f'{n}.3:443'] == 'kept.example.test'
    # In error: out of scope; profile B: out of scope
    assert names[f'{n}.4:443'] == 'err.example.test' and names[f'{n}.5:443'] == 'b.example.test'
    assert sorted(r.asked) == [f'{n}.1', f'{n}.2', f'{n}.3']
    state = auth_client.get(URL).get_json()['data']['job']
    assert state['id'] == job['id'] and state['state'] == 'succeeded'
    assert state['progress'] == {'done': 4, 'total': 4}
    assert state['counts'] == {'updated': 3, 'cleared': 1, 'failed': 1}
    assert state['scope'] == f"profile {found['a']}"
    assert state['message'] == 'Updated 3 of 4 DNS hostnames'


def test_the_pages_mocks_answer_as_the_start_and_the_job(app, auth_client, found, resolver, dispatch):
    """contracts/api/discovery_bulk_resolve_dns.json is the 202 (no result, counters instead);
    contracts/api/system_jobs_discovery_dns.json the job the page follows to its result."""
    n = found['net']
    resolver({f'{n}.1': 'one.example.test', f'{n}.2': 1})
    r = auth_client.post(URL, json={'profile_id': found['a']})
    assert r.status_code == 202, r.data
    started = r.get_json()['data']
    assert 'result' not in started['job']
    assert_contract('discovery_bulk_resolve_dns', started)
    assert runner.join_local(started['job']['id'], 30)
    ended = auth_client.get(f"/api/v2/system/jobs/{started['job']['id']}")
    assert ended.status_code == 200, ended.data
    job = ended.get_json()['data']
    assert job['state'] == 'succeeded' and job['result']['data']['total'] == 4
    assert_contract('system_jobs_discovery_dns', job)


def test_no_data_clears_too_and_an_absent_name_stays_absent(app, auth_client, found, resolver, dispatch):
    n = found['net']
    resolver({f'{n}.1': 4, f'{n}.2': 4, f'{n}.3': 3})
    _run(app, auth_client, dispatch, {'profile_id': found['a']})
    names = _names(app, found)
    assert names[f'{n}.1:443'] is None and names[f'{n}.1:8443'] is None and names[f'{n}.2:443'] is None
    assert names[f'{n}.3:443'] == 'kept.example.test'
    counts = auth_client.get(URL).get_json()['data']['job']['counts']
    # .1:443 had no name: nothing to clear there
    assert counts == {'updated': 2, 'cleared': 2, 'failed': 1}


def test_every_found_certificate_but_those_in_error(app, auth_client, found, resolver, dispatch):
    n = found['net']
    r = resolver({f'{n}.5': 'five.example.test'})
    job = _run(app, auth_client, dispatch)
    assert f'{n}.4' not in r.asked
    assert {f'{n}.1', f'{n}.2', f'{n}.3', f'{n}.5'} <= set(r.asked)
    assert _names(app, found)[f'{n}.5:443'] == 'five.example.test'
    assert auth_client.get(URL).get_json()['data']['job']['scope'] == 'all' == job['scope']


def test_ids_resolve_those_certificates_whatever_their_state(app, auth_client, found, resolver, dispatch):
    n = found['net']
    r = resolver({f'{n}.4': 'four.example.test', f'{n}.5': 'five.example.test'})
    ids = [found['ids'][f'{n}.4:443']]
    _run(app, auth_client, dispatch, {'ids': ids})
    assert r.asked == [f'{n}.4']
    names = _names(app, found)
    assert names[f'{n}.4:443'] == 'four.example.test' and names[f'{n}.5:443'] == 'b.example.test'


def test_lookups_in_flight_never_pass_the_bound(app, auth_client, found, resolver, dispatch):
    n = found['net']
    with app.app_context():
        extra = [DiscoveredCertificate(target=f'{n}.{100 + i}', port=443, scan_profile_id=found['b'],
                                       status='unmanaged', fingerprint_sha256=uuid.uuid4().hex * 2)
                 for i in range(24)]
        db.session.add_all(extra)
        db.session.commit()
        found['ids'].update({f'{e.target}:443': e.id for e in extra})
    r = resolver({f'{n}.{100 + i}': f'h{i}.example.test' for i in range(24)})
    r.delay = 0.1
    _run(app, auth_client, dispatch, {'profile_id': found['b'], 'concurrency': 3})
    assert len(r.asked) == 25
    assert 2 <= r.most <= 3
    assert _names(app, found)[f'{n}.123:443'] == 'h23.example.test'


def test_a_lookup_past_its_deadline_keeps_the_name_and_does_not_hold_the_job(app, auth_client, found,
                                                                           resolver, dispatch):
    n = found['net']
    resolver({f'{n}.1': 'one.example.test', f'{n}.2': 'hang', f'{n}.3': 'hang'})
    started = time.monotonic()
    _run(app, auth_client, dispatch, {'profile_id': found['a'], 'timeout': 0.5})
    # Two hung lookups side by side: about one deadline, far from the resolver's 20 s
    assert time.monotonic() - started < 5
    names = _names(app, found)
    assert names[f'{n}.2:443'] == 'gone.example.test' and names[f'{n}.3:443'] == 'kept.example.test'
    assert names[f'{n}.1:443'] == 'one.example.test'
    assert auth_client.get(URL).get_json()['data']['job']['counts']['failed'] == 2


def test_a_second_request_while_one_runs_is_409_with_its_state(app, auth_client, found, resolver, dispatch):
    n = found['net']
    r = resolver({f'{n}.1': 'hang'})
    first = auth_client.post(URL, json={'profile_id': found['a'], 'timeout': 10})
    assert first.status_code == 202
    job_id = first.get_json()['data']['job']['id']
    dispatch.release()
    deadline = time.monotonic() + 10
    while f'{n}.1' not in r.asked and time.monotonic() < deadline:
        time.sleep(0.05)
    second = auth_client.post(URL, json={})
    assert second.status_code == 409, second.data
    held = second.get_json()['details']['job']
    assert held['id'] == job_id and held['state'] == 'running' and held['progress']['total'] == 4
    running = auth_client.get(URL).get_json()['data']['job']
    assert running['id'] == job_id and running['state'] == 'running'
    r.release.set()
    assert runner.join_local(job_id, 30)
    assert auth_client.get(URL).get_json()['data']['job']['state'] == 'succeeded'


def test_the_audit_line_names_the_scope_and_the_counts(app, auth_client, found, resolver, dispatch):
    n = found['net']
    resolver({f'{n}.1': 'one.example.test', f'{n}.2': 1, f'{n}.3': 2})
    job = _run(app, auth_client, dispatch, {'profile_id': found['a']})
    with app.app_context():
        line = AuditLog.query.filter_by(action='discovery_bulk_dns', resource_id=job['id']).one()
        assert line.resource_type == 'discovery' and line.success
        assert line.resource_name == f"profile {found['a']}"
        assert line.details == (f"Resolved 4 certificates (profile {found['a']}): "
                                "3 updated, 1 cleared, 1 unanswered")
        assert line.username == 'admin'
        db.session.rollback()


@pytest.mark.parametrize('body, code', [
    ({'profile_id': 'x'}, 400), ({'ids': []}, 400), ({'ids': ['1']}, 400), ({'ids': [1], 'profile_id': 1}, 400),
    ({'concurrency': 0}, 400), ({'concurrency': 33}, 400), ({'timeout': 0.1}, 400), ({'timeout': 11}, 400),
    ({'profile_id': 987654321}, 404), ({'ids': [987654321]}, 404),
])
def test_a_bad_request_starts_nothing(app, auth_client, body, code, dispatch):
    r = auth_client.post(URL, json=body)
    assert r.status_code == code, r.data
    assert not dispatch.noted
    with app.app_context():
        assert not store.active_jobs(db.session, 'discovery_dns')
        db.session.rollback()


def test_admin_system_only(app, viewer_client, dispatch):
    assert viewer_client.post(URL, json={}).status_code == 403
    assert viewer_client.get(URL).status_code == 403
    assert not dispatch.noted


def test_reverse_lookup_outcomes(monkeypatch, ptr):
    table = {'192.0.2.1': 'one.example.test', '192.0.2.2': 1, '192.0.2.3': 4, '192.0.2.4': 2,
             '192.0.2.5': 3, '192.0.2.6': '192.0.2.6'}

    def fake(address):
        answer = table[address]
        if isinstance(answer, int):
            raise socket.herror(answer, 'x')
        return answer, [], [address]
    monkeypatch.setattr(socket, 'gethostbyaddr', fake)
    slots = threading.BoundedSemaphore(2)
    look = lambda a: reverse_dns.reverse_lookup(a, timeout=1, slots=slots)  # noqa: E731
    assert look('192.0.2.1') == (reverse_dns.FOUND, 'one.example.test')
    assert look('192.0.2.2') == (reverse_dns.ABSENT, None)
    assert look('192.0.2.3') == (reverse_dns.ABSENT, None)
    assert look('192.0.2.4') == (reverse_dns.UNKNOWN, None)
    assert look('192.0.2.5') == (reverse_dns.UNKNOWN, None)
    assert look('192.0.2.6') == (reverse_dns.ABSENT, None)

    def gai(address):
        raise socket.gaierror(-2, 'Name or service not known')
    monkeypatch.setattr(socket, 'gethostbyaddr', gai)
    assert look('unresolvable.example.test') == (reverse_dns.UNKNOWN, None)


def test_a_lookup_given_up_on_still_holds_its_slot(monkeypatch):
    release = threading.Event()
    asked = []

    def hang(address):
        asked.append(address)
        release.wait(10)
        return 'late.example.test', [], [address]
    monkeypatch.setattr(socket, 'gethostbyaddr', hang)
    slots = threading.BoundedSemaphore(1)
    started = time.monotonic()
    assert reverse_dns.reverse_lookup('192.0.2.7', timeout=0.3, slots=slots) == (reverse_dns.UNKNOWN, None)
    # The first lookup still runs: the second waits for its slot no longer than its own deadline
    assert reverse_dns.reverse_lookup('192.0.2.8', timeout=0.3, slots=slots) == (reverse_dns.UNKNOWN, None)
    assert time.monotonic() - started < 2
    assert asked == ['192.0.2.7'], 'a second lookup ran beside the one given up on'
    release.set()
    deadline = time.monotonic() + 5
    while not slots.acquire(timeout=0.1):
        assert time.monotonic() < deadline
    slots.release()


def test_a_no_name_of_the_system_resolver_clears_only_when_the_dns_confirms_it(app, auth_client, found,
                                                                               resolver, ptr, dispatch):
    """herror 1 also comes of a DNS time-out behind another NSS module: the direct PTR query
    decides; NXDOMAIN or no PTR clears, a time-out or no server answering keeps."""
    n = found['net']
    resolver({f'{n}.1': 1, f'{n}.2': 1, f'{n}.3': 4, f'{n}.5': 1})
    ptr.table.update({f'{n}.1': dns.resolver.LifetimeTimeout, f'{n}.2': dns.resolver.NXDOMAIN,
                      f'{n}.3': dns.resolver.NoAnswer, f'{n}.5': dns.resolver.NoNameservers})
    ids = [found['ids'][k] for k in (f'{n}.1:8443', f'{n}.2:443', f'{n}.3:443', f'{n}.5:443')]
    _run(app, auth_client, dispatch, {'ids': ids, 'timeout': 2})
    names = _names(app, found)
    assert names[f'{n}.1:8443'] == 'stale.example.test'
    assert names[f'{n}.2:443'] is None and names[f'{n}.3:443'] is None
    assert names[f'{n}.5:443'] == 'b.example.test'
    assert sorted(a for a, _ in ptr.asked) == [f'{n}.1', f'{n}.2', f'{n}.3', f'{n}.5']
    assert all(0 < lifetime <= 2 for _, lifetime in ptr.asked)
    counts = auth_client.get(URL).get_json()['data']['job']['counts']
    assert counts == {'updated': 2, 'cleared': 2, 'failed': 2}


@pytest.mark.parametrize('error, outcome', [
    (dns.resolver.NXDOMAIN, reverse_dns.ABSENT), (dns.resolver.NoAnswer, reverse_dns.ABSENT),
    (dns.resolver.LifetimeTimeout, reverse_dns.UNKNOWN), (dns.resolver.NoNameservers, reverse_dns.UNKNOWN),
    (dns.resolver.NoResolverConfiguration, reverse_dns.UNKNOWN), (OSError, reverse_dns.UNKNOWN),
])
def test_the_dns_confirms_a_no_name_before_it_counts(monkeypatch, ptr, error, outcome):
    def no_name(address):
        raise socket.herror(1, 'Unknown host')
    monkeypatch.setattr(socket, 'gethostbyaddr', no_name)
    ptr.table['192.0.2.9'] = error
    slots = threading.BoundedSemaphore(1)
    assert reverse_dns.reverse_lookup('192.0.2.9', timeout=1, slots=slots) == (outcome, None)
    assert [a for a, _ in ptr.asked] == ['192.0.2.9']


def test_a_name_the_dns_has_but_the_system_did_not_find_is_taken(monkeypatch, ptr):
    def no_name(address):
        raise socket.herror(1, 'Unknown host')
    monkeypatch.setattr(socket, 'gethostbyaddr', no_name)
    ptr.table['192.0.2.13'] = 'ptr-only.example.test'
    look = reverse_dns.reverse_lookup('192.0.2.13', timeout=1, slots=threading.BoundedSemaphore(1))
    assert look == (reverse_dns.FOUND, 'ptr-only.example.test')


def test_a_name_found_needs_no_confirmation(monkeypatch, ptr):
    monkeypatch.setattr(socket, 'gethostbyaddr', lambda a: ('hosts-file.example.test', [], [a]))
    look = reverse_dns.reverse_lookup('192.0.2.10', timeout=1, slots=threading.BoundedSemaphore(1))
    assert look == (reverse_dns.FOUND, 'hosts-file.example.test')
    assert ptr.asked == []


def test_the_confirmation_keeps_the_deadline_and_the_slot(monkeypatch, ptr):
    release = threading.Event()

    def no_name(address):
        raise socket.herror(1, 'Unknown host')

    def slow(address, lifetime):
        release.wait(10)
        raise dns.resolver.NXDOMAIN()
    monkeypatch.setattr(socket, 'gethostbyaddr', no_name)
    ptr.table['192.0.2.11'] = slow
    slots = threading.BoundedSemaphore(1)
    started = time.monotonic()
    try:
        assert reverse_dns.reverse_lookup('192.0.2.11', timeout=0.4, slots=slots) == (reverse_dns.UNKNOWN, None)
        assert time.monotonic() - started < 2
        assert 0 < ptr.asked[0][1] <= 0.4
        # The confirmation runs in the lookup's own thread: its slot stays taken
        assert not slots.acquire(timeout=0.2)
    finally:
        release.set()
    deadline = time.monotonic() + 5
    while not slots.acquire(timeout=0.1):
        assert time.monotonic() < deadline
    slots.release()


def test_a_lookup_whose_thread_does_not_start_gives_its_slot_back(monkeypatch, ptr):
    def refuse(self):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(threading.Thread, 'start', refuse)
    slots = threading.BoundedSemaphore(1)
    with pytest.raises(RuntimeError):
        reverse_dns.reverse_lookup('192.0.2.12', timeout=0.5, slots=slots)
    assert slots.acquire(timeout=0.1), 'the slot of a lookup that never started was lost'
    slots.release()


def test_another_job_holding_the_slot_is_named_and_not_taken_for_a_resolution(app, auth_client, found,
                                                                             dispatch):
    from services import jobs
    with app.app_context():
        restore = store.create_job(db.session, kind='restore', slot=jobs.SLOT_RESTORE, exclusive=True,
                                   exclusive_slots=jobs.EXCLUSIVE_SLOTS, now=jobs._now())
    try:
        r = auth_client.post(URL, json={'profile_id': found['a']})
        assert r.status_code == 409, r.data
        body = r.get_json()
        assert body['details']['job']['id'] == restore and body['details']['job']['kind'] == 'restore'
        assert 'Another job is active (restore)' in (body.get('message') or body.get('detail') or '')
        assert 'reverse DNS' not in r.get_data(as_text=True)
        assert not dispatch.noted
    finally:
        with app.app_context():
            assert jobs.request_cancellation(restore) == 'cancelled'


def test_names_and_counters_show_while_the_job_runs(app, auth_client, found, resolver, dispatch, monkeypatch):
    """Names are written by batches, not once at the end, and the counters are readable meanwhile."""
    from services.jobs import discovery_dns
    n = found['net']
    r = resolver({f'{n}.1': 'one.example.test', f'{n}.2': 'hang', f'{n}.3': 'hang'})
    monkeypatch.setattr(discovery_dns, 'BATCH_ROWS', 1)
    monkeypatch.setattr(discovery_dns, 'BATCH_SECONDS', 60)
    counted = threading.Event()
    real_progress = runner.JobContext.progress

    # Told once the counters are committed: this suite's threads share one SQLite connection, and a
    # read of the test before that commit ends the job's transaction under it
    def progress(self, done=None, total=None, phase=None, counts=None):
        real_progress(self, done=done, total=total, phase=phase, counts=counts)
        if counts and counts.get('updated'):
            counted.set()
    monkeypatch.setattr(runner.JobContext, 'progress', progress)
    first = auth_client.post(URL, json={'profile_id': found['a'], 'concurrency': 2, 'timeout': 10})
    assert first.status_code == 202, first.data
    job_id = first.get_json()['data']['job']['id']
    dispatch.release()
    try:
        assert counted.wait(8), 'no progress with counters before the hung lookups end'
        names = _names(app, found)
        assert names[f'{n}.1:443'] == 'one.example.test' and names[f'{n}.1:8443'] == 'one.example.test'
        running = auth_client.get(URL).get_json()['data']['job']
        assert running['id'] == job_id and running['state'] == 'running'
        assert running['counts']['updated'] == 2
        # The job a page follows while it runs: progress, no result yet
        polled = auth_client.get(f'/api/v2/system/jobs/{job_id}').get_json()['data']
        assert polled['state'] == 'running' and polled['result'] is None
        assert_contract('system_jobs_discovery_dns_running', polled)
    finally:
        r.release.set()
    assert runner.join_local(job_id, 30)


@pytest.mark.parametrize('target, outcome', [
    ('x_y.example.test', reverse_dns.FOUND), ('x_y.<b>.example', reverse_dns.UNKNOWN),
    ('bad\\032name.example', reverse_dns.UNKNOWN), ('-lead.example.test', reverse_dns.UNKNOWN),
    (('a' * 64) + '.example.test', reverse_dns.UNKNOWN),
])
def test_a_ptr_target_the_system_would_refuse_is_not_stored(monkeypatch, ptr, target, outcome):
    def no_name(address):
        raise socket.herror(1, 'Unknown host')
    monkeypatch.setattr(socket, 'gethostbyaddr', no_name)
    ptr.table['192.0.2.14'] = target
    look = reverse_dns.reverse_lookup('192.0.2.14', timeout=1, slots=threading.BoundedSemaphore(1))
    assert look == ((outcome, target) if outcome == reverse_dns.FOUND else (outcome, None))


def test_a_host_name_target_is_confirmed_on_its_address(monkeypatch, ptr):
    def no_name(address):
        raise socket.herror(1, 'Unknown host')
    monkeypatch.setattr(socket, 'gethostbyaddr', no_name)
    monkeypatch.setattr(socket, 'getaddrinfo', lambda host, port, *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('192.0.2.20', 0))] if host == 'www.example.test' else [])
    look = reverse_dns.reverse_lookup('www.example.test', timeout=1, slots=threading.BoundedSemaphore(1))
    assert look == (reverse_dns.ABSENT, None)
    assert [a for a, _ in ptr.asked] == ['192.0.2.20']
