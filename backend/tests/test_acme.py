"""
ACME API Tests — /api/v2/acme/*

Comprehensive tests for all ACME-related endpoints:
- ACME Server: settings, stats, accounts, orders, history (10 routes)
- ACME Client: settings, proxy, orders, account registration (13 routes)
- ACME Domains: CRUD + resolve + test (7 routes)
- ACME Local Domains: CRUD (5 routes)

Uses shared conftest fixtures: app, client, auth_client, create_ca, create_cert.
"""
import pytest
import json
import os
import sys
import uuid
from tests.conftest import get_json, assert_success, assert_error, assert_refused
from services.acme.jws_problems import UNKNOWN_ACCOUNT
from tests.seeded_rows import delete_client_accounts

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CONTENT_JSON = 'application/json'

def post_json(client, url, data):
    return client.post(url, data=json.dumps(data), content_type=CONTENT_JSON)


def put_json(client, url, data):
    return client.put(url, data=json.dumps(data), content_type=CONTENT_JSON)


def patch_json(client, url, data):
    return client.patch(url, data=json.dumps(data), content_type=CONTENT_JSON)


# ============================================================
# Auth Required — all 35 endpoints must reject unauthenticated
# ============================================================

class TestAuthRequired:
    """All ACME endpoints must return 401 without authentication."""

    # --- ACME Server (10) ---
    def test_acme_settings_get_requires_auth(self, client):
        response = client.get('/api/v2/acme/settings')
        assert response.status_code == 401, response.data

    def test_acme_settings_patch_requires_auth(self, client):
        r = patch_json(client, '/api/v2/acme/settings', {'enabled': True})
        assert r.status_code == 401, r.data

    def test_acme_stats_requires_auth(self, client):
        response = client.get('/api/v2/acme/stats')
        assert response.status_code == 401, response.data

    def test_acme_accounts_list_requires_auth(self, client):
        response = client.get('/api/v2/acme/accounts')
        assert response.status_code == 401, response.data

    def test_acme_account_get_requires_auth(self, client):
        response = client.get('/api/v2/acme/accounts/1')
        assert response.status_code == 401, response.data

    def test_acme_account_delete_requires_auth(self, client):
        response = client.delete('/api/v2/acme/accounts/1')
        assert response.status_code == 401, response.data

    def test_acme_orders_list_requires_auth(self, client):
        response = client.get('/api/v2/acme/orders')
        assert response.status_code == 401, response.data

    def test_acme_account_orders_requires_auth(self, client):
        response = client.get('/api/v2/acme/accounts/1/orders')
        assert response.status_code == 401, response.data

    def test_acme_account_challenges_requires_auth(self, client):
        response = client.get('/api/v2/acme/accounts/1/challenges')
        assert response.status_code == 401, response.data

    def test_acme_history_requires_auth(self, client):
        response = client.get('/api/v2/acme/history')
        assert response.status_code == 401, response.data

    # --- ACME Client (13) ---
    def test_client_settings_get_requires_auth(self, client):
        response = client.get('/api/v2/acme/client/settings')
        assert response.status_code == 401, response.data

    def test_client_settings_patch_requires_auth(self, client):
        r = patch_json(client, '/api/v2/acme/client/settings', {'email': 'a@b.com'})
        assert r.status_code == 401, r.data

    def test_client_proxy_register_requires_auth(self, client):
        r = post_json(client, '/api/v2/acme/client/proxy/register', {'email': 'a@b.com'})
        assert r.status_code == 401, r.data

    def test_client_proxy_unregister_requires_auth(self, client):
        r = post_json(client, '/api/v2/acme/client/proxy/unregister', {})
        assert r.status_code == 401, r.data

    def test_client_orders_list_requires_auth(self, client):
        response = client.get('/api/v2/acme/client/orders')
        assert response.status_code == 401, response.data

    def test_client_order_get_requires_auth(self, client):
        response = client.get('/api/v2/acme/client/orders/1')
        assert response.status_code == 401, response.data

    def test_client_request_requires_auth(self, client):
        r = post_json(client, '/api/v2/acme/client/request', {'domains': ['example.com']})
        assert r.status_code == 401, r.data

    def test_client_order_verify_requires_auth(self, client):
        r = post_json(client, '/api/v2/acme/client/orders/1/verify', {})
        assert r.status_code == 401, r.data

    def test_client_order_status_requires_auth(self, client):
        response = client.get('/api/v2/acme/client/orders/1/status')
        assert response.status_code == 401, response.data

    def test_client_order_finalize_requires_auth(self, client):
        r = post_json(client, '/api/v2/acme/client/orders/1/finalize', {})
        assert r.status_code == 401, r.data

    def test_client_order_delete_requires_auth(self, client):
        response = client.delete('/api/v2/acme/client/orders/1')
        assert response.status_code == 401, response.data

    def test_client_order_renew_requires_auth(self, client):
        r = post_json(client, '/api/v2/acme/client/orders/1/renew', {})
        assert r.status_code == 401, r.data

    def test_client_account_register_requires_auth(self, client):
        r = post_json(client, '/api/v2/acme/client/account', {'email': 'a@b.com'})
        assert r.status_code == 401, r.data

    # --- ACME Domains (7) ---
    def test_domains_list_requires_auth(self, client):
        response = client.get('/api/v2/acme/domains')
        assert response.status_code == 401, response.data

    def test_domains_get_requires_auth(self, client):
        response = client.get('/api/v2/acme/domains/1')
        assert response.status_code == 401, response.data

    def test_domains_create_requires_auth(self, client):
        r = post_json(client, '/api/v2/acme/domains', {'domain': 'example.com'})
        assert r.status_code == 401, r.data

    def test_domains_update_requires_auth(self, client):
        r = put_json(client, '/api/v2/acme/domains/1', {'auto_approve': True})
        assert r.status_code == 401, r.data

    def test_domains_delete_requires_auth(self, client):
        response = client.delete('/api/v2/acme/domains/1')
        assert response.status_code == 401, response.data

    def test_domains_resolve_requires_auth(self, client):
        response = client.get('/api/v2/acme/domains/resolve?domain=test.com')
        assert response.status_code == 401, response.data

    def test_domains_test_requires_auth(self, client):
        r = post_json(client, '/api/v2/acme/domains/test', {'domain': 'test.com'})
        assert r.status_code == 401, r.data

    # --- ACME Local Domains (5) ---
    def test_local_domains_list_requires_auth(self, client):
        response = client.get('/api/v2/acme/local-domains')
        assert response.status_code == 401, response.data

    def test_local_domains_get_requires_auth(self, client):
        response = client.get('/api/v2/acme/local-domains/1')
        assert response.status_code == 401, response.data

    def test_local_domains_create_requires_auth(self, client):
        r = post_json(client, '/api/v2/acme/local-domains', {'domain': 'local.test'})
        assert r.status_code == 401, r.data

    def test_local_domains_update_requires_auth(self, client):
        r = put_json(client, '/api/v2/acme/local-domains/1', {'auto_approve': True})
        assert r.status_code == 401, r.data

    def test_local_domains_delete_requires_auth(self, client):
        response = client.delete('/api/v2/acme/local-domains/1')
        assert response.status_code == 401, response.data


# ============================================================
# ACME Server — Settings
# ============================================================

class TestAcmeServerSettings:
    """GET/PATCH /api/v2/acme/settings"""

    @pytest.fixture(autouse=True)
    def settings_put_back(self, app):
        """ACME left off, or issuing from a CA since deleted, fails the tests that follow."""
        from models import SystemConfig, db

        def rows():
            return SystemConfig.query.filter(SystemConfig.key.like('acme.%'))
        with app.app_context():
            before = {row.key: row.value for row in rows()}
        yield
        with app.app_context():
            for row in rows():
                if row.key in before:
                    row.value = before[row.key]
                else:
                    db.session.delete(row)
            db.session.commit()

    def test_get_settings_returns_dict(self, auth_client):
        r = auth_client.get('/api/v2/acme/settings')
        data = assert_success(r)
        assert isinstance(data, dict)
        assert 'enabled' in data
        assert 'issuing_ca_id' in data
        assert 'revoke_on_renewal' in data
        assert 'superseded_count' in data

    def test_get_settings_has_provider(self, auth_client):
        r = auth_client.get('/api/v2/acme/settings')
        data = assert_success(r)
        assert 'provider' in data

    def test_patch_settings_enable(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/settings', {'enabled': True})
        data = assert_success(r)
        assert data.get('enabled') is True

    def test_patch_settings_disable(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/settings', {'enabled': False})
        data = assert_success(r)
        assert data.get('enabled') is False

    def test_patch_settings_revoke_on_renewal(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/settings', {'revoke_on_renewal': True})
        data = assert_success(r)
        assert data.get('revoke_on_renewal') is True

    def test_patch_settings_set_issuing_ca(self, auth_client, create_ca):
        ca = create_ca(cn='ACME Issuing CA')
        r = patch_json(auth_client, '/api/v2/acme/settings',
                       {'issuing_ca_id': str(ca['id'])})
        assert_success(r)

    def test_patch_settings_takes_the_ca_id_as_the_interface_sends_it(self, app, auth_client, create_ca):
        # The page sends a number: the setting is saved as text and read back (#493)
        ca = create_ca(cn='ACME Issuing CA by number')
        assert_success(patch_json(auth_client, '/api/v2/acme/settings', {'issuing_ca_id': ca['id']}))
        data = assert_success(auth_client.get('/api/v2/acme/settings'))
        assert data['issuing_ca_id'] == str(ca['id'])
        assert data['issuing_ca_name']

    def test_patch_settings_empty_body(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/settings', {})
        assert_success(r)

    def test_get_settings_after_update_reflects_change(self, auth_client):
        patch_json(auth_client, '/api/v2/acme/settings', {'enabled': True})
        r = auth_client.get('/api/v2/acme/settings')
        data = assert_success(r)
        assert data['enabled'] is True

    def test_get_settings_exposes_configured_public_acme_base_url(self, app, auth_client, set_acme_public_config):
        set_acme_public_config('acme.ucm.example.com', '9443')
        data = assert_success(auth_client.get('/api/v2/acme/settings'))
        assert data['acme_public_base_url'] == 'https://acme.ucm.example.com:9443/acme'


# ============================================================
# ACME Server — Stats
# ============================================================

class TestAcmeServerStats:
    """GET /api/v2/acme/stats"""

    def test_stats_returns_dict(self, auth_client):
        r = auth_client.get('/api/v2/acme/stats')
        data = assert_success(r)
        assert isinstance(data, dict)

    def test_stats_has_expected_fields(self, auth_client):
        r = auth_client.get('/api/v2/acme/stats')
        data = assert_success(r)
        for key in ('total_orders', 'pending_orders', 'valid_orders',
                     'invalid_orders', 'active_accounts'):
            assert key in data
            assert isinstance(data[key], int)

    def test_stats_values_non_negative(self, auth_client):
        r = auth_client.get('/api/v2/acme/stats')
        data = assert_success(r)
        for key in ('total_orders', 'pending_orders', 'valid_orders',
                     'invalid_orders', 'active_accounts'):
            assert data[key] >= 0


# ============================================================
# ACME Server — Accounts
# ============================================================

class TestAcmeServerAccounts:
    """GET/DELETE /api/v2/acme/accounts/*"""

    def test_list_accounts_returns_list(self, auth_client):
        r = auth_client.get('/api/v2/acme/accounts')
        data = assert_success(r)
        assert isinstance(data, list)

    def test_get_account_not_found(self, auth_client):
        r = auth_client.get('/api/v2/acme/accounts/999999')
        assert_error(r, 404)

    def test_delete_account_not_found(self, auth_client):
        r = auth_client.delete('/api/v2/acme/accounts/999999')
        assert_error(r, 404)


# ============================================================
# ACME Server — Orders
# ============================================================

class TestAcmeServerOrders:
    """GET /api/v2/acme/orders, /accounts/<id>/orders, /accounts/<id>/challenges"""

    def test_list_orders_returns_items_and_meta(self, auth_client):
        r = auth_client.get('/api/v2/acme/orders')
        data = assert_success(r)
        assert isinstance(data['items'], list)
        assert set(data['meta']) == {'page', 'per_page', 'total', 'states'}

    def test_list_orders_counts_each_status_whatever_the_status_asked(self, app, auth_client):
        from datetime import timedelta
        from models import AcmeAccount, AcmeOrder, db
        from utils.datetime_utils import utc_now
        tag = uuid.uuid4().hex[:10]
        with app.app_context():
            account = AcmeAccount(account_id=f'st-{tag}', jwk='{}', jwk_thumbprint=f'st-{tag}', status='valid')
            db.session.add(account)
            db.session.flush()
            for i, (status, domain) in enumerate([('pending', tag), ('pending', tag), ('valid', tag), ('invalid', 'other')]):
                db.session.add(AcmeOrder(order_id=f'st-{tag}-{i}', account_id=account.account_id, status=status,
                                         identifiers=json.dumps([{'type': 'dns', 'value': f'{i}.{domain}.example.com'}]),
                                         expires=utc_now() + timedelta(days=1)))
            db.session.commit()
        try:
            data = assert_success(auth_client.get(f'/api/v2/acme/orders?domain={tag}&status=valid&per_page=1'))
            assert data['meta']['total'] == 1
            assert data['meta']['states'] == {'pending': 2, 'valid': 1}
        finally:
            with app.app_context():
                AcmeOrder.query.filter(AcmeOrder.order_id.like(f'st-{tag}-%')).delete(synchronize_session=False)
                AcmeAccount.query.filter_by(account_id=f'st-{tag}').delete()
                db.session.commit()

    def test_list_orders_with_status_filter(self, auth_client):
        r = auth_client.get('/api/v2/acme/orders?status=pending')
        data = assert_success(r)
        assert isinstance(data['items'], list)

    def test_list_orders_invalid_status_returns_empty(self, auth_client):
        r = auth_client.get('/api/v2/acme/orders?status=nonexistent')
        data = assert_success(r)
        assert data['items'] == []
        assert data['meta']['total'] == 0

    def test_account_orders_not_found(self, auth_client):
        r = auth_client.get('/api/v2/acme/accounts/999999/orders')
        assert r.status_code == 404

    def test_account_challenges_not_found(self, auth_client):
        r = auth_client.get('/api/v2/acme/accounts/999999/challenges')
        assert r.status_code == 404


# ============================================================
# ACME Server — History
# ============================================================

class TestAcmeServerHistory:
    """GET /api/v2/acme/history"""

    def test_history_returns_list(self, auth_client):
        r = auth_client.get('/api/v2/acme/history')
        body = get_json(r)
        assert r.status_code == 200
        assert isinstance(body.get('data', []), list)

    def test_history_has_meta(self, auth_client):
        r = auth_client.get('/api/v2/acme/history')
        body = get_json(r)
        meta = body.get('meta', {})
        assert 'total' in meta
        assert 'page' in meta
        assert 'per_page' in meta

    def test_history_pagination(self, auth_client):
        r = auth_client.get('/api/v2/acme/history?page=1&per_page=10')
        body = get_json(r)
        assert r.status_code == 200
        assert body.get('meta', {}).get('per_page') == 10

    def test_history_source_filter_acme(self, auth_client):
        r = auth_client.get('/api/v2/acme/history?source=acme')
        assert r.status_code == 200

    def test_history_source_filter_letsencrypt(self, auth_client):
        r = auth_client.get('/api/v2/acme/history?source=letsencrypt')
        assert r.status_code == 200

    def test_history_source_filter_external_acme_includes_ca_label(self, app, auth_client):
        import uuid
        from models import Certificate, AcmeClientAccount, AcmeClientOrder, db

        with app.app_context():
            account = AcmeClientAccount(
                directory_url=f'https://actalis-{uuid.uuid4()}.example/directory',
                label='Actalis Test',
                email='ops@example.com',
            )
            cert = Certificate(
                refid=str(uuid.uuid4()),
                descr='actalis-history.example.com',
                subject_cn='actalis-history.example.com',
                subject='CN=actalis-history.example.com',
                issuer='CN=Actalis Test CA',
                serial_number='123456',
                source='acme_client',
            )
            db.session.add_all([account, cert])
            db.session.flush()
            order = AcmeClientOrder(
                domains='["actalis-history.example.com"]',
                environment='production',
                challenge_type='dns-01',
                status='valid',
                certificate_id=cert.id,
                acme_client_account_id=account.id,
                is_proxy_order=True,
            )
            db.session.add(order)
            db.session.commit()
            cert_id = cert.id

        r = auth_client.get('/api/v2/acme/history?source=acme_client&per_page=100')
        assert r.status_code == 200
        row = next(item for item in get_json(r)['data'] if item['id'] == cert_id)
        assert row['source'] == 'acme_client'
        assert row['ca_account_label'] == 'Actalis Test'
        assert row['issuer'] == 'Actalis Test CA'

    def test_history_source_filter_all(self, auth_client):
        r = auth_client.get('/api/v2/acme/history?source=all')
        assert r.status_code == 200

    def test_history_invalid_source_defaults_to_all(self, auth_client):
        r = auth_client.get('/api/v2/acme/history?source=invalid')
        assert r.status_code == 200

    def test_history_per_page_capped_at_100(self, auth_client):
        r = auth_client.get('/api/v2/acme/history?per_page=999')
        body = get_json(r)
        assert body.get('meta', {}).get('per_page') <= 100


# ============================================================
# ACME Client — Settings
# ============================================================

class TestAcmeClientSettings:
    """GET/PATCH /api/v2/acme/client/settings"""

    @pytest.fixture(autouse=True)
    def _clear_proxy_account_link(self, app):
        from models import db, SystemConfig
        from services.acme.acme_proxy_account import PROXY_ACCOUNT_ID_KEY
        settings = SystemConfig.key.like('acme.client.%') | SystemConfig.key.like('acme.proxy.%')
        with app.app_context():
            SystemConfig.query.filter_by(key=PROXY_ACCOUNT_ID_KEY).delete()
            db.session.commit()
            saved = {row.key: (row.value, row.encrypted, row.description)
                     for row in SystemConfig.query.filter(settings)}
        yield
        # The PATCHed settings outlive the test otherwise (proxy_verify_ssl=False above all)
        with app.app_context():
            SystemConfig.query.filter(settings).delete(synchronize_session=False)
            for key, (value, encrypted, description) in saved.items():
                db.session.add(SystemConfig(key=key, value=value, encrypted=encrypted,
                                            description=description))
            db.session.commit()

    def test_get_client_settings(self, auth_client):
        r = auth_client.get('/api/v2/acme/client/settings')
        data = assert_success(r)
        assert isinstance(data, dict)
        assert 'environment' in data
        assert 'renewal_enabled' in data
        assert 'renewal_days' in data
        assert 'verify_ssl' in data
        assert 'proxy_verify_ssl' in data

    def test_get_client_settings_has_account_flags(self, auth_client):
        r = auth_client.get('/api/v2/acme/client/settings')
        data = assert_success(r)
        assert 'has_staging_account' in data
        assert 'has_production_account' in data

    def test_patch_client_settings_email(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'email': 'test@example.com'})
        assert_success(r)

    def test_patch_client_settings_environment_staging(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'environment': 'staging'})
        assert_success(r)

    def test_patch_client_settings_environment_production(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'environment': 'production'})
        assert_success(r)

    def test_patch_client_settings_invalid_environment(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'environment': 'invalid'})
        assert_error(r, 400)

    def test_patch_client_settings_renewal_enabled(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'renewal_enabled': True})
        assert_success(r)

    def test_patch_client_settings_renewal_days_valid(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'renewal_days': 30})
        assert_success(r)

    def test_patch_client_settings_renewal_days_too_low(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'renewal_days': 0})
        assert_error(r, 400)

    def test_patch_client_settings_renewal_days_too_high(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'renewal_days': 61})
        assert_error(r, 400)

    def test_client_settings_has_dns_propagation_timeout(self, auth_client):
        data = assert_success(auth_client.get('/api/v2/acme/client/settings'))
        assert 'dns_propagation_timeout' in data
        assert isinstance(data['dns_propagation_timeout'], int)

    def test_patch_dns_propagation_timeout_valid(self, auth_client):
        assert_success(patch_json(auth_client, '/api/v2/acme/client/settings',
                                  {'dns_propagation_timeout': 300}))
        data = assert_success(auth_client.get('/api/v2/acme/client/settings'))
        assert data['dns_propagation_timeout'] == 300

    def test_patch_dns_propagation_timeout_out_of_range(self, auth_client):
        assert_error(patch_json(auth_client, '/api/v2/acme/client/settings',
                                {'dns_propagation_timeout': 99999}), 400)

    def test_client_settings_has_debug_logging(self, auth_client):
        data = assert_success(auth_client.get('/api/v2/acme/client/settings'))
        assert 'debug_logging' in data
        assert isinstance(data['debug_logging'], bool)

    def test_patch_debug_logging(self, auth_client):
        assert_success(patch_json(auth_client, '/api/v2/acme/client/settings',
                                  {'debug_logging': True}))
        data = assert_success(auth_client.get('/api/v2/acme/client/settings'))
        assert data['debug_logging'] is True
        assert_success(patch_json(auth_client, '/api/v2/acme/client/settings',
                                  {'debug_logging': False}))
        data2 = assert_success(auth_client.get('/api/v2/acme/client/settings'))
        assert data2['debug_logging'] is False

    def test_patch_client_settings_empty_body_rejected(self, auth_client):
        r = auth_client.patch('/api/v2/acme/client/settings',
                              data=None, content_type=CONTENT_JSON)
        assert r.status_code in (400, 200)

    def test_patch_client_settings_verify_ssl(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'verify_ssl': False})
        assert_success(r)
        r2 = auth_client.get('/api/v2/acme/client/settings')
        data2 = assert_success(r2)
        assert data2['verify_ssl'] is False

    def test_patch_client_settings_proxy_verify_ssl(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'proxy_verify_ssl': False})
        assert_success(r)
        r2 = auth_client.get('/api/v2/acme/client/settings')
        data2 = assert_success(r2)
        assert data2['proxy_verify_ssl'] is False

    def test_patch_client_settings_verify_ssl_rejects_invalid(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'verify_ssl': 'not-bool'})
        assert_error(r, 400)

    def test_patch_client_settings_proxy_verify_ssl_rejects_invalid(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'proxy_verify_ssl': 'not-bool'})
        assert_error(r, 400)

    def test_patch_client_settings_proxy_upstream_url(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'proxy_upstream_url': 'https://acme-v02.api.letsencrypt.org/directory'})
        data = assert_success(r)
        # Verify the value persists
        r2 = auth_client.get('/api/v2/acme/client/settings')
        data2 = assert_success(r2)
        assert data2['proxy_upstream_url'] == 'https://acme-v02.api.letsencrypt.org/directory'

    def test_patch_client_settings_proxy_upstream_url_rejects_http(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'proxy_upstream_url': 'http://insecure.example.com/directory'})
        assert_error(r, 400)

    def test_patch_client_settings_proxy_upstream_url_accepts_empty(self, auth_client):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'proxy_upstream_url': ''})
        assert_success(r)
        # Restore a valid URL so downstream proxy protocol tests don't break
        patch_json(auth_client, '/api/v2/acme/client/settings',
                   {'proxy_upstream_url': 'https://acme-staging-v02.api.letsencrypt.org/directory'})

    def test_get_client_settings_has_proxy_upstream_url(self, auth_client):
        r = auth_client.get('/api/v2/acme/client/settings')
        data = assert_success(r)
        assert 'proxy_upstream_url' in data
        assert 'proxy_acme_account_id' in data

    @pytest.fixture
    def linked_proxy_account(self, app):
        """The proxy's EAB lives on the CA account it uses."""
        from models import db, SystemConfig, AcmeClientAccount
        from services.acme.acme_proxy_account import PROXY_ACCOUNT_ID_KEY
        with app.app_context():
            acct = AcmeClientAccount(directory_url='https://proxy-eab-test.example/directory',
                                     label='Proxy EAB test', email='ops@example.com')
            db.session.add(acct)
            db.session.commit()
            acct_id = acct.id
            db.session.add(SystemConfig(key=PROXY_ACCOUNT_ID_KEY, value=str(acct_id)))
            db.session.commit()
        yield acct_id
        with app.app_context():
            SystemConfig.query.filter_by(key=PROXY_ACCOUNT_ID_KEY).delete()
            delete_client_accounts(AcmeClientAccount.query.filter_by(id=acct_id))
            db.session.commit()

    def test_patch_proxy_eab_kid(self, auth_client, linked_proxy_account):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'proxy_eab_kid': 'test-kid-123'})
        assert_success(r)
        r2 = auth_client.get('/api/v2/acme/client/settings')
        data2 = assert_success(r2)
        assert data2['proxy_eab_kid'] == 'test-kid-123'

    def test_patch_proxy_eab_hmac_key(self, auth_client, linked_proxy_account):
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'proxy_eab_hmac_key': 'dGVzdC1obWFjLWtleQ'})
        assert_success(r)
        r2 = auth_client.get('/api/v2/acme/client/settings')
        data2 = assert_success(r2)
        assert data2['proxy_eab_hmac_key_set'] is True

    def test_patch_proxy_eab_clear(self, auth_client, linked_proxy_account):
        patch_json(auth_client, '/api/v2/acme/client/settings',
                   {'proxy_eab_kid': 'temp-kid', 'proxy_eab_hmac_key': 'temp-hmac'})
        r = patch_json(auth_client, '/api/v2/acme/client/settings',
                       {'proxy_eab_kid': '', 'proxy_eab_hmac_key': ''})
        assert_success(r)
        r2 = auth_client.get('/api/v2/acme/client/settings')
        data2 = assert_success(r2)
        assert data2['proxy_eab_kid'] is None
        assert data2['proxy_eab_hmac_key_set'] is False

    def test_get_client_settings_has_proxy_eab_fields(self, auth_client):
        r = auth_client.get('/api/v2/acme/client/settings')
        data = assert_success(r)
        assert 'proxy_eab_kid' in data
        assert 'proxy_eab_hmac_key_set' in data

    def test_get_client_settings_exposes_configured_public_acme_urls(self, app, auth_client, set_acme_public_config):
        set_acme_public_config('acme.ucm.example.com', '8443')
        data = assert_success(auth_client.get('/api/v2/acme/client/settings'))
        assert data['acme_public_base_url'] == 'https://acme.ucm.example.com:8443/acme'
        assert data['acme_proxy_public_base_url'] == 'https://acme.ucm.example.com:8443/acme/proxy'


# ============================================================
# ACME Client — Proxy
# ============================================================

class TestAcmeClientProxy:
    """POST /api/v2/acme/client/proxy/register|unregister"""

    @pytest.fixture(autouse=True)
    def _clean_proxy_config(self, app):
        from models import db, SystemConfig, AcmeClientAccount
        from services.acme.acme_proxy_account import PROXY_ACCOUNT_ID_KEY
        with app.app_context():
            SystemConfig.query.filter_by(key=PROXY_ACCOUNT_ID_KEY).delete()
            SystemConfig.query.filter_by(key='acme.proxy_email').delete()
            db.session.commit()
        yield

    def test_proxy_register(self, auth_client, app):
        from unittest.mock import patch
        from models import db, AcmeClientAccount, SystemConfig
        from services.acme.acme_proxy_account import PROXY_ACCOUNT_ID_KEY

        custom_dir = 'https://proxy-reg-test.example/directory'
        with app.app_context():
            SystemConfig.query.filter_by(key=PROXY_ACCOUNT_ID_KEY).delete()
            delete_client_accounts(AcmeClientAccount.query.filter_by(directory_url=custom_dir))
            db.session.commit()
            acct = AcmeClientAccount(
                directory_url=custom_dir,
                label='Proxy Reg',
                email='proxy@example.com',
            )
            db.session.add(acct)
            db.session.commit()
            account_id = acct.id
            db.session.add(SystemConfig(
                key=PROXY_ACCOUNT_ID_KEY,
                value=str(account_id),
                description='test',
            ))
            db.session.commit()

        with patch(
            'services.acme.acme_client_service.AcmeClientService.register_account',
            return_value=(True, 'ok', 'https://example.com/acct/1'),
        ):
            r = post_json(
                auth_client,
                '/api/v2/acme/client/proxy/register',
                {'email': 'proxy@example.com', 'acme_account_id': account_id},
            )
            data = assert_success(r)
            assert data['registered'] is True
            assert data['email'] == 'proxy@example.com'
            assert data['acme_account_id'] == account_id
            assert 'account_url' in data

    def test_proxy_register_missing_email(self, auth_client, app):
        # The proxy account is the test's own, without an email: any other account of the
        # session (a default one with a contact) would otherwise be registered upstream.
        from models import db, AcmeClientAccount, SystemConfig
        from services.acme.acme_proxy_account import PROXY_ACCOUNT_ID_KEY

        with app.app_context():
            SystemConfig.query.filter_by(key=PROXY_ACCOUNT_ID_KEY).delete()
            acct = AcmeClientAccount(directory_url='https://proxy-noemail-test.example/directory',
                                     label='Proxy no email', email='')
            db.session.add(acct)
            db.session.commit()
            account_id = acct.id
        try:
            r = post_json(auth_client, '/api/v2/acme/client/proxy/register', {'acme_account_id': account_id})
            assert_error(r, 400)
        finally:
            with app.app_context():
                db.session.rollback()
                delete_client_accounts(AcmeClientAccount.query.filter_by(id=account_id))
                db.session.commit()

    def test_proxy_register_empty_email(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/client/proxy/register', {'email': ''})
        assert_error(r, 400)

    def test_proxy_register_rejects_invalid_email_format(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/client/proxy/register',
                      {'email': 'not-an-email'})
        assert_error(r, 400)

    def test_proxy_register_rejects_local_tld(self, auth_client):
        """Issue #68: .local/.lan/.internal TLDs are not in Public Suffix List
        — Let's Encrypt rejects them. Block server-side to give immediate feedback."""
        for bad in ['admin@server.local', 'admin@host.lan', 'admin@app.internal',
                    'admin@ucm.home', 'admin@test.corp']:
            r = post_json(auth_client, '/api/v2/acme/client/proxy/register',
                          {'email': bad})
            assert_error(r, 400)

    def test_proxy_unregister(self, auth_client, app):
        from unittest.mock import patch
        from models import db, AcmeClientAccount, SystemConfig
        from services.acme.acme_proxy_account import PROXY_ACCOUNT_ID_KEY

        custom_dir = 'https://proxy-unreg-test.example/directory'
        with app.app_context():
            SystemConfig.query.filter_by(key=PROXY_ACCOUNT_ID_KEY).delete()
            delete_client_accounts(AcmeClientAccount.query.filter_by(directory_url=custom_dir))
            db.session.commit()
            acct = AcmeClientAccount(
                directory_url=custom_dir,
                label='Proxy Unreg',
                email='unreg@example.com',
                account_url='https://example.com/acct/2',
            )
            db.session.add(acct)
            db.session.commit()
            account_id = acct.id
            db.session.add(SystemConfig(
                key=PROXY_ACCOUNT_ID_KEY,
                value=str(account_id),
                description='test',
            ))
            db.session.commit()

        with patch(
            'services.acme.acme_client_service.AcmeClientService.register_account',
            return_value=(True, 'ok', 'https://example.com/acct/2'),
        ):
            post_json(
                auth_client,
                '/api/v2/acme/client/proxy/register',
                {'email': 'unreg@example.com', 'acme_account_id': account_id},
            )
        r = post_json(
            auth_client,
            '/api/v2/acme/client/proxy/unregister',
            {'acme_account_id': account_id},
        )
        data = assert_success(r)
        assert data['registered'] is False

    def test_proxy_unregister_when_not_registered(self, auth_client, app):
        from models import db, AcmeClientAccount, SystemConfig
        from services.acme.acme_proxy_account import PROXY_ACCOUNT_ID_KEY

        with app.app_context():
            acct = AcmeClientAccount(
                directory_url='https://proxy-idempotent-unreg.example/directory',
                label='Idempotent',
                email='ops@example.com',
            )
            db.session.add(acct)
            db.session.commit()
            account_id = acct.id
            db.session.add(SystemConfig(
                key=PROXY_ACCOUNT_ID_KEY,
                value=str(account_id),
                description='test',
            ))
            db.session.commit()

        post_json(
            auth_client,
            '/api/v2/acme/client/proxy/unregister',
            {'acme_account_id': account_id},
        )
        r =         post_json(
            auth_client,
            '/api/v2/acme/client/proxy/unregister',
            {'acme_account_id': account_id},
        )
        assert_success(r)

        with app.app_context():
            SystemConfig.query.filter_by(key=PROXY_ACCOUNT_ID_KEY).delete()
            db.session.commit()


class TestAcmeProxyEmailValidation:
    """Unit tests for AcmeProxyService email / contact resolution (issue #68)"""

    def test_public_email_accepted(self):
        from services.acme.acme_proxy_service import AcmeProxyService
        assert AcmeProxyService._is_public_email_domain('admin@example.com') is True
        assert AcmeProxyService._is_public_email_domain('foo@bar.co.uk') is True

    def test_private_tlds_rejected(self):
        from services.acme.acme_proxy_service import AcmeProxyService
        for bad in ['admin@host.local', 'admin@host.lan', 'admin@host.internal',
                    'admin@host.home', 'admin@host.corp', 'admin@host.localhost',
                    'admin@host.test', 'admin@host.invalid']:
            assert AcmeProxyService._is_public_email_domain(bad) is False, bad

    def test_malformed_email_rejected(self):
        from services.acme.acme_proxy_service import AcmeProxyService
        for bad in ['', 'no-at-sign', '@nodomain', 'no-tld@host', None]:
            assert AcmeProxyService._is_public_email_domain(bad) is False


# ============================================================
# ACME Client — Orders
# ============================================================

class TestAcmeClientOrders:
    """ACME client order endpoints"""

    def test_list_client_orders_empty(self, auth_client):
        r = auth_client.get('/api/v2/acme/client/orders')
        data = assert_success(r)
        assert isinstance(data, list)

    def test_list_client_orders_with_status_filter(self, auth_client):
        r = auth_client.get('/api/v2/acme/client/orders?status=pending')
        data = assert_success(r)
        assert isinstance(data, list)

    def test_list_client_orders_with_environment_filter(self, auth_client):
        r = auth_client.get('/api/v2/acme/client/orders?environment=staging')
        data = assert_success(r)
        assert isinstance(data, list)

    def test_get_client_order_not_found(self, auth_client):
        r = auth_client.get('/api/v2/acme/client/orders/999999')
        assert_error(r, 404)

    def test_delete_client_order_not_found(self, auth_client):
        r = auth_client.delete('/api/v2/acme/client/orders/999999')
        assert_error(r, 404)

    def test_verify_client_order_not_found(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/client/orders/999999/verify', {})
        assert_error(r, 404)

    def test_status_client_order_not_found(self, auth_client):
        r = auth_client.get('/api/v2/acme/client/orders/999999/status')
        assert_error(r, 404)

    def test_finalize_client_order_not_found(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/client/orders/999999/finalize', {})
        assert_error(r, 404)

    def test_renew_client_order_not_found(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/client/orders/999999/renew', {})
        assert_error(r, 404)


# ============================================================
# ACME Client — Request Certificate Validation
# ============================================================

class TestAcmeClientRequestValidation:
    """POST /api/v2/acme/client/request — input validation"""

    def test_request_empty_body(self, auth_client):
        r = auth_client.post('/api/v2/acme/client/request',
                             data=None, content_type=CONTENT_JSON)
        assert r.status_code == 400

    def test_request_no_domains(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/client/request',
                      {'domains': [], 'email': 'a@b.com'})
        assert_error(r, 400)

    def test_request_missing_domains_key(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/client/request',
                      {'email': 'a@b.com'})
        assert_error(r, 400)

    def test_request_invalid_domain_too_short(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/client/request',
                      {'domains': ['ab'], 'email': 'a@b.com',
                       'challenge_type': 'dns-01', 'environment': 'staging'})
        assert_error(r, 400)

    def test_request_invalid_challenge_type(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/client/request',
                      {'domains': ['example.com'], 'email': 'a@b.com',
                       'challenge_type': 'invalid-01', 'environment': 'staging'})
        assert_error(r, 400)

    def test_request_invalid_environment(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/client/request',
                      {'domains': ['example.com'], 'email': 'a@b.com',
                       'challenge_type': 'dns-01', 'environment': 'invalid'})
        assert_error(r, 400)

    def test_request_wildcard_requires_dns01(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/client/request',
                      {'domains': ['*.example.com'], 'email': 'a@b.com',
                       'challenge_type': 'http-01', 'environment': 'staging'})
        assert_error(r, 400)

    def test_request_missing_email_no_default(self, auth_client):
        # Clear email setting first
        patch_json(auth_client, '/api/v2/acme/client/settings', {'email': ''})
        r = post_json(auth_client, '/api/v2/acme/client/request',
                      {'domains': ['example.com'],
                       'challenge_type': 'dns-01', 'environment': 'staging'})
        assert_refused(r, 400, 'Email is required. Set it in settings or provide in request.')

    def test_request_dns_provider_not_found(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/client/request',
                      {'domains': ['example.com'], 'email': 'a@b.com',
                       'challenge_type': 'dns-01', 'environment': 'staging',
                       'dns_provider_id': 999999})
        assert_refused(r, 404, 'DNS provider not found')


# ============================================================
# ACME Client — Account Registration Validation
# ============================================================

class TestAcmeClientAccountRegistration:
    """POST /api/v2/acme/client/account"""

    def test_register_account_empty_body(self, auth_client):
        r = auth_client.post('/api/v2/acme/client/account',
                             data=None, content_type=CONTENT_JSON)
        assert_error(r, 400)

    def test_register_account_missing_email(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/client/account',
                      {'environment': 'staging'})
        assert_error(r, 400)

    def test_register_account_invalid_environment(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/client/account',
                      {'email': 'a@b.com', 'environment': 'invalid'})
        assert_error(r, 400)

    @pytest.fixture
    def directory(self, app, monkeypatch):
        """The ACME server's answer to a registration, set by the test: no network."""
        from types import SimpleNamespace
        from models import SystemConfig, db
        import api.v2.acme_client.account as account
        answer = {}

        class _Client:
            account = SimpleNamespace(label='fake', directory_url='https://acme.test/dir')

            def register_account(self, email, chosen=None):
                answer['email'] = email
                return answer['result']

        monkeypatch.setattr(account.AcmeClientService, 'for_issuance',
                            classmethod(lambda cls, environment=None: _Client()))
        with app.app_context():
            row = SystemConfig.query.filter_by(key='acme.client.email').first()
            before = row.value if row else None
        yield answer
        with app.app_context():
            row = SystemConfig.query.filter_by(key='acme.client.email').first()
            if row and before is None:
                db.session.delete(row)
            elif row:
                row.value = before
            db.session.commit()

    def _stored_email(self, app):
        from models import SystemConfig
        with app.app_context():
            row = SystemConfig.query.filter_by(key='acme.client.email').first()
            return row.value if row else None

    def test_register_account_valid_staging(self, app, auth_client, directory):
        directory['result'] = (True, 'Account registered', 'https://acme.test/acct/7')
        r = post_json(auth_client, '/api/v2/acme/client/account',
                      {'email': 'registered@acme.test', 'environment': 'staging'})
        assert assert_success(r) == {'account_url': 'https://acme.test/acct/7'}
        assert directory['email'] == 'registered@acme.test'
        assert self._stored_email(app) == 'registered@acme.test'

    def test_register_account_refused_by_the_server(self, app, auth_client, directory):
        directory['result'] = (False, 'contact email has forbidden domain', None)
        before = self._stored_email(app)
        r = post_json(auth_client, '/api/v2/acme/client/account',
                      {'email': 'refused@acme.test', 'environment': 'staging'})
        assert_refused(r, 400, 'contact email has forbidden domain')
        assert self._stored_email(app) == before


# ============================================================
# ACME Domains — CRUD
# ============================================================

class TestAcmeDomainsCRUD:
    """CRUD operations for /api/v2/acme/domains"""

    def test_list_domains_empty(self, auth_client):
        r = auth_client.get('/api/v2/acme/domains')
        data = assert_success(r)
        assert isinstance(data, list)

    def test_create_domain_missing_body(self, auth_client):
        r = auth_client.post('/api/v2/acme/domains',
                             data=None, content_type=CONTENT_JSON)
        assert_error(r, 400)

    def test_create_domain_missing_domain_field(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/domains',
                      {'dns_provider_id': 1})
        assert_error(r, 400)

    def test_create_domain_missing_dns_provider(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/domains',
                      {'domain': 'test-missing-provider.example.com'})
        assert_error(r, 400)

    def test_create_domain_dns_provider_not_found(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/domains',
                      {'domain': 'test-provider-nf.example.com', 'dns_provider_id': 999999})
        assert_error(r, 404)

    def test_create_domain_invalid_format(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/domains',
                      {'domain': 'not-valid', 'dns_provider_id': 1})
        # Will fail on provider or domain validation
        assert r.status_code in (400, 404)

    def test_get_domain_not_found(self, auth_client):
        r = auth_client.get('/api/v2/acme/domains/999999')
        assert r.status_code == 404

    def test_update_domain_not_found(self, auth_client):
        r = put_json(auth_client, '/api/v2/acme/domains/999999',
                     {'auto_approve': False})
        assert r.status_code == 404

    def test_delete_domain_not_found(self, auth_client):
        r = auth_client.delete('/api/v2/acme/domains/999999')
        assert r.status_code == 404

    def test_update_domain_empty_body(self, auth_client):
        r = put_json(auth_client, '/api/v2/acme/domains/999999', {})
        # 404 because domain doesn't exist, not 400
        assert r.status_code in (400, 404)

    def test_create_domain_with_invalid_ca(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/domains',
                      {'domain': 'invalid-ca.example.com',
                       'dns_provider_id': 1,
                       'issuing_ca_id': 999999})
        # Either provider or CA not found
        assert r.status_code in (404, 400)


# ============================================================
# ACME Domains — Resolve
# ============================================================

class TestAcmeDomainsResolve:
    """GET /api/v2/acme/domains/resolve"""

    def test_resolve_missing_domain_param(self, auth_client):
        r = auth_client.get('/api/v2/acme/domains/resolve')
        assert_error(r, 400)

    def test_resolve_empty_domain_param(self, auth_client):
        r = auth_client.get('/api/v2/acme/domains/resolve?domain=')
        assert_error(r, 400)

    def test_resolve_unregistered_domain(self, auth_client):
        r = auth_client.get('/api/v2/acme/domains/resolve?domain=unregistered.example.org')
        assert_error(r, 404)


# ============================================================
# ACME Domains — Test
# ============================================================

class TestAcmeDomainsTest:
    """POST /api/v2/acme/domains/test"""

    def test_domain_test_missing_body(self, auth_client):
        r = auth_client.post('/api/v2/acme/domains/test',
                             data=None, content_type=CONTENT_JSON)
        assert_error(r, 400)

    def test_domain_test_missing_domain(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/domains/test', {})
        assert_error(r, 400)

    def test_domain_test_empty_domain(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/domains/test', {'domain': ''})
        assert_error(r, 400)

    def test_domain_test_provider_not_found(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/domains/test',
                      {'domain': 'test.example.com', 'dns_provider_id': 999999})
        assert_error(r, 404)

    def test_domain_test_no_provider_for_domain(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/domains/test',
                      {'domain': 'noconfig.example.com'})
        assert_error(r, 404)


# ============================================================
# ACME Local Domains — CRUD
# ============================================================

class TestAcmeLocalDomainsCRUD:
    """CRUD operations for /api/v2/acme/local-domains"""

    def test_list_local_domains_empty(self, auth_client):
        r = auth_client.get('/api/v2/acme/local-domains')
        data = assert_success(r)
        assert isinstance(data, list)

    def test_create_local_domain_missing_body(self, auth_client):
        r = auth_client.post('/api/v2/acme/local-domains',
                             data=None, content_type=CONTENT_JSON)
        assert_error(r, 400)

    def test_create_local_domain_missing_domain(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'issuing_ca_id': 1})
        assert_error(r, 400)

    def test_create_local_domain_missing_ca(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'domain': 'local-no-ca.example.com'})
        assert_error(r, 400)

    def test_create_local_domain_ca_not_found(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'domain': 'local-bad-ca.example.com', 'issuing_ca_id': 999999})
        assert_error(r, 404)

    def test_create_local_domain_invalid_format(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'domain': 'not-valid', 'issuing_ca_id': 1})
        # Either 400 (invalid format) or 404 (CA not found)
        assert r.status_code in (400, 404)

    def test_create_local_domain_success(self, auth_client, create_ca):
        ca = create_ca(cn='Local Domain Test CA')
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'domain': 'local-test.example.com',
                       'issuing_ca_id': ca['id']})
        data = assert_success(r, status=201)
        assert data['domain'] == 'local-test.example.com'
        assert data['issuing_ca_id'] == ca['id']
        assert 'id' in data

    def test_get_local_domain_success(self, auth_client, create_ca):
        ca = create_ca(cn='Local Get CA')
        cr = post_json(auth_client, '/api/v2/acme/local-domains',
                       {'domain': 'local-get.example.com',
                        'issuing_ca_id': ca['id']})
        created = assert_success(cr, status=201)
        r = auth_client.get(f'/api/v2/acme/local-domains/{created["id"]}')
        data = assert_success(r)
        assert data['domain'] == 'local-get.example.com'

    def test_get_local_domain_not_found(self, auth_client):
        r = auth_client.get('/api/v2/acme/local-domains/999999')
        assert r.status_code == 404

    def test_update_local_domain_success(self, auth_client, create_ca):
        ca = create_ca(cn='Local Update CA')
        cr = post_json(auth_client, '/api/v2/acme/local-domains',
                       {'domain': 'local-update.example.com',
                        'issuing_ca_id': ca['id'],
                        'auto_approve': True})
        created = assert_success(cr, status=201)

        r = put_json(auth_client, f'/api/v2/acme/local-domains/{created["id"]}',
                     {'auto_approve': False})
        data = assert_success(r)
        assert data['auto_approve'] is False

    def test_update_local_domain_change_ca(self, auth_client, create_ca):
        ca1 = create_ca(cn='Local CA Switch A')
        ca2 = create_ca(cn='Local CA Switch B')
        cr = post_json(auth_client, '/api/v2/acme/local-domains',
                       {'domain': 'local-switch-ca.example.com',
                        'issuing_ca_id': ca1['id']})
        created = assert_success(cr, status=201)

        r = put_json(auth_client, f'/api/v2/acme/local-domains/{created["id"]}',
                     {'issuing_ca_id': ca2['id']})
        data = assert_success(r)
        assert data['issuing_ca_id'] == ca2['id']

    def test_update_local_domain_invalid_ca(self, auth_client, create_ca):
        ca = create_ca(cn='Local Update Invalid CA')
        cr = post_json(auth_client, '/api/v2/acme/local-domains',
                       {'domain': 'local-inv-ca.example.com',
                        'issuing_ca_id': ca['id']})
        created = assert_success(cr, status=201)

        r = put_json(auth_client, f'/api/v2/acme/local-domains/{created["id"]}',
                     {'issuing_ca_id': 999999})
        assert_error(r, 404)

    def test_update_local_domain_not_found(self, auth_client):
        r = put_json(auth_client, '/api/v2/acme/local-domains/999999',
                     {'auto_approve': False})
        assert r.status_code == 404

    def test_update_local_domain_empty_body(self, auth_client, create_ca):
        ca = create_ca(cn='Local Empty Body CA')
        cr = post_json(auth_client, '/api/v2/acme/local-domains',
                       {'domain': 'local-empty.example.com',
                        'issuing_ca_id': ca['id']})
        created = assert_success(cr, status=201)
        r = put_json(auth_client, f'/api/v2/acme/local-domains/{created["id"]}', {})
        # Empty body → 400 (request body required)
        assert r.status_code in (200, 400)

    def test_delete_local_domain_success(self, auth_client, create_ca):
        ca = create_ca(cn='Local Delete CA')
        cr = post_json(auth_client, '/api/v2/acme/local-domains',
                       {'domain': 'local-delete.example.com',
                        'issuing_ca_id': ca['id']})
        created = assert_success(cr, status=201)

        r = auth_client.delete(f'/api/v2/acme/local-domains/{created["id"]}')
        assert_success(r)

        # Verify deleted
        r2 = auth_client.get(f'/api/v2/acme/local-domains/{created["id"]}')
        assert r2.status_code == 404

    def test_delete_local_domain_not_found(self, auth_client):
        r = auth_client.delete('/api/v2/acme/local-domains/999999')
        assert r.status_code == 404

    def test_create_duplicate_local_domain(self, auth_client, create_ca):
        ca = create_ca(cn='Local Dup CA')
        post_json(auth_client, '/api/v2/acme/local-domains',
                  {'domain': 'local-dup.example.com', 'issuing_ca_id': ca['id']})
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'domain': 'local-dup.example.com', 'issuing_ca_id': ca['id']})
        assert_error(r, 409)

    def test_create_local_domain_with_auto_approve(self, auth_client, create_ca):
        ca = create_ca(cn='Local AutoApprove CA')
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'domain': 'local-auto.example.com',
                       'issuing_ca_id': ca['id'],
                       'auto_approve': False})
        data = assert_success(r, status=201)
        assert data['auto_approve'] is False

    def test_local_domain_full_lifecycle(self, auth_client, create_ca):
        """Create → Read → Update → Delete lifecycle."""
        ca = create_ca(cn='Lifecycle Local CA')

        # Create
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'domain': 'lifecycle.example.com',
                       'issuing_ca_id': ca['id']})
        created = assert_success(r, status=201)
        domain_id = created['id']

        # Read
        r = auth_client.get(f'/api/v2/acme/local-domains/{domain_id}')
        data = assert_success(r)
        assert data['domain'] == 'lifecycle.example.com'

        # Update
        r = put_json(auth_client, f'/api/v2/acme/local-domains/{domain_id}',
                     {'auto_approve': False})
        data = assert_success(r)
        assert data['auto_approve'] is False

        # Appears in list
        r = auth_client.get('/api/v2/acme/local-domains')
        data = assert_success(r)
        assert any(d['id'] == domain_id for d in data)

        # Delete
        r = auth_client.delete(f'/api/v2/acme/local-domains/{domain_id}')
        assert_success(r)

        # Gone
        r = auth_client.get(f'/api/v2/acme/local-domains/{domain_id}')
        assert r.status_code == 404

    def test_local_domain_to_dict_fields(self, auth_client, create_ca):
        """Verify to_dict response has expected fields."""
        ca = create_ca(cn='Local Dict Fields CA')
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'domain': 'dict-fields.example.com',
                       'issuing_ca_id': ca['id']})
        data = assert_success(r, status=201)
        for field in ('id', 'domain', 'issuing_ca_id', 'issuing_ca_name',
                       'auto_approve', 'created_at'):
            assert field in data, f'Missing field: {field}'


# ============================================================
# Auto-approve (issue #69) — _is_domain_auto_approved + flow
# ============================================================

class TestAcmeAutoApprove:
    """Verify that auto_approve=True skips ACME challenge validation."""

    def test_is_domain_auto_approved_false_by_default(self, app, auth_client, create_ca):
        ca = create_ca(cn='AutoApprove Default CA')
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'domain': 'default.example.com',
                       'issuing_ca_id': ca['id']})
        assert_success(r, status=201)

        with app.app_context():
            from services.acme.acme_service import AcmeService
            assert AcmeService._is_domain_auto_approved('default.example.com') is False

    def test_is_domain_auto_approved_true_when_flagged(self, app, auth_client, create_ca):
        ca = create_ca(cn='AutoApprove True CA')
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'domain': 'approved.example.com',
                       'issuing_ca_id': ca['id'],
                       'auto_approve': True})
        assert_success(r, status=201)

        with app.app_context():
            from services.acme.acme_service import AcmeService
            assert AcmeService._is_domain_auto_approved('approved.example.com') is True

    def test_is_domain_auto_approved_wildcard_stripped(self, app, auth_client, create_ca):
        ca = create_ca(cn='AutoApprove Wildcard CA')
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'domain': 'wild.example.com',
                       'issuing_ca_id': ca['id'],
                       'auto_approve': True})
        assert_success(r, status=201)

        with app.app_context():
            from services.acme.acme_service import AcmeService
            assert AcmeService._is_domain_auto_approved('*.wild.example.com') is True

    def test_is_domain_auto_approved_parent_match(self, app, auth_client, create_ca):
        ca = create_ca(cn='AutoApprove Parent CA')
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'domain': 'parent.example.com',
                       'issuing_ca_id': ca['id'],
                       'auto_approve': True})
        assert_success(r, status=201)

        with app.app_context():
            from services.acme.acme_service import AcmeService
            assert AcmeService._is_domain_auto_approved('sub.parent.example.com') is True

    def test_is_domain_auto_approved_empty(self, app):
        with app.app_context():
            from services.acme.acme_service import AcmeService
            assert AcmeService._is_domain_auto_approved('') is False
            assert AcmeService._is_domain_auto_approved(None) is False

    def test_create_authorization_valid_when_auto_approved(self, app, auth_client, create_ca):
        ca = create_ca(cn='AutoApprove Authz CA')
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'domain': 'authz.example.com',
                       'issuing_ca_id': ca['id'],
                       'auto_approve': True})
        assert_success(r, status=201)

        with app.app_context():
            from services.acme.acme_service import AcmeService
            from models.acme_models import AcmeAccount
            from models import db
            from datetime import datetime, timezone

            acc = AcmeAccount(
                account_id='test-acc-autoapprove',
                jwk='{}',
                jwk_thumbprint='thumb-autoapprove',
                status='valid',
                created_at=datetime.now(timezone.utc),
            )
            db.session.add(acc)
            db.session.commit()

            svc = AcmeService()
            auth = svc._create_authorization(
                order_id=None,
                account_id=acc.account_id,
                identifier={'type': 'dns', 'value': 'authz.example.com'},
            )
            assert auth.status == 'valid'

    def test_create_authorization_pending_when_not_auto_approved(self, app, auth_client, create_ca):
        ca = create_ca(cn='Pending Authz CA')
        r = post_json(auth_client, '/api/v2/acme/local-domains',
                      {'domain': 'pending.example.com',
                       'issuing_ca_id': ca['id'],
                       'auto_approve': False})
        assert_success(r, status=201)

        with app.app_context():
            from services.acme.acme_service import AcmeService
            from models.acme_models import AcmeAccount
            from models import db
            from datetime import datetime, timezone

            acc = AcmeAccount(
                account_id='test-acc-pending',
                jwk='{}',
                jwk_thumbprint='thumb-pending',
                status='valid',
                created_at=datetime.now(timezone.utc),
            )
            db.session.add(acc)
            db.session.commit()

            svc = AcmeService()
            auth = svc._create_authorization(
                order_id=None,
                account_id=acc.account_id,
                identifier={'type': 'dns', 'value': 'pending.example.com'},
            )
            assert auth.status == 'pending'


# ============================================================
# ACME Proxy Protocol — RFC 8555 proxy endpoint tests
# ============================================================

class TestAcmeProxyProtocol:
    """Tests for the ACME proxy protocol endpoints (/acme/proxy/*).

    These test the actual ACME protocol flow (directory, nonce, new-account,
    new-order) using JWS-signed requests, NOT the management API.
    Covers regression from issue #55: proxy KID-based JWS verification.
    """

    _STUB_DIRECTORY_URL = 'https://acme-stub.example/directory'

    @pytest.fixture(autouse=True)
    def _proxy_protocol_upstream_stub(self, app, monkeypatch):
        """Isolate proxy protocol tests from leaked PROXY_ACCOUNT_ID_KEY rows."""
        from models import db, AcmeClientAccount, SystemConfig
        from services.acme.acme_proxy_account import PROXY_ACCOUNT_ID_KEY

        fake_directory = {
            'newNonce': 'https://acme-stub.example/acme/new-nonce',
            'newAccount': 'https://acme-stub.example/acme/new-account',
            'newOrder': 'https://acme-stub.example/acme/new-order',
            'meta': {},
        }

        class _FakeResp:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                return fake_directory

        from tests.acme_proxy_upstream_stub import stub_acme_proxy_upstream
        stub_acme_proxy_upstream(monkeypatch, fake_directory)

        with app.app_context():
            SystemConfig.query.filter_by(key=PROXY_ACCOUNT_ID_KEY).delete()
            delete_client_accounts(AcmeClientAccount.query.filter_by(
                directory_url=self._STUB_DIRECTORY_URL
            ))
            db.session.commit()
            acct = AcmeClientAccount(
                directory_url=self._STUB_DIRECTORY_URL,
                label='Proxy Protocol Stub',
                email='proxy-protocol@example.com',
            )
            db.session.add(acct)
            db.session.commit()
            db.session.add(SystemConfig(
                key=PROXY_ACCOUNT_ID_KEY,
                value=str(acct.id),
                description='test proxy protocol',
            ))
            db.session.commit()
        yield
        with app.app_context():
            SystemConfig.query.filter_by(key=PROXY_ACCOUNT_ID_KEY).delete()
            delete_client_accounts(AcmeClientAccount.query.filter_by(
                directory_url=self._STUB_DIRECTORY_URL
            ))
            db.session.commit()

    @staticmethod
    def _get_nonce(client):
        """Get a valid nonce from the proxy nonce endpoint."""
        r = client.get('/acme/proxy/new-nonce')
        return r.headers.get('Replay-Nonce', 'fallback-nonce')

    @staticmethod
    def _build_jws(url, payload, jwk, private_key, nonce='test-nonce', use_kid=None):
        """Build a valid JWS request body for ACME endpoints."""
        import base64 as b64
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.hazmat.primitives import hashes

        protected = {'alg': 'RS256', 'nonce': nonce, 'url': url}
        if use_kid:
            protected['kid'] = use_kid
        else:
            protected['jwk'] = jwk

        protected_b64 = b64.urlsafe_b64encode(
            json.dumps(protected).encode()
        ).rstrip(b'=').decode()

        if payload is not None:
            payload_b64 = b64.urlsafe_b64encode(
                json.dumps(payload).encode()
            ).rstrip(b'=').decode()
        else:
            payload_b64 = ''

        signing_input = f'{protected_b64}.{payload_b64}'.encode()
        signature = private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
        sig_b64 = b64.urlsafe_b64encode(signature).rstrip(b'=').decode()

        return {'protected': protected_b64, 'payload': payload_b64, 'signature': sig_b64}

    @staticmethod
    def _generate_rsa_key_and_jwk():
        """Generate an RSA key pair and JWK dict."""
        import base64 as b64
        from cryptography.hazmat.primitives.asymmetric import rsa

        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pub = private_key.public_key().public_numbers()

        def int_to_b64(n):
            b = n.to_bytes((n.bit_length() + 7) // 8, 'big')
            return b64.urlsafe_b64encode(b).rstrip(b'=').decode()

        jwk = {'kty': 'RSA', 'n': int_to_b64(pub.n), 'e': int_to_b64(pub.e)}
        return private_key, jwk

    def test_directory(self, client):
        """GET /acme/proxy/directory returns proper directory object."""
        r = client.get('/acme/proxy/directory')
        assert r.status_code == 200
        data = r.get_json()
        assert 'newAccount' in data
        assert 'newOrder' in data
        assert 'newNonce' in data

    def test_new_nonce(self, client):
        """GET /acme/proxy/new-nonce returns nonce header."""
        r = client.get('/acme/proxy/new-nonce')
        assert r.status_code == 204  # RFC 8555 §7.2: GET 204, HEAD 200
        assert 'Replay-Nonce' in r.headers

    def test_new_account_creates_persistent_account(self, client):
        """POST /acme/proxy/new-account stores account for KID verification."""
        private_key, jwk = self._generate_rsa_key_and_jwk()
        nonce = self._get_nonce(client)

        url = 'http://localhost/acme/proxy/new-account'
        payload = {'termsOfServiceAgreed': True, 'contact': ['mailto:test@test.com']}
        jws = self._build_jws(url, payload, jwk, private_key, nonce=nonce)

        r = client.post('/acme/proxy/new-account',
                        data=json.dumps(jws),
                        content_type='application/jose+json')
        assert r.status_code == 201
        data = r.get_json()
        assert data['status'] == 'valid'
        assert 'Location' in r.headers
        location = r.headers['Location']
        assert '/acme/proxy/acct/' in location
        # Account ID should NOT be a static "1"
        acct_id = location.rstrip('/').split('/')[-1]
        assert acct_id != '1'
        assert len(acct_id) > 10  # Real token, not a fake ID

    def test_new_account_deduplication(self, client):
        """Same JWK → same account (idempotent)."""
        private_key, jwk = self._generate_rsa_key_and_jwk()
        url = 'http://localhost/acme/proxy/new-account'
        payload = {'termsOfServiceAgreed': True}

        nonce1 = self._get_nonce(client)
        jws1 = self._build_jws(url, payload, jwk, private_key, nonce=nonce1)
        r1 = client.post('/acme/proxy/new-account',
                         data=json.dumps(jws1),
                         content_type='application/jose+json')
        loc1 = r1.headers['Location']

        nonce2 = self._get_nonce(client)
        jws2 = self._build_jws(url, payload, jwk, private_key, nonce=nonce2)
        r2 = client.post('/acme/proxy/new-account',
                         data=json.dumps(jws2),
                         content_type='application/jose+json')
        loc2 = r2.headers['Location']

        assert loc1 == loc2  # Same account

    def test_kid_based_jws_after_registration(self, client):
        """After new-account, KID-based JWS verification must succeed (issue #55)."""
        private_key, jwk = self._generate_rsa_key_and_jwk()

        # Step 1: Register account
        nonce1 = self._get_nonce(client)
        url_acct = 'http://localhost/acme/proxy/new-account'
        payload_acct = {'termsOfServiceAgreed': True}
        jws_acct = self._build_jws(url_acct, payload_acct, jwk, private_key, nonce=nonce1)
        r_acct = client.post('/acme/proxy/new-account',
                             data=json.dumps(jws_acct),
                             content_type='application/jose+json')
        assert r_acct.status_code == 201
        kid = r_acct.headers['Location']

        # Step 2: Use KID in new-order (this was broken in issue #55)
        nonce2 = self._get_nonce(client)
        url_order = 'http://localhost/acme/proxy/new-order'
        payload_order = {'identifiers': [{'type': 'dns', 'value': 'test.example.com'}]}
        jws_order = self._build_jws(url_order, payload_order, jwk, private_key,
                                     nonce=nonce2, use_kid=kid)
        r_order = client.post('/acme/proxy/new-order',
                              data=json.dumps(jws_order),
                              content_type='application/jose+json')
        # Should NOT refuse the kid as unknown — that was the bug
        detail = (r_order.get_json() or {}).get('detail', '')
        assert 'Account not found' not in detail and UNKNOWN_ACCOUNT not in detail
        # May return 400 for "No DNS provider" which is correct business logic
        if r_order.status_code == 400:
            detail = r_order.get_json().get('detail', '')
            assert 'DNS provider' in detail or 'dns' in detail.lower()

    def test_kid_with_wrong_key_fails(self, client):
        """KID-based request signed with wrong key must fail."""
        private_key1, jwk1 = self._generate_rsa_key_and_jwk()
        private_key2, jwk2 = self._generate_rsa_key_and_jwk()

        # Register with key1
        nonce1 = self._get_nonce(client)
        url_acct = 'http://localhost/acme/proxy/new-account'
        jws_acct = self._build_jws(url_acct, {'termsOfServiceAgreed': True}, jwk1, private_key1, nonce=nonce1)
        r_acct = client.post('/acme/proxy/new-account',
                             data=json.dumps(jws_acct),
                             content_type='application/jose+json')
        kid = r_acct.headers['Location']

        # Use KID but sign with key2 (wrong key)
        nonce2 = self._get_nonce(client)
        url_order = 'http://localhost/acme/proxy/new-order'
        jws_bad = self._build_jws(url_order, {'identifiers': [{'type': 'dns', 'value': 'x.com'}]},
                                   jwk2, private_key2, nonce=nonce2, use_kid=kid)
        r = client.post('/acme/proxy/new-order',
                        data=json.dumps(jws_bad),
                        content_type='application/jose+json')
        # Should fail verification
        assert r.status_code == 400
        detail = r.get_json().get('detail', '')
        assert 'Signature verification failed' in detail or 'malformed' in detail.lower()


class TestAcmeProxyFreshInstall:
    """Regression v2.185: /acme/proxy/directory must return 200 on a fresh
    install with NO external CA account configured (the legacy default path
    falls back to the Let's Encrypt staging directory URL from config).

    Before the fix, AcmeProxyService.__init__ called resolve_proxy_account()
    eagerly, which raised RuntimeError when no AcmeClientAccount existed,
    turning /directory into a 500 and breaking the release smoke gate.
    """

    @pytest.fixture(autouse=True)
    def _no_proxy_account(self, app, monkeypatch):
        from models import db, AcmeClientAccount, SystemConfig
        from services.acme.acme_proxy_account import PROXY_ACCOUNT_ID_KEY

        fake_directory = {
            'newNonce': 'https://acme-staging-v02.api.letsencrypt.org/acme/new-nonce',
            'newAccount': 'https://acme-staging-v02.api.letsencrypt.org/acme/new-account',
            'newOrder': 'https://acme-staging-v02.api.letsencrypt.org/acme/new-order',
            'meta': {},
        }

        class _FakeResp:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                return fake_directory

        from tests.acme_proxy_upstream_stub import stub_acme_proxy_upstream
        stub_acme_proxy_upstream(monkeypatch, fake_directory)

        with app.app_context():
            # Snapshot existing rows so other tests are not affected (session DB).
            keep = [
                {c.key: getattr(a, c.key) for c in a.__table__.columns}
                for a in AcmeClientAccount.query.all()
            ]
            keep_cfg = [
                {c.key: getattr(r, c.key) for c in r.__table__.columns}
                for r in SystemConfig.query.filter(
                    SystemConfig.key.in_([PROXY_ACCOUNT_ID_KEY, 'acme.proxy.upstream_url'])
                ).all()
            ]
            delete_client_accounts(AcmeClientAccount.query)
            SystemConfig.query.filter(
                SystemConfig.key.in_([PROXY_ACCOUNT_ID_KEY, 'acme.proxy.upstream_url'])
            ).delete(synchronize_session=False)
            db.session.commit()
        yield
        with app.app_context():
            delete_client_accounts(AcmeClientAccount.query)
            for row in keep:
                db.session.add(AcmeClientAccount(**row))
            for row in keep_cfg:
                db.session.add(SystemConfig(**row))
            db.session.commit()

    def test_directory_without_account(self, client):
        """GET /acme/proxy/directory returns 200 when no CA account exists."""
        r = client.get('/acme/proxy/directory')
        assert r.status_code == 200, r.get_data(as_text=True)
        data = r.get_json()
        assert 'newNonce' in data
        assert 'newAccount' in data
        assert 'newOrder' in data

    def test_new_nonce_without_account(self, client):
        """GET /acme/proxy/new-nonce returns a nonce when no CA account exists."""
        r = client.get('/acme/proxy/new-nonce')
        assert r.status_code == 204  # RFC 8555 §7.2: GET 204, HEAD 200
        assert 'Replay-Nonce' in r.headers



# Viewer Role — ACME read-only access
# ============================================================

class TestViewerPermissions:
    """Viewer role lacks read:acme — all ACME endpoints should be 403."""

    def test_viewer_cannot_read_acme_settings(self, viewer_client):
        r = viewer_client.get('/api/v2/acme/settings')
        assert r.status_code == 403

    def test_viewer_cannot_patch_acme_settings(self, viewer_client):
        r = patch_json(viewer_client, '/api/v2/acme/settings', {'enabled': False})
        assert r.status_code == 403

    def test_viewer_cannot_read_acme_stats(self, viewer_client):
        r = viewer_client.get('/api/v2/acme/stats')
        assert r.status_code == 403

    def test_viewer_cannot_read_client_settings(self, viewer_client):
        r = viewer_client.get('/api/v2/acme/client/settings')
        assert r.status_code == 403

    def test_viewer_cannot_patch_client_settings(self, viewer_client):
        r = patch_json(viewer_client, '/api/v2/acme/client/settings',
                       {'email': 'evil@test.com'})
        assert r.status_code == 403

    def test_viewer_cannot_list_domains(self, viewer_client):
        r = viewer_client.get('/api/v2/acme/domains')
        assert r.status_code == 403

    def test_viewer_cannot_create_domain(self, viewer_client):
        r = post_json(viewer_client, '/api/v2/acme/domains',
                      {'domain': 'viewer.test.com', 'dns_provider_id': 1})
        assert r.status_code == 403

    def test_viewer_cannot_list_local_domains(self, viewer_client):
        r = viewer_client.get('/api/v2/acme/local-domains')
        assert r.status_code == 403

    def test_viewer_cannot_create_local_domain(self, viewer_client):
        r = post_json(viewer_client, '/api/v2/acme/local-domains',
                      {'domain': 'viewer-local.test.com', 'issuing_ca_id': 1})
        assert r.status_code == 403

    def test_viewer_cannot_delete_local_domain(self, viewer_client):
        r = viewer_client.delete('/api/v2/acme/local-domains/1')
        assert r.status_code in (403, 404)


# ============================================================
# ACME Server — EAB Credentials (RFC 8555 §7.3.4)
# ============================================================

class TestAcmeEabRequired:
    """GET/PUT /api/v2/acme/eab-required"""

    def test_get_eab_required_default_false(self, auth_client):
        r = auth_client.get('/api/v2/acme/eab-required')
        data = assert_success(r)
        assert 'eab_required' in data
        assert isinstance(data['eab_required'], bool)

    def test_set_eab_required_true(self, auth_client):
        r = put_json(auth_client, '/api/v2/acme/eab-required', {'eab_required': True})
        data = assert_success(r)
        assert data['eab_required'] is True

        # And it persists
        r2 = auth_client.get('/api/v2/acme/eab-required')
        assert assert_success(r2)['eab_required'] is True

    def test_set_eab_required_false(self, auth_client):
        put_json(auth_client, '/api/v2/acme/eab-required', {'eab_required': True})
        r = put_json(auth_client, '/api/v2/acme/eab-required', {'eab_required': False})
        data = assert_success(r)
        assert data['eab_required'] is False


class TestAcmeEabCredentials:
    """GET/POST/DELETE /api/v2/acme/eab-credentials[/<id>]"""

    def test_list_eab_credentials_empty(self, auth_client):
        r = auth_client.get('/api/v2/acme/eab-credentials')
        data = assert_success(r)
        assert isinstance(data, list)

    def test_create_eab_credential_returns_secret_once(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/eab-credentials',
                      {'label': 'pytest cluster', 'expires_in_days': 30})
        data = assert_success(r, status=201)
        assert 'kid' in data and len(data['kid']) > 0
        assert 'hmac_key' in data and len(data['hmac_key']) > 20
        assert data['label'] == 'pytest cluster'
        assert data['status'] == 'active'
        assert data['used_at'] is None
        cred_id = data['id']

        # Subsequent GET must NOT return the HMAC
        r2 = auth_client.get(f'/api/v2/acme/eab-credentials/{cred_id}')
        data2 = assert_success(r2)
        assert 'hmac_key' not in data2
        assert data2['kid'] == data['kid']

    def test_create_eab_credential_invalid_expires(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/eab-credentials',
                      {'label': 'x', 'expires_in_days': 'not-a-number'})
        assert_error(r, 400)

    def test_create_eab_credential_no_expiry(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/eab-credentials', {'label': 'no-exp'})
        data = assert_success(r, status=201)
        assert data['expires_at'] is None

    def test_revoke_eab_credential(self, auth_client):
        r = post_json(auth_client, '/api/v2/acme/eab-credentials', {'label': 'to-revoke'})
        cred_id = assert_success(r, status=201)['id']

        r2 = auth_client.delete(f'/api/v2/acme/eab-credentials/{cred_id}')
        data2 = assert_success(r2)
        assert data2['status'] == 'revoked'
        assert data2['revoked_at'] is not None

    def test_revoke_eab_credential_not_found(self, auth_client):
        r = auth_client.delete('/api/v2/acme/eab-credentials/999999')
        assert_error(r, 404)

    def test_get_eab_credential_not_found(self, auth_client):
        r = auth_client.get('/api/v2/acme/eab-credentials/999999')
        assert_error(r, 404)

    def test_list_filter_by_status(self, auth_client):
        # Create one, revoke it, create another active
        r1 = post_json(auth_client, '/api/v2/acme/eab-credentials', {'label': 'rev'})
        rid = assert_success(r1, status=201)['id']
        auth_client.delete(f'/api/v2/acme/eab-credentials/{rid}')
        post_json(auth_client, '/api/v2/acme/eab-credentials', {'label': 'live'})

        revoked = assert_success(auth_client.get('/api/v2/acme/eab-credentials?status=revoked'))
        active = assert_success(auth_client.get('/api/v2/acme/eab-credentials?status=active'))
        assert all(c['status'] == 'revoked' for c in revoked)
        assert all(c['status'] == 'active' for c in active)


class TestAcmeEabAuth:
    """EAB endpoints must require auth."""

    def test_eab_required_get_requires_auth(self, client):
        response = client.get('/api/v2/acme/eab-required')
        assert response.status_code == 401, response.data

    def test_eab_required_put_requires_auth(self, client):
        assert put_json(client, '/api/v2/acme/eab-required', {'eab_required': True}).status_code == 401

    def test_eab_credentials_list_requires_auth(self, client):
        response = client.get('/api/v2/acme/eab-credentials')
        assert response.status_code == 401, response.data

    def test_eab_credentials_create_requires_auth(self, client):
        assert post_json(client, '/api/v2/acme/eab-credentials', {}).status_code == 401

    def test_eab_credential_get_requires_auth(self, client):
        response = client.get('/api/v2/acme/eab-credentials/1')
        assert response.status_code == 401, response.data

    def test_eab_credential_delete_requires_auth(self, client):
        response = client.delete('/api/v2/acme/eab-credentials/1')
        assert response.status_code == 401, response.data


class TestAcmeAuthorizationModel:
    """Regression tests for ACME authorization identifier helpers."""

    def test_identifier_value_parses_json_identifier(self):
        from models.acme_models import AcmeAuthorization

        authz = AcmeAuthorization(identifier=json.dumps({"type": "dns", "value": "example.com"}))

        assert authz.identifier_obj == {"type": "dns", "value": "example.com"}
        assert authz.identifier_type == "dns"
        assert authz.identifier_value == "example.com"

    def test_identifier_value_handles_malformed_identifier(self):
        from models.acme_models import AcmeAuthorization

        authz = AcmeAuthorization(identifier="not-json")

        assert authz.identifier_obj == {}
        assert authz.identifier_type == ""
        assert authz.identifier_value == ""
