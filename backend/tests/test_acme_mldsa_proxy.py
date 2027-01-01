"""The ACME proxy between clients and a CA account that hold ML-DSA keys (RFC 9964): each
signature is verified, the upstream ones by a CA that is not UCM."""
import json
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from models import AcmeAccount, AcmeClientAccount, AcmeClientOrder, DnsProvider, db
from tests.acme_jose_support import ERROR, AccountKey, AcmeCaller, StrictCa, b64u
from tests.leak_marks import with_fixtures
from tests.seeded_rows import delete_client_accounts
from utils import key_algorithms

pytestmark = with_fixtures(pytest.mark.skipif(not key_algorithms.mldsa_supported(),
                                              reason='this build has no ML-DSA'),
                           'drop_new_cas_and_certificates')


@pytest.fixture
def ca(monkeypatch):
    return StrictCa().install(monkeypatch)


@pytest.fixture
def proxy(app, ca, monkeypatch):
    """The root of a proxy endpoint whose CA account has a key of the type asked."""
    import services.acme.acme_proxy_service as service
    made = {}
    with app.app_context():
        provider = DnsProvider(name=f'pq proxy {uuid.uuid4().hex[:6]}', provider_type='manual')
        db.session.add(provider)
        db.session.commit()
        provider_id = provider.id
    # The DNS automation is not the point: the CA takes every challenge as answered
    monkeypatch.setattr(service.threading.Thread, 'start', lambda self: None)
    monkeypatch.setattr('api.v2.acme_domains.find_provider_for_domain',
                        lambda _domain: {'provider': db.session.get(DnsProvider, provider_id)})

    def _make(alg):
        slug = f'pq-{uuid.uuid4().hex[:8]}'
        with app.app_context():
            acct = AcmeClientAccount(directory_url=f'{ca.BASE}/directory', label=slug, email='ops@example.com',
                                     account_key_algorithm=alg, proxy_slug=slug, proxy_enabled=True)
            db.session.add(acct)
            db.session.commit()
            made['id'] = acct.id
        return f'/acme/proxy/{slug}'
    yield _make
    with app.app_context():
        db.session.rollback()
        AcmeClientOrder.query.filter(AcmeClientOrder.order_url.like(f'{ca.BASE}%')).delete(synchronize_session=False)
        delete_client_accounts(AcmeClientAccount.query.filter_by(id=made.get('id')))
        DnsProvider.query.filter_by(id=provider_id).delete()
        db.session.commit()


def _csr(domain, key):
    digest = hashes.SHA256() if isinstance(key, ec.EllipticCurvePrivateKey) else None
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, domain)]))
           .add_extension(x509.SubjectAlternativeName([x509.DNSName(domain)]), critical=False)
           .sign(key, digest))
    return b64u(csr.public_bytes(serialization.Encoding.DER))


def _caller(client, root, alg):
    who = AcmeCaller(client, AccountKey(alg), root)
    r = who.register()
    assert r.status_code == 201, r.get_json()
    return who


@pytest.mark.parametrize('upstream', ['ES256', 'ML-DSA-44', 'ML-DSA-87'])
def test_an_mldsa_client_orders_through_the_proxy(app, client, ca, proxy, upstream):
    root = proxy(upstream)
    mine, other = _caller(client, root, 'ML-DSA-44'), _caller(client, root, 'ML-DSA-44')
    domain, leaf_key = f'{upstream.lower()}.proxy.example.com', AccountKey('ML-DSA-65')
    r = mine.post(f'{root}/new-order', {'identifiers': [{'type': 'dns', 'value': domain}]})
    assert r.status_code == 201, r.get_json()
    order, order_url = r.get_json(), r.headers['Location']
    assert mine.post(order['authorizations'][0], None).status_code == 200
    ca.validate_everything()
    for path, payload in ((order_url, None), (order['authorizations'][0], None),
                          (order['finalize'], {'csr': _csr(domain, leaf_key.key)})):
        assert other.post(path, payload).status_code == 403, path
    r = mine.post(order['finalize'], {'csr': _csr(domain, leaf_key.key)})
    assert r.status_code == 200 and r.get_json()['status'] == 'valid', r.get_json()
    certificate = r.get_json()['certificate']
    assert other.post(certificate, None).status_code == 403
    r = mine.post(certificate, None)
    assert r.status_code == 200, r.get_json()
    leaf = x509.load_pem_x509_certificate(r.data)

    with app.app_context():
        row = AcmeClientOrder.query.filter(AcmeClientOrder.order_url.like(f'{ca.BASE}%')).one()
        assert row.client_jwk_thumbprint == mine.key.thumbprint
        assert row.account_id == mine.kid.rsplit('/', 1)[1]
    # One registration by the key, every other request by the account, all with the account's type
    assert {alg for alg, _, _ in ca.seen} == {upstream}
    assert [by for _, by, _ in ca.seen] == ['jwk'] + ['kid'] * (len(ca.seen) - 1)

    revoke = {'certificate': b64u(leaf.public_bytes(serialization.Encoding.DER))}
    stranger = AccountKey('ML-DSA-65')
    for refused in (other.post(f'{root}/revoke-cert', revoke),
                    other.post(f'{root}/revoke-cert', revoke, key=stranger, jwk=stranger.jwk)):
        assert (refused.status_code, refused.get_json()['type']) == (403, f'{ERROR}unauthorized')
    assert ca.revoked == []
    # By the key of the certificate, without an account
    r = other.post(f'{root}/revoke-cert', revoke, key=leaf_key, jwk=leaf_key.jwk)
    assert r.status_code == 200, r.get_json()
    assert [payload for _, payload in ca.revoked] == [{**revoke, 'reason': 0}]


def test_the_ordering_account_revokes_through_the_proxy(client, ca, proxy):
    root = proxy('ML-DSA-65')
    mine, domain = _caller(client, root, 'ML-DSA-87'), 'by-account.proxy.example.com'
    order = mine.post(f'{root}/new-order', {'identifiers': [{'type': 'dns', 'value': domain}]}).get_json()
    ca.validate_everything()
    key = ec.generate_private_key(ec.SECP256R1())
    done = mine.post(order['finalize'], {'csr': _csr(domain, key)}).get_json()
    leaf = x509.load_pem_x509_certificate(mine.post(done['certificate'], None).data)
    r = mine.post(f'{root}/revoke-cert', {'certificate': b64u(leaf.public_bytes(serialization.Encoding.DER))})
    assert r.status_code == 200 and len(ca.revoked) == 1, r.get_json()


@pytest.mark.parametrize('change', [{'priv': 'AA'}, {'pub': 'AA'}, {'alg': 'ML-DSA-99'}])
def test_a_bad_key_is_refused_by_the_proxy_too(app, client, proxy, change):
    root, key = proxy('ES256'), AccountKey('ML-DSA-44')
    with app.app_context():
        before = AcmeAccount.query.count()
    r = AcmeCaller(client, key, root).post(f'{root}/new-account', {}, jwk={**key.jwk, **change})
    assert (r.status_code, r.get_json()['type']) == (400, f'{ERROR}badPublicKey')
    assert key.jwk['pub'][:30] not in json.dumps(r.get_json())
    with app.app_context():
        assert AcmeAccount.query.count() == before
