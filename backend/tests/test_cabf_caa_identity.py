"""E1 (BR 4.2.2.1, RFC 8659 §4.2): a CA in CA/Browser Forum mode checks CAA against its own issuer
domain names, acme_caa_identifiers or acme_public_vhost, never the Host a request names (#483)."""
import json

import dns.resolver
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from models import SystemConfig, db
from services.acme.caa_identities import configured_caa_identities as REAL_CONFIGURED
from tests.test_cabf_mode import (  # noqa: F401 - fixtures
    JSON, _csr_row, _issued, _issuing_ca, _problem, protocol_base_url, signatures,
)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')
KEYS = ('acme_caa_identifiers', 'acme_public_vhost')


def _no_caa_name(app):
    with app.app_context():
        for key in KEYS:
            row = SystemConfig.query.filter_by(key=key).first()
            if row is not None:
                row.value = ''
        db.session.commit()


def _set(app, key, value):
    with app.app_context():
        row = SystemConfig.query.filter_by(key=key).first()
        if row is None:
            db.session.add(SystemConfig(key=key, value=value))
        else:
            row.value = value
        db.session.commit()


@pytest.fixture(autouse=True)
def settings_put_back(app):
    """The CAA names and public hosts a test sets would follow every later test of the worker."""
    with app.app_context():
        before = {row.key: row.value for row in SystemConfig.query.filter(SystemConfig.key.in_(KEYS))}
    yield
    with app.app_context():
        for row in SystemConfig.query.filter(SystemConfig.key.in_(KEYS)).all():
            if row.key in before:
                row.value = before[row.key]
            else:
                db.session.delete(row)
        db.session.commit()


@pytest.fixture
def caa_names(monkeypatch):
    """CAA records of example.com naming *issuers*; every other name has none."""
    def records(*issuers):
        class Record:
            flags, tag = 0, b'issue'

            def __init__(self, value):
                self.value = value.encode()

        def resolve(name, rdtype):
            if str(name).rstrip('.') == 'example.com':
                return [Record(v) for v in issuers]
            raise dns.resolver.NXDOMAIN()
        monkeypatch.setattr(dns.resolver, 'resolve', resolve)
    return records


def _sign(app, auth_client, ca):
    cert_id = _csr_row(app, ec.generate_private_key(ec.SECP256R1()), ['www.example.com'])
    return cert_id, auth_client.post(f'/api/v2/csrs/{cert_id}/sign', content_type=JSON,
                                     data=json.dumps({'ca_id': ca['id'], 'validity_days': 90}))


def test_the_host_of_the_request_is_never_the_caa_name_of_the_mode(app, auth_client, create_ca, signatures,
                                                                    caa_names):
    _set(app, 'acme_caa_identifiers', 'ucm.example.com')  # no CA is created in the mode without one
    ca = _issuing_ca(app, auth_client, create_ca)
    _no_caa_name(app)
    caa_names('localhost')  # the Host of the test client
    signatures.clear()
    cert_id, r = _sign(app, auth_client, ca)
    assert 'cabf.caa_identity_missing' in _problem(r)
    assert signatures == [] and _issued(app, cert_id) is None


def test_the_configured_public_host_is_the_caa_name_of_the_mode(app, auth_client, create_ca, signatures,
                                                                 caa_names):
    _no_caa_name(app)
    _set(app, 'acme_public_vhost', 'ucm.example.com')
    ca = _issuing_ca(app, auth_client, create_ca)
    caa_names('localhost')
    cert_id, r = _sign(app, auth_client, ca)
    assert 'cabf.caa' in _problem(r)
    caa_names('ucm.example.com')
    cert_id, r = _sign(app, auth_client, ca)
    assert r.status_code in (200, 201), r.get_json()


def test_the_preflight_blocks_the_mode_without_a_caa_name(app, auth_client, create_ca):
    _no_caa_name(app)
    ca = create_ca(cn='CABF CAA name')
    r = auth_client.get(f'/api/v2/cas/{ca["id"]}/cabf-preflight')
    found = {f['code']: f['severity'] for f in r.get_json()['data']['findings']}
    assert found.get('cabf.caa_identity_missing') == 'blocker', found
    _set(app, 'acme_caa_identifiers', 'ucm.example.com')
    r = auth_client.get(f'/api/v2/cas/{ca["id"]}/cabf-preflight')
    assert 'cabf.caa_identity_missing' not in {f['code'] for f in r.get_json()['data']['findings']}


def test_outside_the_mode_acme_still_falls_back_to_the_request_host(app):
    from services.acme.caa_identities import caa_identities
    _no_caa_name(app)
    with app.test_request_context('/acme/directory', base_url='https://acme.example.org'):
        assert REAL_CONFIGURED() == []
        assert caa_identities() == ['acme.example.org']


@pytest.fixture
def acme_default_ca(app):
    """Sets the default ACME issuing CA, put back after the test."""
    with app.app_context():
        row = SystemConfig.query.filter_by(key='acme.issuing_ca_id').first()
        before = row.value if row else None
    yield lambda refid: _set(app, 'acme.issuing_ca_id', refid)
    with app.app_context():
        row = SystemConfig.query.filter_by(key='acme.issuing_ca_id').first()
        if before is None and row is not None:
            db.session.delete(row)
        elif row is not None:
            row.value = before
        db.session.commit()


def test_the_directory_never_names_the_host_when_the_default_ca_is_in_the_mode(app, client, auth_client,
                                                                               create_ca, acme_default_ca):
    from models import CA
    _set(app, 'acme_caa_identifiers', 'ucm.example.com')
    ca = _issuing_ca(app, auth_client, create_ca)
    with app.app_context():
        acme_default_ca(db.session.get(CA, ca['id']).refid)
    assert client.get('/acme/directory').get_json()['meta']['caaIdentities'] == ['ucm.example.com']
    _no_caa_name(app)
    assert client.get('/acme/directory').get_json()['meta']['caaIdentities'] == []


def test_dns_persist_never_names_the_host_when_the_default_ca_is_in_the_mode(app, auth_client, create_ca,
                                                                             acme_default_ca):
    """BR 4.2.2.1 for dns-persist-01 as for caaIdentities: the issuer domain names are the CA's own."""
    from models import CA
    from services.acme.dns_persist import get_issuer_domain_names
    import uuid
    plain = create_ca(cn=f'CAA plain {uuid.uuid4().hex[:6]}')
    with app.app_context():
        acme_default_ca(db.session.get(CA, plain['id']).refid)
    _no_caa_name(app)
    with app.app_context():
        assert get_issuer_domain_names(fallback_host='acme.example.org') == ['acme.example.org']
    _set(app, 'acme_caa_identifiers', 'ucm.example.com')
    ca = _issuing_ca(app, auth_client, create_ca)
    with app.app_context():
        acme_default_ca(db.session.get(CA, ca['id']).refid)
    _no_caa_name(app)
    with app.app_context():
        assert get_issuer_domain_names(fallback_host='acme.example.org') == []
    _set(app, 'acme_public_vhost', 'Pki.Example.com')
    with app.app_context():
        assert get_issuer_domain_names(fallback_host='acme.example.org') == ['pki.example.com']
