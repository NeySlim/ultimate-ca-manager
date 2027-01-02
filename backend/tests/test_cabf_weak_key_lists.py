"""The Debian weak key lists of the CA/Browser Forum mode (#483): fetched, never shipped.

They are put in the data directory when a CA enters the mode: downloaded at a pinned commit, or
read from files the administrator dropped, checked against pinned SHA-256 values and converted.
No test reaches the network: a fake transport serves synthetic lists, except the opt-in test at
the end (UCM_TEST_NETWORK=1), which downloads the real files and checks their fingerprints.
"""
import hashlib
import json
import os
import random
import re
import secrets
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from models import CA, db
from services.cabf import weak_key_lists, weak_keys
from tests import cabf_weak_key_lists_support as lists_support
from tests.test_cabf_mode import _mode_ca, _problem, _sub, protocol_base_url, signatures  # noqa: F401 - fixtures

JSON = 'application/json'
UNAVAILABLE = 'cabf.weak_key_list_unavailable'
MEASURED = {  # SHA-256 of the files at the pinned commit, measured when the commit was pinned
    'rsa-2048': 'f034520b265645397a81e068434655758680ac540876c0905555afff64c15c33',
    'rsa-3072': '6406dc95ee84ea5eb6470ad98e50e6af530e75d6145f523a13794787defb98ea',
    'rsa-4096': '12c135281a583e51630a7bafd92beb9fcb74a1fc9eedd6f06cabb9815ed6cae2',
    'rsa-8192': '45ee3fcfb2dc0660a6bfaa9974e135186404c237d8d07416a184f5d4f25b0825',
    'secp256r1': '88b7fbe141277cf574e91535676d19111819a01e0ffae12fcbbdee3fac29c752',
    'secp384r1': '7fb43df053fec7c572c32fdb65c830fd438faa67f0a44a9b80ef94b32ac1a09b',
    'secp521r1': '718cdd86993bcaabbe6ed67d0d9e4683fbd6b5c04fc8a7e7d1eca9c3156c6c47',
}
ENTRIES = 294912  # keys per real list


class _Response:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f'{self.status_code} Not Found')

    def iter_content(self, chunk_size=1):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i:i + chunk_size]


class Transport:
    """Serves the files it holds by name; ``down`` cuts the network."""

    def __init__(self):
        self.files, self.requested, self.down = {}, [], False

    def get(self, url, **kwargs):
        self.requested.append(url)
        self.kwargs = kwargs
        if self.down:
            raise requests.ConnectionError('Network is unreachable')
        body = self.files.get(url.rsplit('/', 1)[1])
        return _Response(404, b'') if body is None else _Response(200, body)

    def files_requested(self):
        return [url.rsplit('/', 1)[1] for url in self.requested]


@pytest.fixture
def lists_dir(tmp_path, monkeypatch):
    """A data directory that has no lists yet."""
    directory = tmp_path / 'data' / 'cabf' / 'debian_weak_keys'
    lists_support.use(monkeypatch, directory)
    return directory


@pytest.fixture
def transport(monkeypatch):
    fake = Transport()
    monkeypatch.setattr(weak_key_lists, 'requests',
                        SimpleNamespace(get=fake.get, RequestException=requests.RequestException))
    return fake


def _csv(values, extra=200):
    hashes = [lists_support.digest(v).hex() for v in values]
    hashes += [hashlib.sha256(secrets.token_bytes(16)).hexdigest() for _ in range(extra)]
    random.shuffle(hashes)
    return ''.join(f'{h}\n' for h in hashes).encode()


@pytest.fixture
def sources(transport, monkeypatch):
    """Synthetic source files, pinned in place of the real ones: one generated RSA-2048 key and
    one P-256 key are listed."""
    listed_rsa = rsa.generate_private_key(65537, 2048).public_key().public_numbers().n
    listed_ec = ec.generate_private_key(ec.SECP256R1()).public_key().public_numbers().x
    pinned = {}
    for name, (file, _sha) in weak_key_lists.SOURCES.items():
        body = _csv({'rsa-2048': [listed_rsa], 'secp256r1': [listed_ec]}.get(name, []))
        transport.files[file] = body
        pinned[name] = (file, hashlib.sha256(body).hexdigest())
    monkeypatch.setattr(weak_key_lists, 'SOURCES', pinned)
    return SimpleNamespace(rsa=listed_rsa, ec=listed_ec, files=dict(transport.files))


def _codes(violations):
    return {v.code for v in violations}


def _sound_rsa():
    return rsa.generate_private_key(65537, 2048).public_key().public_numbers().n


# ---- where and from what ------------------------------------------------------------------------

def test_the_lists_live_in_the_data_directory_not_in_the_code():
    from config.settings import DATA_DIR
    assert lists_support.REAL_DIRECTORY() == Path(DATA_DIR) / 'cabf' / 'debian_weak_keys'
    assert not (Path(weak_keys.__file__).parent / 'debian_weak_keys').exists()


def test_the_sources_are_pinned_to_a_commit_and_a_fingerprint():
    assert re.fullmatch('[0-9a-f]{40}', weak_key_lists.SOURCE_COMMIT)
    assert {name: sha for name, (_file, sha) in weak_key_lists.SOURCES.items()} == MEASURED
    for _name, (file, _sha) in weak_key_lists.SOURCES.items():
        assert weak_key_lists.source_url(file) == ('https://raw.githubusercontent.com/CVE-2008-0166/dwk_blocklists/'
                                                   f'{weak_key_lists.SOURCE_COMMIT}/{file}')


# ---- the download -------------------------------------------------------------------------------

def test_a_download_is_checked_converted_and_read(transport, sources, lists_dir):
    weak_key_lists.ensure_lists()
    assert weak_key_lists.present()
    assert transport.requested == [weak_key_lists.source_url(f) for f, _ in weak_key_lists.SOURCES.values()]
    assert transport.kwargs.get('timeout'), 'a download without a timeout can hang an activation'
    for name, (file, _sha) in weak_key_lists.SOURCES.items():
        data = (lists_dir / f'{name}.bin').read_bytes()
        entries = [data[i:i + 8] for i in range(0, len(data), 8)]
        expected = sorted({bytes.fromhex(line)[:8] for line in sources.files[file].decode().split()})
        assert entries == expected
    assert sorted(p.name for p in lists_dir.iterdir() if p.suffix == '.csv') == []  # the download is not kept
    assert _codes(weak_keys.rsa_violations(sources.rsa, 65537)) == {'cabf.key_debian_weak'}
    assert _codes(weak_keys.ec_violations(sources.ec, 'secp256r1')) == {'cabf.key_debian_weak'}
    assert weak_keys.rsa_violations(_sound_rsa(), 65537) == []


def test_lists_in_place_are_not_downloaded_again(transport, sources, lists_dir):
    weak_key_lists.ensure_lists()
    weak_key_lists.ensure_lists()
    for _ in range(3):
        weak_keys.rsa_violations(_sound_rsa(), 65537)
    assert len(transport.requested) == len(weak_key_lists.SOURCES)


def test_lists_converted_from_other_sources_are_replaced(transport, sources, lists_dir):
    """A list converted from another commit than the pinned one is fetched again."""
    lists_support.write_lists(lists_dir)
    weak_key_lists._write_manifest(lists_dir, MEASURED)  # converted from the real files, not these
    assert not weak_key_lists.present()
    weak_key_lists.ensure_lists()
    assert len(transport.requested) == len(weak_key_lists.SOURCES) and weak_key_lists.present()
    assert _codes(weak_keys.rsa_violations(sources.rsa, 65537)) == {'cabf.key_debian_weak'}


def test_an_oversized_download_is_cut_and_installs_nothing(transport, sources, lists_dir, monkeypatch):
    monkeypatch.setattr(weak_key_lists, 'MAX_SOURCE_BYTES', 1024)
    with pytest.raises(weak_key_lists.ListsUnavailable) as caught:
        weak_key_lists.ensure_lists()
    assert 'larger than 1024 bytes' in str(caught.value)
    assert not (lists_dir / 'rsa-2048.bin').exists()


def test_a_wrong_fingerprint_installs_nothing_of_that_file(transport, sources, lists_dir):
    transport.files['sha256_modulus_4096.csv'] += b'00' * 32 + b'\n'
    with pytest.raises(weak_key_lists.ListsUnavailable) as caught:
        weak_key_lists.ensure_lists()
    message = str(caught.value)
    assert weak_key_lists.source_url('sha256_modulus_4096.csv') in message and 'SHA-256' in message
    assert str(lists_dir) in message
    assert not weak_key_lists.present() and not (lists_dir / 'rsa-4096.bin').exists()


def test_a_failed_download_resumes_where_it_stopped(transport, sources, lists_dir):
    good = transport.files['sha256_xcoord_secp256r1.csv']
    transport.files['sha256_xcoord_secp256r1.csv'] = b'0' * 64 + b'\n'
    with pytest.raises(weak_key_lists.ListsUnavailable):
        weak_key_lists.ensure_lists()
    transport.files['sha256_xcoord_secp256r1.csv'] = good
    transport.requested.clear()
    weak_key_lists.ensure_lists()
    assert transport.files_requested() == ['sha256_xcoord_secp256r1.csv', 'sha256_xcoord_secp384r1.csv',
                                           'sha256_xcoord_secp521r1.csv']
    assert weak_key_lists.present()


def test_without_network_the_refusal_says_what_to_do(transport, sources, lists_dir):
    transport.down = True
    with pytest.raises(weak_key_lists.ListsUnavailable) as caught:
        weak_key_lists.ensure_lists()
    message = str(caught.value)
    assert 'Network is unreachable' in message and 'HTTPS_PROXY' in message
    assert str(lists_dir) in message and weak_key_lists.SOURCE_COMMIT in message
    assert not weak_key_lists.present()


def test_one_process_at_a_time_fetches(transport, sources, lists_dir, monkeypatch):
    """Another process filling the directory holds its lock: this one waits, then gives up."""
    import threading
    from utils.process_lock import process_lock
    monkeypatch.setattr(weak_key_lists, 'LOCK_WAIT', 0.2)
    lists_dir.mkdir(parents=True)
    held, release = threading.Event(), threading.Event()

    def other():
        with process_lock(lists_dir / '.lock'):
            held.set()
            release.wait(10)
    thread = threading.Thread(target=other)
    thread.start()
    try:
        assert held.wait(10)
        with pytest.raises(weak_key_lists.ListsUnavailable) as caught:
            weak_key_lists.ensure_lists()
    finally:
        release.set()
        thread.join()
    assert 'in progress' in str(caught.value) and transport.requested == []


# ---- offline ------------------------------------------------------------------------------------

def test_files_dropped_offline_are_checked_and_converted_without_network(transport, sources, lists_dir):
    transport.down = True
    lists_dir.mkdir(parents=True)
    for file, body in sources.files.items():
        (lists_dir / file).write_bytes(body)
    weak_key_lists.ensure_lists()
    assert weak_key_lists.present() and transport.requested == []
    assert _codes(weak_keys.ec_violations(sources.ec, 'secp256r1')) == {'cabf.key_debian_weak'}


def test_a_dropped_file_with_another_fingerprint_is_refused_not_replaced(transport, sources, lists_dir):
    lists_dir.mkdir(parents=True)
    for file, body in sources.files.items():
        (lists_dir / file).write_bytes(body)
    (lists_dir / 'sha256_modulus_3072.csv').write_bytes(b'f' * 64 + b'\n')
    with pytest.raises(weak_key_lists.ListsUnavailable) as caught:
        weak_key_lists.ensure_lists()
    assert str(lists_dir / 'sha256_modulus_3072.csv') in str(caught.value)
    assert transport.requested == [] and not weak_key_lists.present()


# ---- at a signature (a node without the lists, a restore) ---------------------------------------

def test_a_node_without_the_lists_downloads_them_at_its_first_check(transport, sources, lists_dir):
    """HA: each node has its data directory; the first check of one that lacks the lists fetches them."""
    assert _codes(weak_keys.rsa_violations(sources.rsa, 65537)) == {'cabf.key_debian_weak'}
    assert len(transport.requested) == len(weak_key_lists.SOURCES)
    assert _codes(weak_keys.ec_violations(sources.ec, 'secp256r1')) == {'cabf.key_debian_weak'}
    assert len(transport.requested) == len(weak_key_lists.SOURCES)


def test_a_node_that_cannot_download_refuses_and_does_not_retry_at_each_signature(
        transport, sources, lists_dir, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(weak_key_lists, '_clock', lambda: clock[0])
    transport.down = True
    n = _sound_rsa()
    assert _codes(weak_keys.rsa_violations(n, 65537)) == {UNAVAILABLE}
    tried = len(transport.requested)
    assert tried >= 1
    assert _codes(weak_keys.rsa_violations(n, 65537)) == {UNAVAILABLE}
    assert _codes(weak_keys.ec_violations(sources.ec, 'secp256r1')) == {UNAVAILABLE}
    assert len(transport.requested) == tried
    clock[0] += weak_key_lists.RETRY_AFTER + 1
    transport.down = False
    assert weak_keys.rsa_violations(n, 65537) == []


# ---- at the activation --------------------------------------------------------------------------

def _patch(auth_client, ca_id, **body):
    return auth_client.patch(f'/api/v2/cas/{ca_id}', content_type=JSON, data=json.dumps(body))


@pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')
def test_turning_the_mode_on_fetches_the_lists_or_is_refused_with_what_to_do(
        app, auth_client, create_ca, transport, sources, lists_dir, monkeypatch):
    monkeypatch.setattr('services.acme.caa_identities.configured_caa_identities', lambda: ['ucm.example.com'])
    ca = create_ca(cn=f'CABF lists {uuid.uuid4().hex[:6]}')
    transport.down = True
    r = _patch(auth_client, ca['id'], cabfMode=True)
    assert r.status_code == 409, r.get_json()
    found = [f for f in r.get_json()['details']['findings'] if f['code'] == UNAVAILABLE]
    assert len(found) == 1 and found[0]['severity'] == 'blocker' and str(lists_dir) in found[0]['message']
    # The diagnosis travels as a value too, worded around in the interface's language
    assert found[0]['params'] == {'variant': 'detail', 'detail': found[0]['message']}, found[0]
    preflight = auth_client.get(f'/api/v2/cas/{ca["id"]}/cabf-preflight').get_json()['data']
    assert preflight['can_enable'] is False and UNAVAILABLE in {f['code'] for f in preflight['findings']}
    with app.app_context():
        assert db.session.get(CA, ca['id']).cabf_mode is False
    transport.down = False
    r = _patch(auth_client, ca['id'], cabfMode=True)
    assert r.status_code == 200, r.get_json()
    assert weak_key_lists.present()


@pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')
def test_a_root_is_not_created_in_the_mode_without_the_lists(app, auth_client, transport, lists_dir):
    transport.down = True
    with app.app_context():
        before = CA.query.count()
    r = auth_client.post('/api/v2/cas', content_type=JSON, data=json.dumps({
        'type': 'root', 'commonName': f'CABF no lists {uuid.uuid4().hex[:6]}', 'organization': 'Test Org',
        'country': 'US', 'keyAlgo': 'EC-P256', 'validityYears': 10, 'cabfMode': True}))
    assert _problem(r) == {UNAVAILABLE}
    assert str(lists_dir) in r.get_json()['detail']
    [violation] = r.get_json()['details']['violations']
    assert violation['params']['variant'] == 'detail' and str(lists_dir) in violation['params']['detail']
    with app.app_context():
        assert CA.query.count() == before


@pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')
def test_a_subordinate_inheriting_the_mode_is_not_created_without_the_lists(
        app, auth_client, create_ca, transport, sources, tmp_path, monkeypatch, signatures):
    monkeypatch.setattr('services.acme.caa_identities.configured_caa_identities', lambda: ['ucm.example.com'])
    lists_support.use(monkeypatch, tmp_path / 'first')
    root = _mode_ca(app, create_ca)
    other = tmp_path / 'second'  # the same CA on a node whose data directory has no lists
    lists_support.use(monkeypatch, other)
    transport.down = True
    signatures.clear()
    r = _sub(auth_client, root['id'], extendedKeyUsage=['serverAuth'])
    assert _problem(r) == {UNAVAILABLE}
    assert str(other) in r.get_json()['detail']  # the activation's message, not the signature's
    assert signatures == []


# ---- the real files (opt-in) --------------------------------------------------------------------

@pytest.mark.skipif(os.environ.get('UCM_TEST_NETWORK') != '1', reason='downloads 134 MB: set UCM_TEST_NETWORK=1')
@pytest.mark.reaches_outside
def test_the_pinned_files_download_and_match_their_fingerprints(tmp_path, monkeypatch):
    monkeypatch.setattr(weak_key_lists, 'requests', requests)
    lists_support.use(monkeypatch, tmp_path / 'lists')
    weak_key_lists.ensure_lists()
    for name in weak_key_lists.SOURCES:
        data = (tmp_path / 'lists' / f'{name}.bin').read_bytes()
        assert len(data) == ENTRIES * weak_key_lists.PREFIX
        entries = [data[i:i + 8] for i in range(0, len(data), 8)]
        assert all(a < b for a, b in zip(entries, entries[1:]))
