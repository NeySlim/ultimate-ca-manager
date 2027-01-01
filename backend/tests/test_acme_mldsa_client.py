"""ACME CA accounts UCM holds with an ML-DSA key (RFC 9964), against a CA that verifies each
signature: registration, use, display, import, refusals, FIPS mode."""
import json
import shutil
import subprocess
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from models import AcmeClientAccount, Certificate, SystemConfig, db
from models.acme_models import AcmeClientOrder
from tests.acme_jose_support import MLDSA, AccountKey, StrictCa
from tests.seeded_rows import delete_client_accounts
from tests.test_acme_mldsa_server import fips, no_mldsa_build  # noqa: F401  (fixtures)
from utils import key_algorithms

pytestmark = pytest.mark.skipif(not key_algorithms.mldsa_supported(), reason='this build has no ML-DSA')

ACCOUNTS = '/api/v2/acme/client/accounts'
SETTINGS = '/api/v2/acme/client/settings'
CLASSICAL = ['RS256', 'ES256', 'ES384']


@pytest.fixture(autouse=True)
def _accounts_leave(app):
    with app.app_context():
        before = [a.id for a in AcmeClientAccount.query]
    yield
    with app.app_context():
        db.session.rollback()
        AcmeClientOrder.query.filter(AcmeClientOrder.order_url.like(f'{StrictCa.BASE}%')).delete()
        delete_client_accounts(AcmeClientAccount.query.filter(AcmeClientAccount.id.notin_(before)),
                               synchronize_session=False)
        SystemConfig.query.filter_by(key='acme.client.account_key_type').delete()
        db.session.commit()


@pytest.fixture
def ca(monkeypatch):
    return StrictCa().install(monkeypatch)


@pytest.fixture
def create(auth_client, monkeypatch):
    monkeypatch.setattr('api.v2.acme_client.accounts._directory_url_refusal', lambda url: None)

    def _create(**fields):
        return auth_client.post(ACCOUNTS, json={
            'directory_url': f'{StrictCa.BASE}/directory', 'label': f'pq {uuid.uuid4().hex[:8]}',
            'email': 'ops@example.com', **fields})
    return _create


@pytest.fixture
def master_key(monkeypatch, tmp_path):
    from cryptography.fernet import Fernet
    from security import encryption
    with monkeypatch.context() as patch:
        patch.setattr(encryption, 'MASTER_KEY_PATH', tmp_path / 'master.key')
        patch.setenv('KEY_ENCRYPTION_KEY', Fernet.generate_key().decode())
        encryption.KeyEncryption().reload()
        yield
    encryption.KeyEncryption().reload()


def _register(auth_client, account):
    return auth_client.post(f"{ACCOUNTS}/{account['id']}/register", json={})


def _service(account_id):
    """A new service on the stored row, as the next request or node builds one."""
    from services.acme.acme_client_service import AcmeClientService
    db.session.expire_all()
    return AcmeClientService(account=db.session.get(AcmeClientAccount, account_id))


@pytest.mark.parametrize('alg', MLDSA)
def test_an_account_is_created_registered_and_used(app, auth_client, create, ca, monkeypatch, master_key, alg):
    account = create(account_key_algorithm=alg).get_json()['data']
    assert account['account_key_algorithm'] == alg
    r = _register(auth_client, account)
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        from security.encryption import key_encryption
        assert key_encryption.is_string_encrypted(db.session.get(AcmeClientAccount, account['id']).account_key)
    assert ca.seen == [(alg, 'jwk', f'{ca.BASE}/newAccount')]

    from services.acme.acme_client_service import AcmeClientService
    kept = {}
    with app.app_context():
        row = Certificate(refid=uuid.uuid4().hex[:13], descr='pq account')
        db.session.add(row)
        db.session.commit()
        row_id = row.id
    monkeypatch.setattr(AcmeClientService, '_import_certificate',
                        lambda self, cert_pem, **_k: kept.update(pem=cert_pem) or row_id)
    with app.app_context():
        ok, message, order = _service(account['id']).create_order(
            ['client.example.com'], 'ops@example.com', challenge_type='http-01')
        assert ok, message
        # RFC 8555 §8.1: the proof published for the challenge is made from the account key
        proof = order.challenges_dict['client.example.com']
        assert ca.accounts[r.get_json()['data']['account_url']].jwk['alg'] == alg
        thumbprint = AccountKey(alg, _stored_key(account['id'])).thumbprint
        assert thumbprint in json.dumps(proof)
        ca.validate_everything()
        order.key_type = 'EC-P256'
        db.session.commit()
        ok, message, _ = _service(account['id']).finalize_order(order)
        assert ok, message
        db.session.delete(order)
        db.session.delete(db.session.get(Certificate, row_id))
        db.session.commit()
    assert x509.load_pem_x509_certificate(kept['pem'].encode())
    assert {(a, by) for a, by, _ in ca.seen[1:]} == {(alg, 'kid')}


def _stored_key(account_id):
    from security.encryption import decrypt_text
    row = db.session.get(AcmeClientAccount, account_id)
    return serialization.load_pem_private_key(decrypt_text(row.account_key).encode(), None)


@pytest.mark.parametrize('alg', MLDSA)
def test_the_held_key_is_named_everywhere_and_cannot_change(app, auth_client, create, ca, alg):
    account = create(account_key_algorithm=alg).get_json()['data']
    _register(auth_client, account)
    with app.app_context():
        row = db.session.get(AcmeClientAccount, account['id'])
        # Whatever the column says, the key itself is named
        row.account_key_algorithm = 'ES256'
        db.session.commit()
        assert row.held_key_algorithm() == alg
    url = f"{ACCOUNTS}/{account['id']}"
    assert auth_client.get(url).get_json()['data']['account_key_algorithm'] == alg
    listed = auth_client.get(ACCOUNTS).get_json()['data']
    assert next(a for a in listed if a['id'] == account['id'])['account_key_algorithm'] == alg
    for other in {'ES256', *MLDSA} - {alg}:
        r = auth_client.patch(url, json={'account_key_algorithm': other})
        assert r.status_code == 400 and f'already {alg}' in r.get_json()['message']
    r = auth_client.patch(url, json={'account_key_algorithm': alg, 'email': 'new@example.com'})
    assert r.status_code == 200 and r.get_json()['data']['account_key_algorithm'] == alg


def test_an_account_without_a_key_may_still_change_type(auth_client, create):
    account = create(account_key_algorithm='ES256').get_json()['data']
    r = auth_client.patch(f"{ACCOUNTS}/{account['id']}", json={'account_key_algorithm': 'ML-DSA-65'})
    assert r.status_code == 200 and r.get_json()['data']['account_key_algorithm'] == 'ML-DSA-65'


@pytest.mark.parametrize('value', ['ML-DSA-99', 'ml-dsa-44', 5, ['ES256']])
def test_an_unknown_type_is_refused(auth_client, create, value):
    account = create().get_json()['data']
    for r in (create(account_key_algorithm=value),
              auth_client.patch(f"{ACCOUNTS}/{account['id']}", json={'account_key_algorithm': value}),
              auth_client.patch(SETTINGS, json={'account_key_type': value})):
        assert r.status_code == 400 and 'ML-DSA-44' in r.get_json()['message']


def test_the_settings_offer_what_is_accepted_and_new_accounts_follow(app, auth_client, ca):
    from services.acme.acme_client_service import AcmeClientService
    shown = auth_client.get(SETTINGS).get_json()['data']
    assert shown['account_key_types'] == [*CLASSICAL, *MLDSA]
    assert shown['account_key_type'] == 'ES256'
    assert auth_client.patch(SETTINGS, json={'account_key_type': 'ML-DSA-65'}).status_code == 200
    with app.app_context():
        svc = AcmeClientService(directory_url=f'{ca.BASE}/directory')
        ok, message, _ = svc.register_account('ops@example.com')
        assert ok, message
    assert ca.seen[0][:2] == ('ML-DSA-65', 'jwk')


# -- import ------------------------------------------------------------------------------

def _seed_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


def _openssl_form(pem, form):
    """The same key as OpenSSL writes it: 'seed-priv' (its default) or 'priv-only'."""
    openssl = shutil.which('openssl')
    out = subprocess.run([openssl, 'pkey', '-provparam', f'ml-dsa.output_formats={form}'],
                         input=pem, capture_output=True, text=True) if openssl else None
    if out is None or out.returncode:
        pytest.skip('needs OpenSSL 3.5 or later')
    return out.stdout


@pytest.mark.parametrize('alg', MLDSA)
@pytest.mark.parametrize('form', ['seed', 'seed-priv'])
def test_an_imported_key_signs(app, auth_client, create, ca, alg, form):
    key = AccountKey(alg)
    pem = _seed_pem(key.key)
    r = create(account_key_pem=pem if form == 'seed' else _openssl_form(pem, form))
    assert r.status_code == 201, r.get_json()
    account = r.get_json()['data']
    assert account['account_key_algorithm'] == alg
    assert _register(auth_client, account).status_code == 200
    (registered,) = ca.accounts.values()
    assert registered.jwk == key.jwk


@pytest.mark.parametrize('alg', MLDSA)
def test_a_key_without_its_seed_is_refused_with_the_way_out(app, create, alg):
    with app.app_context():
        before = AcmeClientAccount.query.count()
    r = create(account_key_pem=_openssl_form(_seed_pem(AccountKey(alg).key), 'priv-only'))
    message = r.get_json()['message']
    assert r.status_code == 400 and alg in message and 'without the seed' in message
    assert 'seed-only' in message
    with app.app_context():
        assert AcmeClientAccount.query.count() == before


# -- what the CA refuses ------------------------------------------------------------------------

def test_a_ca_that_takes_another_size_says_which(auth_client, create, monkeypatch):
    StrictCa(algs=('ES256', 'ML-DSA-44')).install(monkeypatch)
    account = create(account_key_algorithm='ML-DSA-87').get_json()['data']
    r = _register(auth_client, account)
    message = r.get_json()['message']
    assert r.status_code == 400
    assert 'JWS signature alg ML-DSA-87 is not supported (the CA accepts ES256, ML-DSA-44)' in message
    assert 'Add the account again' in message


@pytest.mark.parametrize('listed, told', [
    (None, ''), ('ES256', ''), ([], ''), ([5, None], ''), (['ES256', 7], ' (the CA accepts ES256)'),
    (['a' * 500] * 500, ' (the CA accepts ' + ', '.join(['a' * 20] * 12) + ')')])
def test_what_the_ca_lists_is_bounded(listed, told):
    from services.acme.acme_client_service import AcmeClientService
    from tests.acme_jose_support import ERROR, Answer
    body = {'type': f'{ERROR}badSignatureAlgorithm', 'detail': 'no', 'algorithms': listed}
    assert AcmeClientService._problem_detail(Answer(body, 400)) == 'no' + told
    # Another problem keeps its own words, whatever it carries
    assert AcmeClientService._problem_detail(Answer({**body, 'type': f'{ERROR}malformed'}, 400)) == 'no'


# -- builds and modules without ML-DSA ------------------------------------------------------------

def test_fips_offers_and_makes_what_the_module_approves(app, auth_client, create, ca, fips):  # noqa: F811
    held = create(account_key_algorithm='ML-DSA-44').get_json()['data']
    _register(auth_client, held)
    pending = create(account_key_algorithm='ML-DSA-44').get_json()['data']
    pem = _seed_pem(AccountKey('ML-DSA-44').key)
    approved_pem = _seed_pem(AccountKey('ML-DSA-65').key)
    calls = len(ca.seen)
    fips('ML-DSA-65')
    assert auth_client.get(SETTINGS).get_json()['data']['account_key_types'] == [*CLASSICAL, 'ML-DSA-65']
    free = create().get_json()['data']
    for r in (create(account_key_algorithm='ML-DSA-44'), create(account_key_pem=pem),
              auth_client.patch(SETTINGS, json={'account_key_type': 'ML-DSA-44'}),
              auth_client.patch(f"{ACCOUNTS}/{free['id']}", json={'account_key_algorithm': 'ML-DSA-44'}),
              _register(auth_client, held), _register(auth_client, pending)):
        assert r.status_code == 400 and 'not available in FIPS mode' in r.get_json()['message'], r.get_json()
    # The administrator reads which account it is, where a client of the proxy does not
    whole = f"ML-DSA-44 key of the ACME account {held['label']} not available in FIPS mode"
    for r in (_register(auth_client, held), auth_client.post(f"{ACCOUNTS}/{held['id']}/deactivate"),
              auth_client.post('/api/v2/acme/client/request', json={
                  'domains': ['admin.example.com'], 'email': 'ops@example.com', 'acme_account_id': held['id'],
                  'challenge_type': 'http-01'})):
        assert r.status_code >= 400 and whole in r.get_json()['message'], r.get_json()
    assert len(ca.seen) == calls, 'a request was signed with a key FIPS mode refuses'
    assert create(account_key_algorithm='ML-DSA-65').status_code == 201
    assert create(account_key_pem=approved_pem).status_code == 201
    # The other fields of an account of before stay editable
    r = auth_client.patch(f"{ACCOUNTS}/{held['id']}",
                          json={'account_key_algorithm': 'ML-DSA-44', 'email': 'x@example.com'})
    assert r.status_code == 200, r.get_json()


def test_a_build_without_mldsa_never_replaces_the_type_asked(app, auth_client, create, ca, no_mldsa_build):  # noqa: F811
    assert auth_client.get(SETTINGS).get_json()['data']['account_key_types'] == CLASSICAL
    account = create().get_json()['data']
    with app.app_context():
        db.session.get(AcmeClientAccount, account['id']).account_key_algorithm = 'ML-DSA-44'
        db.session.commit()
    r = _register(auth_client, account)
    assert r.status_code == 400 and 'OpenSSL 3.5' in r.get_json()['message'], r.get_json()
    with app.app_context():
        assert db.session.get(AcmeClientAccount, account['id']).account_key is None
    assert ca.seen == []


def test_ec_accounts_stay_the_default(app, auth_client, create, ca):
    account = create().get_json()['data']
    assert account['account_key_algorithm'] == 'ES256'
    _register(auth_client, account)
    with app.app_context():
        assert isinstance(_stored_key(account['id']).curve, ec.SECP256R1)
    assert ca.seen[0][:2] == ('ES256', 'jwk')
