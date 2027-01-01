"""The key of an ACME CA account replaced before, during or after an archive (RFC 8555 §7.3.5)."""
import json

import pytest

from models import AcmeClientAccount, db
from services.acme import account_key_change
from services.acme.acme_client_service import AcmeClientService
from tests.acme_jose_support import StrictCa
from tests.test_acme_client_account_key_change import Ca, _keys, _plain, _row, _works_with_one_key
from tests.test_restore_replace_dependents import _restore, _snapshot, _user, target  # noqa: F401  (fixture)


@pytest.fixture
def ca(monkeypatch):
    return Ca(algs=('ES256', 'RS256')).install(monkeypatch)


@pytest.fixture
def account_id(target, ca):  # noqa: F811
    _user('kc-admin')
    row = AcmeClientAccount(directory_url=f'{StrictCa.BASE}/directory', label='kc', email='ops@example.com')
    db.session.add(row)
    db.session.commit()
    assert AcmeClientService(account=row).register_account('ops@example.com')[0]
    return row.id


def _cut(ca, account_id, how):
    ca.how = how
    with pytest.raises(account_key_change.KeyChangeRefused):
        account_key_change.change_key(account_id, 'RS256')
    ca.how = None


@pytest.mark.parametrize('how', ['not received', 'answer lost'])
def test_a_change_under_way_comes_back_and_ends(account_id, ca, how):
    from security.encryption import key_encryption
    _cut(ca, account_id, how)
    both = _keys(account_id)
    assert None not in both
    blob = _snapshot()
    AcmeClientAccount.query.delete()
    db.session.commit()

    _restore(blob)

    (row,) = AcmeClientAccount.query.filter_by(label='kc').all()
    assert _keys(row.id) == both
    assert key_encryption.is_string_encrypted(row.next_account_key) == key_encryption.is_string_encrypted(row.account_key)
    _works_with_one_key(row.id, ca)
    assert _keys(row.id)[0] == both[1]


def test_the_archive_holds_no_readable_next_key(account_id, ca):
    from services.backup.manifest import SECTIONS
    from tests.test_backup_cross_installation import _service
    _cut(ca, account_id, 'not received')
    pem = _plain(_row(account_id).next_account_key)
    assert 'next_account_key' in SECTIONS['acme_client_accounts'].secrets
    blob = _snapshot()
    body = pem.split('\n')[2]
    assert body.encode() not in blob
    assert body not in json.dumps(_service().__dict__, default=str)


@pytest.mark.parametrize('under_way', [False, True])
def test_a_merge_keeps_the_key_replaced_here(account_id, ca, under_way):
    """The archived key may have been replaced for a leak: the CA refuses it since."""
    blob = _snapshot()
    if under_way:
        _cut(ca, account_id, 'answer lost')
    else:
        account_key_change.change_key(account_id, 'RS256')
    here = _keys(account_id)

    _restore(blob, mode='merge')

    row = AcmeClientAccount.query.filter_by(label='kc').one()
    assert _keys(row.id) == here
    assert row.held_key_algorithm() == row.account_key_algorithm
    _works_with_one_key(row.id, ca)


def test_a_merge_brings_the_account_of_an_installation_without_it(account_id, ca):
    here = _keys(account_id)
    blob = _snapshot()
    AcmeClientAccount.query.delete()
    db.session.commit()
    _restore(blob, mode='merge')
    assert _keys(AcmeClientAccount.query.filter_by(label='kc').one().id) == here
