"""ACME proxy orders store the environment of their CA account (#507): Let's
Encrypt staging or production by exact URL, any other CA reads custom."""
import json

import pytest

from models import db, AcmeClientAccount, AcmeClientOrder, DnsProvider
from services.acme.acme_proxy_service import AcmeProxyService

UPSTREAM = 'https://ca-env.example'
NEW_ORDER_URL = f'{UPSTREAM}/acme/new-order'
DOMAIN = 'env-proxy.example.com'
PROVIDER = 'env-proxy-provider'
LABEL = 'env-proxy-account'


class _Resp:
    status_code = 201

    def __init__(self, location):
        self.headers = {'Location': location}

    def json(self):
        return {'status': 'pending', 'authorizations': [f'{UPSTREAM}/authz/1'],
                'finalize': f'{UPSTREAM}/finalize/1'}


@pytest.fixture(autouse=True)
def _clean(app):
    with app.app_context():
        db.session.add(DnsProvider(name=PROVIDER, provider_type='manual', credentials='{}'))
        db.session.commit()
    yield
    with app.app_context():
        AcmeClientOrder.query.filter(AcmeClientOrder.domains.like(f'%{DOMAIN}%')).delete(
            synchronize_session=False)
        AcmeClientAccount.query.filter_by(label=LABEL).delete()
        DnsProvider.query.filter_by(name=PROVIDER).delete()
        db.session.commit()


@pytest.mark.parametrize('directory_url, expected', [
    ('https://acme.zerossl.example/v2/DV90', 'custom'),
    ('https://acme.sectigo.example/staging/directory', 'custom'),
    (AcmeClientAccount.LE_STAGING_URL, 'staging'),
    (AcmeClientAccount.LE_PRODUCTION_URL, 'production'),
])
def test_proxy_order_stores_the_account_environment(app, monkeypatch, directory_url, expected):
    with app.app_context():
        account = AcmeClientAccount(directory_url=directory_url, label=LABEL,
                                    email='env@example.com')
        db.session.add(account)
        db.session.commit()
        svc = AcmeProxyService('http://localhost/acme/proxy', account_id=account.id)
        svc.directory = {'newOrder': NEW_ORDER_URL, 'meta': {}}
        monkeypatch.setattr(svc, '_post_with_account',
                            lambda *_a, **_k: _Resp(f'{UPSTREAM}/order/{expected}'))
        monkeypatch.setattr('api.v2.acme_domains.find_provider_for_domain',
                            lambda *_a, **_k: {'provider': DnsProvider.query.filter_by(
                                name=PROVIDER).one()})

        svc.new_order([{'type': 'dns', 'value': DOMAIN}])

        order = AcmeClientOrder.query.filter_by(
            upstream_order_url=f'{UPSTREAM}/order/{expected}').one()
        assert order.is_proxy_order
        assert order.acme_client_account_id == account.id
        assert order.environment == expected
        assert json.loads(order.domains) == [DOMAIN]
