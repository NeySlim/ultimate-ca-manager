"""Whether a certificate about to be served over HTTPS covers the names this interface is reached by.

The check warns, it never refuses: `GET /system/https/name-check` answers before the
apply, and `POST /system/https/apply` carries the same answer and audits the gap.
"""
import base64
import ipaddress
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from models import db, Certificate, SystemConfig, AuditLog

URL = '/api/v2/system/https/name-check'


def _pem(san):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'cn-only.example')])
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=30)))
    if san is not None:
        builder = builder.add_extension(x509.SubjectAlternativeName(san), critical=False)
    return builder.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)


@pytest.fixture
def stored_cert(app):
    """Stores a certificate (no key: the check reads the leaf only); every row removed after."""
    made = []

    def make(san):
        with app.app_context():
            n = len(made) + 1
            row = Certificate(refid=f'name-check-{n}-{id(made)}', descr=f'name check {n}',
                              crt=base64.b64encode(_pem(san)).decode())
            db.session.add(row)
            db.session.commit()
            made.append(row.id)
            return row.id
    yield make
    with app.app_context():
        for cert_id in made:
            row = db.session.get(Certificate, cert_id)
            if row:
                db.session.delete(row)
        db.session.commit()


@pytest.fixture
def base_url(app):
    """Sets base_url for the test, puts the row back after."""
    with app.app_context():
        row = SystemConfig.query.filter_by(key='base_url').first()
        before = row.value if row else None

    def set_to(value):
        with app.app_context():
            row = SystemConfig.query.filter_by(key='base_url').first()
            if row:
                row.value = value
            else:
                db.session.add(SystemConfig(key='base_url', value=value))
            db.session.commit()
    yield set_to
    set_to(before or '')


@pytest.fixture(autouse=True)
def direct(app, monkeypatch, base_url):
    """No proxy, no FQDN from the environment, no base_url: the request host alone."""
    monkeypatch.setitem(app.config, 'TRUSTED_PROXY_HOPS', 0)
    monkeypatch.delenv('UCM_FQDN', raising=False)
    monkeypatch.delenv('FQDN', raising=False)
    # Reached by an address: no redirect to the configured name
    monkeypatch.setenv('UCM_DISABLE_CANONICAL_REDIRECT', '1')
    base_url('')


_clients = {}


def _on(app, host):
    """A client signed in on *host*: the Host header the browser sends, the cookie kept for it."""
    key = (id(app), host)
    if key not in _clients:
        client = app.test_client()
        r = client.post('/api/v2/auth/login', json={'username': 'admin', 'password': 'changeme123'},
                        base_url=f'https://{host}')
        assert r.status_code == 200, r.data
        _clients[key] = client
    return _clients[key]


def _check(app, cert_id, host):
    r = _on(app, host).get(f'{URL}?cert_id={cert_id}', base_url=f'https://{host}')
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def test_other_host_is_named_uncovered(app, stored_cert):
    cert_id = stored_cert([x509.DNSName('a.example')])
    data = _check(app, cert_id, 'b.example')
    assert data['covered'] is False
    assert data['names'] == ['a.example']
    assert data['references'] == [{'host': 'b.example', 'source': 'request', 'covered': False}]
    assert data['skipped'] is None
    assert isinstance(data['hsts'], bool)


def test_same_host_is_covered(app, stored_cert):
    cert_id = stored_cert([x509.DNSName('a.example')])
    data = _check(app, cert_id, 'a.example:8443')
    assert data['covered'] is True
    assert data['references'][0]['host'] == 'a.example'


def test_wildcard_covers_one_label(app, stored_cert):
    cert_id = stored_cert([x509.DNSName('*.example.org')])
    assert _check(app, cert_id, 'pki.example.org')['covered'] is True
    assert _check(app, cert_id, 'a.pki.example.org')['covered'] is False


def test_base_url_on_another_name(app, stored_cert, base_url):
    cert_id = stored_cert([x509.DNSName('a.example')])
    base_url('https://pki.example.net:8443')
    data = _check(app, cert_id, 'a.example')
    assert data['covered'] is False
    assert {'host': 'pki.example.net', 'source': 'base_url', 'covered': False} in data['references']


def test_fqdn_from_the_environment(app, stored_cert, monkeypatch):
    cert_id = stored_cert([x509.DNSName('a.example')])
    monkeypatch.setenv('UCM_FQDN', 'ucm.local')
    assert [r['source'] for r in _check(app, cert_id, 'a.example')['references']] == ['request']
    monkeypatch.setenv('UCM_FQDN', 'other.example')
    refs = _check(app, cert_id, 'a.example')['references']
    assert {'host': 'other.example', 'source': 'fqdn', 'covered': False} in refs


def test_fqdn_of_a_package_installation(app, stored_cert, monkeypatch):
    """DEB and RPM set FQDN, not UCM_FQDN: it is a reference too, the local default names ignored."""
    cert_id = stored_cert([x509.DNSName('a.example')])
    monkeypatch.setenv('FQDN', 'ucm.example.com')
    assert [r['source'] for r in _check(app, cert_id, 'a.example')['references']] == ['request']
    monkeypatch.setenv('FQDN', 'pkg.example')
    refs = _check(app, cert_id, 'a.example')['references']
    assert {'host': 'pkg.example', 'source': 'fqdn', 'covered': False} in refs
    monkeypatch.setenv('UCM_FQDN', 'localhost')
    refs = _check(app, cert_id, 'a.example')['references']
    assert {'host': 'pkg.example', 'source': 'fqdn', 'covered': False} in refs


def test_address_host_needs_an_ip_entry(app, stored_cert):
    by_name = stored_cert([x509.DNSName('192.0.2.7')])
    by_ip = stored_cert([x509.IPAddress(ipaddress.ip_address('192.0.2.7'))])
    assert _check(app, by_name, '192.0.2.7')['covered'] is False
    data = _check(app, by_ip, '192.0.2.7')
    assert data['covered'] is True and data['names'] == ['192.0.2.7']


def test_certificate_without_san_covers_nothing(app, stored_cert):
    cert_id = stored_cert(None)
    data = _check(app, cert_id, 'cn-only.example')
    assert data['names'] == []
    assert data['covered'] is False


def test_behind_proxy_gives_no_verdict(app, stored_cert, monkeypatch):
    cert_id = stored_cert([x509.DNSName('a.example')])
    monkeypatch.setitem(app.config, 'TRUSTED_PROXY_HOPS', 1)
    data = _check(app, cert_id, 'b.example')
    assert data['skipped'] == 'behind_proxy'
    assert data['covered'] is None


def test_unknown_certificate(auth_client):
    assert auth_client.get(f'{URL}?cert_id=987654321').status_code == 404
    assert auth_client.get(URL).status_code == 400


@pytest.fixture
def own_cert(app, create_ca, create_cert):
    ca = create_ca(cn='HTTPS name check CA')
    yield create_cert(cn='served.example.test', ca_id=ca['id'])
    from models import CA
    from tests.seeded_rows import delete_cas
    with app.app_context():
        delete_cas(CA.query.filter_by(id=ca['id']))
        db.session.commit()


@pytest.fixture
def https_files(tmp_path, monkeypatch):
    import api.v2.system.https as route
    monkeypatch.setenv('HTTPS_CERT_PATH', str(tmp_path / 'https_cert.pem'))
    monkeypatch.setenv('HTTPS_KEY_PATH', str(tmp_path / 'https_key.pem'))
    monkeypatch.setattr(route, 'restart_to_serve', lambda: ('reloading', ''))


def test_apply_answers_the_check_and_audits_the_gap(app, own_cert, https_files):
    r = _on(app, 'elsewhere.example').post('/api/v2/system/https/apply', json={'cert_id': own_cert['id']},
                                           base_url='https://elsewhere.example')
    assert r.status_code == 200, r.data
    check = r.get_json()['data']['name_check']
    assert check['covered'] is False
    assert check['references'][0]['host'] == 'elsewhere.example'
    with app.app_context():
        entry = AuditLog.query.filter_by(action='https_apply').order_by(AuditLog.id.desc()).first()
        assert 'elsewhere.example' in entry.details


def test_apply_on_a_covered_name_audits_no_gap(app, own_cert, https_files):
    r = _on(app, 'served.example.test').post('/api/v2/system/https/apply', json={'cert_id': own_cert['id']},
                                             base_url='https://served.example.test')
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['name_check']['covered'] is True
    with app.app_context():
        entry = AuditLog.query.filter_by(action='https_apply').order_by(AuditLog.id.desc()).first()
        assert 'not covered' not in entry.details
