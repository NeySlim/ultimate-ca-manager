"""An archive from before step 202 brings its ACME proxy orders back with the environment of
their CA account (#507): the environment is part of an order's identity, so the rule runs on
the archive before the restore reads identities."""
import pytest

from models import db
from tests.test_backup_acme_orders_and_requests import _edited, _orders, _payload
from tests.test_restore_replace_dependents import (  # noqa: F401  (fixture)
    _restore, _snapshot, _user, target,
)

THIRD_PARTY = 'https://acme.zerossl.example/v2/DV90'
LE_PRODUCTION = 'https://acme-v02.api.letsencrypt.org/directory'


def _account(label, url):
    from models.acme_client_account import AcmeClientAccount
    row = AcmeClientAccount(directory_url=url, label=label, email='env@example.test')
    db.session.add(row)
    db.session.flush()
    return row


def _proxy_order(account, domain, environment, proxy=True):
    from models.acme_models import AcmeClientOrder
    row = AcmeClientOrder(domains=f'["{domain}"]', environment=environment, status='pending',
                          is_proxy_order=proxy, acme_client_account_id=account.id)
    db.session.add(row)
    db.session.flush()
    return row


def _scene():
    """Proxy orders as step 202 leaves them, and an order of the client it never touches."""
    _user('orders-admin')
    zerossl, le = _account('env-zerossl', THIRD_PARTY), _account('env-le', LE_PRODUCTION)
    _proxy_order(zerossl, 'tp.example.test', 'custom')
    _proxy_order(le, 'le.example.test', 'production')
    _proxy_order(zerossl, 'client.example.test', 'production', proxy=False)
    return _snapshot()


def _before_202(data):
    """The archive a 3.9 wrote: the proxy guessed production for a CA other than Let's Encrypt."""
    for row in data['acme_client_orders']:
        if row['domains'] == '["tp.example.test"]':
            row['environment'] = 'production'


def _environments():
    return sorted((o.domains, o.environment) for o in _orders())


EXPECTED = [('["client.example.test"]', 'production'), ('["le.example.test"]', 'production'),
            ('["tp.example.test"]', 'custom')]


def test_a_merge_of_an_older_archive_finds_the_proxy_order_again(target):
    blob = _edited(_scene(), _before_202)
    results = _restore(blob, mode='merge')
    # One row each: the archived proxy order matched the one here instead of doubling it
    assert _environments() == EXPECTED
    assert results['repairs'].get('202_acme_proxy_order_environment') == 1


def test_a_replacement_by_an_older_archive_reads_custom(target):
    blob = _edited(_scene(), _before_202)
    for order in _orders():
        db.session.delete(order)
    db.session.commit()
    _restore(blob, mode='replace')
    assert _environments() == EXPECTED


@pytest.mark.parametrize('mode', ['merge', 'replace'])
def test_a_current_archive_is_restored_as_it_is(target, mode):
    blob = _scene()
    assert sorted((r['domains'], r['environment']) for r in _payload(blob)['acme_client_orders']) == EXPECTED
    results = _restore(blob, mode=mode)
    assert _environments() == EXPECTED
    assert '202_acme_proxy_order_environment' not in results['repairs']


def test_a_proxy_order_whose_account_is_not_in_the_archive_is_left_alone():
    from services.backup.restore.repairs import archived_proxy_order_environments
    data = {'acme_client_accounts': [{'label': 'env-zerossl', 'directory_url': THIRD_PARTY}],
            'acme_client_orders': [
                {'is_proxy_order': True, 'environment': 'production',
                 'acme_client_account_id_ref': {'label': 'gone'}},
                {'is_proxy_order': True, 'environment': 'production', 'acme_client_account_id_ref': None},
                {'is_proxy_order': True, 'environment': 'production',
                 'acme_client_account_id_ref': {'label': 'env-zerossl'}}]}
    assert archived_proxy_order_environments(data) == 1
    assert [row['environment'] for row in data['acme_client_orders']] == ['production', 'production', 'custom']
    assert archived_proxy_order_environments(data) == 0
