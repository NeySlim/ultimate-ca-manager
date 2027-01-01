"""ACME accounts with an ML-DSA key come back from an archive and still work: the one a client
holds here, and the one UCM holds at a CA."""
import json

import pytest
from cryptography.hazmat.primitives import serialization

from models import AcmeAccount, AcmeClientAccount, db
from tests.acme_jose_support import MLDSA, AccountKey, AcmeCaller, StrictCa
from tests.test_restore_replace_dependents import _restore, _snapshot, _user, target  # noqa: F401  (fixture)
from utils import key_algorithms

pytestmark = pytest.mark.skipif(not key_algorithms.mldsa_supported(), reason='this build has no ML-DSA')


@pytest.mark.parametrize('alg', MLDSA)
def test_both_accounts_work_after_a_restore(app, target, monkeypatch, alg):  # noqa: F811
    from security.encryption import encrypt_text
    from services.acme.acme_client_service import AcmeClientService
    _user('pq-admin')
    client_key, ca_key = AccountKey(alg), AccountKey(alg)
    ca = StrictCa().install(monkeypatch)
    db.session.add(AcmeAccount(account_id='pq-account', jwk=json.dumps(client_key.jwk),
                               jwk_thumbprint=client_key.thumbprint, status='valid'))
    pem = ca_key.key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption()).decode()
    db.session.add(AcmeClientAccount(directory_url=f'{ca.BASE}/directory', label='pq ca', email='a@example.test',
                                     account_key_algorithm=alg, account_key=encrypt_text(pem)))
    db.session.commit()
    blob = _snapshot()
    AcmeAccount.query.delete()
    AcmeClientAccount.query.delete()
    db.session.commit()

    _restore(blob)

    who = AcmeCaller(app.test_client(), client_key)
    who.kid = 'http://localhost/acme/acct/pq-account'
    assert who.post(who.kid, None).status_code == 200
    restored = AcmeClientAccount.query.filter_by(label='pq ca').one()
    assert restored.held_key_algorithm() == alg
    ok, message, _ = AcmeClientService(account=restored).register_account('a@example.test')
    assert ok, message
    (registered,) = ca.accounts.values()
    assert registered.jwk == ca_key.jwk
