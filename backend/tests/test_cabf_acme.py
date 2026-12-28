"""CA/Browser Forum mode (#483) and ACME: refused at newOrder with the errors of RFC 8555, issued
conform at finalize, CAA checked without tolerance of a failed lookup."""
import base64
import datetime
import json
import uuid

import dns.resolver
import pytest
from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID

from models import CA, Certificate, db
from models.acme_models import AcmeAccount, AcmeOrder
from services.acme.acme_service import AcmeService
# Bound at import, before any fixture replaces it
from services.acme.caa_identities import configured_caa_identities as REAL_CONFIGURED
from tests.test_acme_pq import _b64u, _jws, _rsa_jwk
from tests.test_cabf_caa_identity import _no_caa_name
from tests.test_cabf_mode import (  # noqa: F401 - fixtures
    _assert_conform, _issuing_ca, no_caa, protocol_base_url, signatures,
)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')

PROBLEM = 'urn:ietf:params:acme:error:'


@pytest.fixture
def mode_ca(app, auth_client, create_ca, monkeypatch):
    """A subordinate in the mode, the CA every ACME order resolves to."""
    ca = _issuing_ca(app, auth_client, create_ca)
    with app.app_context():
        refid = db.session.get(CA, ca['id']).refid
    monkeypatch.setattr(AcmeService, '_resolve_ca_for_domains', lambda self, _d: refid)
    return ca


@pytest.fixture
def account(app):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = _rsa_jwk(key)
    with app.app_context():
        acct = AcmeAccount(jwk=json.dumps(jwk), status='valid',
                           jwk_thumbprint=uuid.uuid4().hex + uuid.uuid4().hex[:11])
        db.session.add(acct)
        db.session.commit()
        return {'key': key, 'id': acct.account_id, 'kid': f'http://localhost/acme/acct/{acct.account_id}'}


def _new_order(client, account, identifiers, **dates):
    return _jws(client, '/acme/new-order', {'identifiers': identifiers, **dates}, account['key'], kid=account['kid'])


def _dns(*names):
    return [{'type': 'dns', 'value': n} for n in names]


# ---- newOrder -----------------------------------------------------------------------------

@pytest.mark.parametrize('identifier,section', [
    ({'type': 'dns', 'value': 'printer.local'}, '4.2.2'),
    ({'type': 'dns', 'value': 'printer.internal'}, '4.2.2'),
    ({'type': 'dns', 'value': 'printer'}, '4.2.2'),
    ({'type': 'ip', 'value': '10.0.0.1'}, '4.2.2'),
    ({'type': 'ip', 'value': 'fc00::1'}, '4.2.2'),
    ({'type': 'dns', 'value': '1.0.0.127.in-addr.arpa'}, '4.2.2'),
    ({'type': 'dns', 'value': 'ab--c.example.com'}, '7.1.2.7.12'),
    ({'type': 'dns', 'value': 'pg6mmjiyjmcrsslvykfwnntlaru7p5svn6y2ymmju6nubxndf4pscryd.onion'}, '7.1.2.7.12'),
], ids=['local', 'internal', 'short', 'rfc1918', 'ula', 'reverse-zone', 'reserved-label', 'onion'])
def test_n1_to_n5_a_name_the_mode_refuses_is_refused_at_new_order(app, client, mode_ca, account, identifier,
                                                                    section):
    with app.app_context():
        before = AcmeOrder.query.count()
    r = _new_order(client, account, [identifier])
    body = r.get_json()
    assert r.status_code == 400 and body['type'] == PROBLEM + 'rejectedIdentifier', body
    assert body['subproblems'][0]['identifier'] == identifier and f'BR {section}' in body['detail']
    with app.app_context():
        assert AcmeOrder.query.count() == before


def test_two_refused_names_are_a_compound_with_one_subproblem_each(app, client, mode_ca, account):
    r = _new_order(client, account, _dns('www.example.com', 'a.local', 'b.internal'))
    body = r.get_json()
    assert r.status_code == 400 and body['type'] == PROBLEM + 'compound', body
    assert [s['identifier']['value'] for s in body['subproblems']] == ['a.local', 'b.internal']
    assert all(s['type'] == PROBLEM + 'rejectedIdentifier' for s in body['subproblems'])


def test_b4_a_not_before_beyond_48_hours_is_refused_at_new_order(app, client, mode_ca, account):
    later = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=3)).strftime('%Y-%m-%dT%H:%M:%SZ')
    r = _new_order(client, account, _dns('www.example.com'), notBefore=later)
    assert r.status_code == 400 and 'BR 7.1.2.7' in r.get_json()['detail'], r.get_json()
    soon = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M:%SZ')
    assert _new_order(client, account, _dns('www.example.com'), notBefore=soon).status_code == 201


def test_b6_a_not_after_beyond_the_maximum_is_refused_at_new_order(app, client, mode_ca, account, monkeypatch):
    """A profile allowing 300 days does not take a CA in the mode past its maximum."""
    from services.acme import profiles
    real = profiles.issuance_params
    monkeypatch.setattr(profiles, 'issuance_params',
                        lambda name: {**real(name), 'validity_days': 300, 'validity_seconds': 300 * 86400})
    far = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=250)).strftime('%Y-%m-%dT%H:%M:%SZ')
    r = _new_order(client, account, _dns('www.example.com'), notAfter=far)
    assert r.status_code == 400 and 'BR 6.3.2' in r.get_json()['detail'], r.get_json()


def test_a_not_after_at_the_maximum_counts_the_backdated_start(app, client, mode_ca, account, monkeypatch):
    """The signature starts 15 minutes back: newOrder judges notAfter from there, as finalize does."""
    from services.acme import profiles
    real = profiles.issuance_params
    monkeypatch.setattr(profiles, 'issuance_params',
                        lambda name: {**real(name), 'validity_days': 300, 'validity_seconds': 300 * 86400})
    edge = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=200, seconds=-300))
    r = _new_order(client, account, _dns('www.example.com'), notAfter=edge.strftime('%Y-%m-%dT%H:%M:%SZ'))
    assert r.status_code == 400 and 'BR 6.3.2' in r.get_json()['detail'], r.get_json()


def test_a_public_name_is_ordered(app, client, mode_ca, account):
    assert _new_order(client, account, _dns('www.example.com')).status_code == 201


def test_a_ca_out_of_the_mode_orders_internal_names_as_before(app, client, create_ca, account, monkeypatch):
    ca = create_ca(cn=f'Plain ACME {uuid.uuid4().hex[:6]}')
    with app.app_context():
        refid = db.session.get(CA, ca['id']).refid
    monkeypatch.setattr(AcmeService, '_resolve_ca_for_domains', lambda self, _d: refid)
    assert _new_order(client, account, _dns('printer.local')).status_code == 201


# ---- finalize -----------------------------------------------------------------------------

def _finalize(app, account, key, name='www.example.com', **order_fields):
    """finalize_order on a ready order for *name*: (success, error, error type, certificate or None)."""
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
           .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
           .sign(key, hashes.SHA256()))
    with app.app_context():
        order = AcmeOrder(account_id=account['id'], status='ready',
                          identifiers=json.dumps([{'type': 'dns', 'value': name}]), **order_fields)
        db.session.add(order)
        db.session.commit()
        service = AcmeService(base_url='http://localhost')
        service.begin_order_processing(order)
        service._finalizing_order_id = order.order_id
        success, error = service.finalize_order(
            order.order_id, csr.public_bytes(serialization.Encoding.PEM).decode())
        service._finalizing_order_id = None
        db.session.refresh(order)
        cert = None
        if order.certificate_id:
            row = db.session.get(Certificate, order.certificate_id)
            cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt), default_backend())
        return success, error, service._last_finalize_error_type, cert


@pytest.mark.parametrize('make', [lambda: ec.generate_private_key(ec.SECP256R1()),
                                  lambda: rsa.generate_private_key(65537, 2048)], ids=['p256', 'rsa2048'])
def test_acme_finalize_issues_a_certificate_that_passes_the_linter(app, mode_ca, account, make):
    success, error, _kind, cert = _finalize(app, account, make())
    assert success, error
    _assert_conform(cert)
    assert [p.policy_identifier.dotted_string for p in
            cert.extensions.get_extension_for_class(x509.CertificatePolicies).value] == ['2.23.140.1.2.1']


def test_k6_a_compromised_key_is_bad_csr_at_finalize(app, mode_ca, account, signatures):
    """RFC 8555 6.7, 7.4: a CSR refused for its key is badCSR, the order left ready for another CSR;
    badPublicKey names the key of the JWS."""
    from models.compromised_key import CompromisedKeyRecord
    from services.compromised_keys import COMPROMISED_CSR
    from utils.spki_digest import public_key_sha256
    key = ec.generate_private_key(ec.SECP256R1())
    with app.app_context():
        db.session.add(CompromisedKeyRecord(public_key_sha256=public_key_sha256(key.public_key()), source='local'))
        db.session.commit()
    signatures.clear()
    try:
        success, error, kind, cert = _finalize(app, account, key)
    finally:
        with app.app_context():
            CompromisedKeyRecord.query.filter_by(public_key_sha256=public_key_sha256(key.public_key())).delete()
            db.session.commit()
    assert not success and cert is None and signatures == []
    # Refused before the approval and the signature; the route answers badCSR when no type is named
    assert (kind or 'badCSR') == 'badCSR' and error == COMPROMISED_CSR, (kind, error)


def test_dates_of_the_order_beyond_the_maximum_invalidate_it_at_finalize(app, mode_ca, account, monkeypatch):
    """No CSR satisfies the order's own notAfter: malformed, the order invalid (RFC 8555 7.1.6), not badCSR."""
    from services.acme import profiles
    from utils.datetime_utils import utc_now
    real = profiles.issuance_params
    monkeypatch.setattr(profiles, 'issuance_params',
                        lambda name: {**real(name), 'validity_days': 300, 'validity_seconds': 300 * 86400})
    success, error, kind, cert = _finalize(app, account, ec.generate_private_key(ec.SECP256R1()),
                                           not_after=utc_now() + datetime.timedelta(days=250))
    assert not success and cert is None and kind == 'malformed' and '6.3.2' in error, (kind, error)
    with app.app_context():
        order = AcmeOrder.query.order_by(AcmeOrder.id.desc()).first()
        assert order.status == 'invalid' and 'malformed' in order.error


@pytest.mark.parametrize('code,section,kind', [
    ('cabf.key_rsa_size', '6.1.5', 'badCSR'),
    ('cabf.key_curve', '6.1.5', 'badCSR'),
    ('cabf.key_algorithm', '6.1.5', 'badCSR'),
    ('cabf.spki_rsa_encoding', '7.1.3.1.1', 'badCSR'),
    ('cabf.compromised_key', '6.1.1.3', 'badCSR'),
    ('cabf.key_debian_weak', '6.1.1.3', 'badCSR'),
    ('cabf.weak_key_list_unavailable', '6.1.1.3', 'serverInternal'),
    ('cabf.cluster_node_version', '-', 'serverInternal'),
    ('cabf.lint_unavailable', '4.3.1.2', 'serverInternal'),
])
def test_the_acme_error_of_a_refusal(code, section, kind):
    from services.cabf.acme import error_type
    from services.cabf.errors import CabfRefused, Requirement
    assert error_type(CabfRefused([Requirement(section, code, 'x')])) == kind


def test_e1_a_failed_caa_lookup_refuses_under_the_mode(app, mode_ca, account, signatures, monkeypatch):
    def servfail(name, rdtype):
        raise dns.resolver.NoNameservers()
    monkeypatch.setattr(dns.resolver, 'resolve', servfail)
    signatures.clear()
    success, error, kind, cert = _finalize(app, account, ec.generate_private_key(ec.SECP256R1()))
    assert not success and cert is None and signatures == [], error
    assert 'CAA' in error


def test_e1_caa_naming_another_ca_is_caa_at_finalize(app, mode_ca, account, signatures, monkeypatch):
    class Record:
        flags, tag, value = 0, b'issue', b'other-ca.example'
    monkeypatch.setattr(dns.resolver, 'resolve',
                        lambda name, rdtype: [Record()] if str(name).rstrip('.') == 'example.com'
                        else (_ for _ in ()).throw(dns.resolver.NXDOMAIN()))
    success, error, kind, cert = _finalize(app, account, ec.generate_private_key(ec.SECP256R1()))
    assert not success and cert is None and kind == 'caa', (kind, error)


def test_e1_caa_bound_to_the_account_passes_once_checked_by_acme(app, mode_ca, account, monkeypatch):
    """RFC 8657 accounturi: only ACME knows the account, so the gate takes its strict check as done."""
    monkeypatch.setattr('services.acme.caa_identities.configured_caa_identities', lambda: ['ucm.example.net'])
    value = f'ucm.example.net; accounturi=http://localhost/acme/acct/{account["id"]}'.encode()

    class Record:
        flags, tag = 0, b'issue'

    Record.value = value
    monkeypatch.setattr(dns.resolver, 'resolve',
                        lambda name, rdtype: [Record()] if str(name).rstrip('.') == 'example.com'
                        else (_ for _ in ()).throw(dns.resolver.NXDOMAIN()))
    success, error, _kind, cert = _finalize(app, account, ec.generate_private_key(ec.SECP256R1()))
    assert success and cert is not None, error


def test_e1_without_a_caa_name_of_its_own_the_mode_refuses_at_finalize(app, mode_ca, account, signatures,
                                                                       monkeypatch):
    """BR 4.2.2.1, RFC 8659 §4.2: the request's Host is no CAA name of the CA."""
    monkeypatch.setattr('services.acme.caa_identities.configured_caa_identities', REAL_CONFIGURED)
    _no_caa_name(app)
    signatures.clear()
    success, error, kind, cert = _finalize(app, account, ec.generate_private_key(ec.SECP256R1()))
    assert not success and cert is None and signatures == [] and kind == 'caa', (kind, error)
    assert 'no CAA issuer domain name' in error
