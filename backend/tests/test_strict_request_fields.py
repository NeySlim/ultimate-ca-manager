"""A field nobody knows, or a value of another type, is refused where a protection is written
(settings, services, policies, API keys, webhooks, accounts and roles), and what a GET answers can be
sent back as it is."""
import json
import uuid

import pytest

from models import SystemConfig, db
from tests.conftest import get_json

CONFIGS = {
    # route: (method, a switch or number it takes, unusable values, a typo)
    '/api/v2/settings/backup/schedule': ('patch', 'enabled', ['false', 0, None], 'retention_day'),
    '/api/v2/settings/auto-renewal': ('patch', 'enabled', ['false', 1, None], 'day_before_expiry'),
    '/api/v2/settings/email': ('patch', 'enabled', ['false', 1, None], 'smtp_hosts'),
    '/api/v2/settings/ct': ('patch', 'required', ['false', 1, None], 'embed_scts'),
    '/api/v2/system/audit/retention': ('put', 'auto_cleanup', ['false', 1, None], 'retention_day'),
    '/api/v2/system/audit/syslog': ('put', 'enabled', ['false', 1, None], 'categorie'),
    '/api/v2/system/alerts/expiry': ('put', 'enabled', ['false', 1, None], 'alert_day'),
    '/api/v2/system/updates/settings': ('patch', 'auto_install', ['false', 0, None], 'channels'),
    '/api/v2/mtls/settings': ('put', 'required', ['false', 1], 'require'),
    '/api/v2/acme/settings': ('patch', 'enabled', ['false', 0, None], 'enable'),
    '/api/v2/acme/devices/settings': ('patch', 'enabled', ['false', 0], 'profil'),
    '/api/v2/acme/client/settings': ('patch', 'verify_ssl', ['false', 0, None], 'verify_tls'),
    '/api/v2/est/config': ('patch', 'enabled', ['false', 0, None], 'allow_empty_usernames'),
    '/api/v2/scep/config': ('patch', 'enabled', ['false', 0, None], 'auto_aprove'),
    '/api/v2/tsa/config': ('patch', 'enabled', ['false', 0, None], 'policy_oids'),
    '/api/v2/windows-profiles/settings': ('patch', 'xcep_enabled', ['false', 0, None], 'wstep_enable'),
}


@pytest.fixture
def unchanged(app):
    """The settings table before; asserts it is still the same."""
    def rows():
        with app.app_context():
            return {row.key: row.value for row in SystemConfig.query.all()}
    before = rows()
    yield lambda: rows() == before
    with app.app_context():
        for row in SystemConfig.query.all():
            if row.key not in before:
                db.session.delete(row)
            elif row.value != before[row.key]:
                row.value = before[row.key]
        db.session.commit()


def _refused(response, field):
    assert response.status_code == 400, response.data
    body = response.get_json()
    assert field in body['message'], body
    return body


@pytest.mark.parametrize('path', sorted(CONFIGS))
def test_a_switch_is_a_json_boolean(auth_client, unchanged, path):
    method, field, values, _ = CONFIGS[path]
    for value in values:
        _refused(getattr(auth_client, method)(path, json={field: value}), field)
    assert unchanged()


@pytest.mark.parametrize('path', sorted(CONFIGS))
def test_a_misspelled_field_is_refused_with_the_close_name(auth_client, unchanged, path):
    method, _, _, typo = CONFIGS[path]
    body = _refused(getattr(auth_client, method)(path, json={typo: True}), typo)
    assert body['details']['reason'] == 'unknown_field' and body['details']['field'] == typo
    assert body['details']['suggestion']
    assert unchanged()


@pytest.mark.parametrize('path', sorted(CONFIGS))
def test_what_the_get_answers_can_be_sent_back(auth_client, unchanged, path):
    method = CONFIGS[path][0]
    data = auth_client.get(path).get_json()['data']
    r = getattr(auth_client, method)(path, json=data)
    assert r.status_code == 200, r.data
    after = auth_client.get(path).get_json()['data']
    # An empty text and null are the same nothing; the proxy's mode writes out the address it stands for
    same = [k for k in data if k not in ('proxy_upstream_url', 'cutoff_date')]
    assert {k: after[k] or None for k in same} == {k: data[k] or None for k in same}


def test_the_acme_server_is_not_left_open_by_a_text(auth_client, unchanged):
    before = auth_client.get('/api/v2/acme/settings').get_json()['data']['enabled']
    _refused(auth_client.patch('/api/v2/acme/settings', json={'enabled': 'false'}), 'enabled')
    assert auth_client.get('/api/v2/acme/settings').get_json()['data']['enabled'] is before


def test_the_documented_acme_body_still_passes_and_promises_no_approval(auth_client, unchanged):
    assert auth_client.patch('/api/v2/acme/settings', json={
        'validity_days': 90, 'require_approval': False}).status_code == 200
    _refused(auth_client.patch('/api/v2/acme/settings', json={'require_approval': True}), 'require_approval')


def test_eab_required_takes_a_boolean_and_nothing_less(auth_client, unchanged):
    for body in ({'eab_required': 'false'}, {'eab_require': True}, {}):
        assert auth_client.put('/api/v2/acme/eab-required', json=body).status_code == 400, body
    assert unchanged()


@pytest.mark.parametrize('body,field', [
    ({'expires_in_days': 0}, 'expires_in_days'), ({'expires_in_days': 'soon'}, 'expires_in_days'),
    ({'expires_days': 30}, 'expires_days'), ({'allowed_domain': ['example.com']}, 'allowed_domain')])
def test_an_eab_credential_is_never_wider_or_longer_than_written(app, auth_client, body, field):
    from models.acme_models import AcmeEabCredential
    with app.app_context():
        before = AcmeEabCredential.query.count()
    _refused(auth_client.post('/api/v2/acme/eab-credentials', json=body), field)
    with app.app_context():
        assert AcmeEabCredential.query.count() == before


def test_a_notification_of_a_type_nothing_sends_is_refused(app, auth_client):
    from models.email_notification import NotificationConfig
    r = auth_client.patch('/api/v2/settings/notifications', json={
        'notification_type': 'cert_expring', 'enabled': True})
    _refused(r, 'cert_expring')
    with app.app_context():
        assert NotificationConfig.query.filter_by(type='cert_expring').first() is None


@pytest.mark.parametrize('kind', ['ca_expiring', 'deploy_failed', 'acme_renewal_failed', 'auto_renewal'])
def test_every_alert_with_recipients_of_its_own_can_be_given_them(app, auth_client, kind):
    from models.email_notification import NotificationConfig
    from services.notification.recipients import alert_recipients
    with app.app_context():
        row = NotificationConfig.query.filter_by(type=kind).first()
        before = row and (row.enabled, row.recipients)
    try:
        r = auth_client.patch('/api/v2/settings/notifications', json={
            'notification_type': kind, 'enabled': True, 'recipients': ['ops@example.test']})
        assert r.status_code == 200, r.data
        with app.app_context():
            assert alert_recipients(kind) == ['ops@example.test']
    finally:
        with app.app_context():
            row = NotificationConfig.query.filter_by(type=kind).one_or_none()
            if before:
                row.enabled, row.recipients = before
            elif row is not None:
                db.session.delete(row)
            db.session.commit()


@pytest.fixture
def alerts_restored(app):
    """The alert configurations after the test are those before it."""
    from models.email_notification import NotificationConfig as Row
    columns = [c.key for c in Row.__table__.columns]
    with app.app_context():
        before = [{c: getattr(row, c) for c in columns} for row in Row.query.all()]
    yield
    with app.app_context():
        Row.query.delete()
        db.session.add_all([Row(**values) for values in before])
        db.session.commit()


def test_what_the_other_forms_send_is_accepted(auth_client, unchanged, alerts_restored):
    """The fields the setting pages send beside those of their own section."""
    for method, path, body in (
            ('patch', '/api/v2/est/config', {'certificate_names': 'any'}),
            ('patch', '/api/v2/settings/auto-renewal', {'old_certificate': 'after_days', 'old_certificate_days': 21}),
            ('put', '/api/v2/system/alerts/expiry', {'ca_alert_days': [90, 30]})):
        r = getattr(auth_client, method)(path, json=body)
        assert r.status_code == 200, r.data
        saved = auth_client.get(path).get_json()['data']
        assert {k: saved[k] for k in body} == body
    _refused(auth_client.patch('/api/v2/est/config', json={'certificate_names': 'all'}), 'certificate_names')
    _refused(auth_client.patch('/api/v2/settings/auto-renewal', json={'old_certificate': 'burn'}), 'old_certificate')


def test_an_unknown_renewal_source_or_syslog_category_is_refused(auth_client, unchanged):
    _refused(auth_client.patch('/api/v2/settings/auto-renewal', json={'renewal_sources': ['acmee']}), 'acmee')
    _refused(auth_client.put('/api/v2/system/audit/syslog', json={'categories': ['certificates']}), 'certificates')
    assert unchanged()


def test_a_syslog_category_stored_before_can_be_sent_back(app, auth_client, unchanged):
    from services.syslog_service import syslog_forwarder
    path = '/api/v2/system/audit/syslog'
    with app.app_context():
        SystemConfig.query.filter_by(key='syslog_categories').delete()
        db.session.add(SystemConfig(key='syslog_categories', value='certificate,settings'))
        db.session.commit()
        syslog_forwarder.load_from_db()  # what this process read before may be a few seconds old
    data = auth_client.get(path).get_json()['data']
    assert data['categories'] == ['certificate', 'settings']
    assert auth_client.put(path, json=data).status_code == 200
    _refused(auth_client.put(path, json={'categories': ['settings', 'keys']}), 'keys')


def test_a_report_schedule_names_its_unknown_field(auth_client, unchanged):
    path = '/api/v2/reports/schedule'
    good = {'enabled': False, 'frequency': 'weekly', 'time': '08:00', 'recipients': []}
    _refused(auth_client.put(path, json={'expiring_certificate': good}), 'expiring_certificate')
    _refused(auth_client.put(path, json={'expiring_certificates': {**good, 'recipient': []}}),
             'expiring_certificates.recipient')
    _refused(auth_client.put(path, json={'expiring_certificates': {**good, 'enabled': 'false'}}),
             'expiring_certificates.enabled')
    data = auth_client.get(path).get_json()['data']
    assert auth_client.put(path, json=data).status_code == 200


def test_a_rate_limit_names_its_unknown_field(auth_client, unchanged):
    path = '/api/v2/system/security/rate-limit'
    _refused(auth_client.put(path, json={'whitelist': ['192.0.2.1']}), 'whitelist')
    _refused(auth_client.put(path, json={'custom_limits': {'/api': {'rpm': 5, 'burts': 2}}}), 'burts')
    assert unchanged()


def test_the_rate_limits_read_can_be_sent_back_and_set_nothing_in_silence(auth_client, unchanged):
    """The GET nests what the PUT takes at the top level: a nested change is told, never lost."""
    path = '/api/v2/system/security/rate-limit'
    read = get_json(auth_client.get(path))['data']
    assert auth_client.put(path, json=read).status_code == 200
    assert get_json(auth_client.get(path))['data']['config'] == read['config']
    read['config']['enabled'] = not read['config']['enabled']
    _refused(auth_client.put(path, json=read), 'config')
    assert get_json(auth_client.get(path))['data']['config']['enabled'] is not read['config']['enabled']


# --- API keys ---------------------------------------------------------------

KEYS = '/api/v2/account/apikeys'


def _key(auth_client, **body):
    return auth_client.post(KEYS, json={
        'name': f'k-{uuid.uuid4().hex[:8]}', 'permissions': ['read:cas'], 'password': 'changeme123', **body})


@pytest.fixture
def keys_left(app):
    from models.api_key import APIKey
    with app.app_context():
        before = {key.id for key in APIKey.query.all()}
    yield before
    with app.app_context():
        APIKey.query.filter(APIKey.id.notin_(before)).delete(synchronize_session=False)
        db.session.commit()


@pytest.mark.parametrize('body,field', [
    ({'allowed_network': ['192.0.2.0/24']}, 'allowed_network'),
    ({'allowedNetworks': ['192.0.2.0/24']}, 'allowedNetworks'),
    ({'allowed_networks': ''}, 'allowed_networks'),
    ({'allowed_networks': ['  ']}, 'allowed_networks'),
    ({'allowed_networks': 'nowhere'}, 'nowhere'),
    ({'allowed_networks': {'cidr': '192.0.2.0/24'}}, 'network'),
    ({'allowed_networks': False}, 'network'),
    ({'permission': ['read:cas']}, 'permission'),
    ({'permissions': [1]}, '1'),
    ({'expires_days': False}, 'expires_days'),
    ({'expires_days': True}, 'expires_days'),
    ({'expires_days': ''}, 'expires_days'),
    ({'expires_days': 'never'}, 'expires_days'),
    ({'expires_days': 1.5}, 'expires_days'),
    ({'expires_days': 10**12}, 'expires_days'),
    ({'expire_days': 30}, 'expire_days'),
    ({'expires_days': None, 'expires_in_days': 30}, 'expires_in_days'),
])
def test_a_key_is_never_wider_or_longer_than_what_was_written(app, auth_client, keys_left, body, field):
    from models.api_key import APIKey
    _refused(_key(auth_client, **body), field)
    with app.app_context():
        assert {key.id for key in APIKey.query.all()} == keys_left


def test_what_the_console_and_the_interface_send_creates_a_key(auth_client, keys_left):
    r = _key(auth_client, expires_days=90, allowed_networks=['192.0.2.0/24'])
    assert r.status_code == 201, r.data
    r = _key(auth_client, expires_days=None, allowed_networks=[])
    assert r.status_code == 201, r.data
    assert r.get_json()['data']['allowed_networks'] == []


@pytest.mark.parametrize('stored', ['', 'not json', '"10.0.0.0/8"', '{}', '[1]', '[null]', 'null', '["nowhere"]'])
def test_a_stored_restriction_nobody_can_read_refuses_the_key(app, auth_client, keys_left, caplog, stored):
    from auth import api_key_networks
    from models.api_key import APIKey
    created = _key(auth_client).get_json()['data']
    client = app.test_client()
    assert client.get('/api/v2/cas', headers={'X-API-Key': created['key']}).status_code == 200
    with app.app_context():
        db.session.get(APIKey, created['id']).allowed_networks = stored
        db.session.commit()
    api_key_networks._logged.clear()
    with caplog.at_level('WARNING', logger='auth.api_key_networks'):
        r = client.get('/api/v2/cas', headers={'X-API-Key': created['key']})
    assert r.status_code == 403, r.data
    assert any('cannot be read' in rec.getMessage() for rec in caplog.records)
    listed = auth_client.get(KEYS)
    assert listed.status_code == 200, listed.data


def test_the_rights_of_a_key_are_not_silently_kept(auth_client, keys_left):
    created = _key(auth_client).get_json()['data']
    path = f"{KEYS}/{created['id']}"
    for field, value in (('allowed_networks', ['192.0.2.0/24']), ('permissions', ['read:csrs']),
                         ('expires_at', '2030-01-01T00:00:00Z'), ('expires_days', 3)):
        _refused(auth_client.patch(path, json={field: value}), field)
    stored = auth_client.get(path).get_json()['data']
    assert auth_client.patch(path, json={**stored, 'name': 'renamed'}).status_code == 200
    assert auth_client.get(path).get_json()['data']['name'] == 'renamed'


# --- policies ---------------------------------------------------------------

POLICIES = '/api/v2/policies'


@pytest.fixture
def policy(app, auth_client):
    from models.policy import CertificatePolicy
    r = auth_client.post(POLICIES, json={
        'name': f'p-{uuid.uuid4().hex[:8]}', 'is_active': False,
        'rules': {'max_validity_days': 90, 'san_restrictions': {'max_dns_names': 3}}})
    assert r.status_code == 200, r.data
    row = auth_client.get(f"{POLICIES}/{r.get_json()['data']['id']}").get_json()['data']
    yield row
    with app.app_context():
        CertificatePolicy.query.filter_by(id=row['id']).delete()
        db.session.commit()


BAD_POLICIES = [
    ({'rules': {'max_validity_dayz': 60}}, 'rules.max_validity_dayz', 'rules.max_validity_days'),
    ({'rules': {'max_validity_days': '60'}}, 'rules.max_validity_days', None),
    ({'rules': {'max_validity_days': '60j'}}, 'rules.max_validity_days', None),
    ({'rules': {'max_validity_days': -5}}, 'rules.max_validity_days', None),
    ({'rules': {'max_validity_days': 0}}, 'rules.max_validity_days', None),
    ({'rules': {'max_validity_days': True}}, 'rules.max_validity_days', None),
    ({'rules': {'allowed_key_type': ['RSA-4096']}}, 'rules.allowed_key_type', 'rules.allowed_key_types'),
    ({'rules': {'san_restrictions': {'max_dns_names': '1'}}}, 'rules.san_restrictions.max_dns_names', None),
    ({'rules': {'san_restrictions': {'max_dns_name': 1}}}, 'rules.san_restrictions.max_dns_name',
     'rules.san_restrictions.max_dns_names'),
    ({'rules': [1]}, 'rules', None),
    ({'require_approval': True}, 'require_approval', 'requires_approval'),
    ({'ca': 2}, 'ca', 'ca_id'),
    ({'priority': 'high'}, 'priority', None),
    ({'is_active': 'false'}, 'is_active', None),
    ({'notify_on_violation': 'false'}, 'notify_on_violation', None),
]


@pytest.mark.parametrize('body,field,suggestion', BAD_POLICIES)
def test_a_policy_that_would_protect_nothing_is_refused(app, auth_client, policy, body, field, suggestion):
    path = f"{POLICIES}/{policy['id']}"
    for r in (auth_client.post(POLICIES, json={'name': 'never-saved', **body}),
              auth_client.put(path, json=body)):
        details = _refused(r, field)['details']
        assert details['field'] == field
        assert details.get('suggestion') == suggestion
    assert auth_client.get(path).get_json()['data'] == policy
    assert 'never-saved' not in [p['name'] for p in get_json(auth_client.get(POLICIES))['data']]


def test_a_policy_read_can_be_sent_back(auth_client, policy):
    path = f"{POLICIES}/{policy['id']}"
    data = auth_client.get(path).get_json()['data']
    assert auth_client.put(path, json=data).status_code == 200
    after = auth_client.get(path).get_json()['data']
    assert {**after, 'updated_at': None} == {**data, 'updated_at': None}


def test_a_whole_number_is_stored_as_the_evaluation_reads_it(auth_client, policy):
    path = f"{POLICIES}/{policy['id']}"
    assert auth_client.put(path, json={'rules': {'max_validity_days': 60.0}}).status_code == 200
    stored = auth_client.get(path).get_json()['data']['rules']['max_validity_days']
    assert stored == 60 and isinstance(stored, int)


def test_a_rule_saved_with_a_typo_before_does_not_block_the_form(app, auth_client, policy):
    """The form sends every stored rule back: the unknown one leaves with the save."""
    from models.policy import CertificatePolicy
    with app.app_context():
        db.session.get(CertificatePolicy, policy['id']).rules = json.dumps(
            {'max_validity_dayz': 60, 'max_validity_days': 90, 'san_restrictions': {'max_name': 1}})
        db.session.commit()
    path = f"{POLICIES}/{policy['id']}"
    data = auth_client.get(path).get_json()['data']
    assert auth_client.put(path, json=data).status_code == 200
    assert auth_client.get(path).get_json()['data']['rules'] == {'max_validity_days': 90, 'san_restrictions': {}}
    # Changed, it is somebody writing it now
    _refused(auth_client.put(path, json={'rules': {'max_validity_dayz': 61}}), 'max_validity_dayz')


def test_a_limit_stored_as_text_becomes_a_number_when_sent_back(app, auth_client, policy):
    from models.policy import CertificatePolicy
    with app.app_context():
        db.session.get(CertificatePolicy, policy['id']).rules = json.dumps(
            {'max_validity_days': '60', 'san_restrictions': {'max_dns_names': '2'}})
        db.session.commit()
    path = f"{POLICIES}/{policy['id']}"
    data = auth_client.get(path).get_json()['data']
    assert auth_client.put(path, json=data).status_code == 200
    assert auth_client.get(path).get_json()['data']['rules'] == {
        'max_validity_days': 60, 'san_restrictions': {'max_dns_names': 2}}


# --- webhooks, accounts, roles, CRL -----------------------------------------

def test_a_webhook(auth_client):
    body = {'name': f'w-{uuid.uuid4().hex[:8]}', 'url': 'https://192.0.2.9/hook'}
    for bad, field in (({'enabled': 'false'}, 'enabled'), ({'event': ['certificate.issued']}, 'event'),
                       ({'ca_filter': [1, 2]}, 'ca_filter'), ({'auth_tokn': 'hunter2-secret'}, 'auth_tokn')):
        r = auth_client.post('/api/v2/webhooks', json={**body, **bad})
        _refused(r, field)
        assert b'hunter2' not in r.data
    created = auth_client.post('/api/v2/webhooks', json={**body, 'ca_filter': '', 'custom_headers': {},
                                                         'auth_type': 'none', 'auth_username': None})
    assert created.status_code == 201, created.data
    path = f"/api/v2/webhooks/{created.get_json()['data']['id']}"
    data = auth_client.get(path).get_json()['data']
    assert auth_client.put(path, json=data).status_code == 200
    _refused(auth_client.put(path, json={'enabled': 'false'}), 'enabled')
    assert auth_client.delete(path).status_code in (200, 204)


def test_a_secret_of_the_wrong_type_is_never_shown(auth_client):
    r = auth_client.patch('/api/v2/settings/email', json={'smtp_password': ['hunter2-secret']})
    _refused(r, 'smtp_password')
    assert b'hunter2' not in r.data


def test_an_account(auth_client):
    body = {'username': f'u{uuid.uuid4().hex[:8]}', 'email': 'strict@example.com', 'password': 'Str0ng-Pass!word',
            'role': 'viewer'}
    for bad, field in (({'active': 'false'}, 'active'), ({'roles': ['admin']}, 'roles'),
                       ({'permissions': {'read': True}}, 'permissions'), ({'totp_exempt': True}, 'totp_exempt')):
        _refused(auth_client.post('/api/v2/users', json={**body, **bad}), field)
    created = auth_client.post('/api/v2/users', json={**body, 'custom_role_id': None, 'active': True, 'full_name': ''})
    assert created.status_code == 201, created.data
    path = f"/api/v2/users/{created.get_json()['data']['id']}"
    try:
        for bad, field in (({'active': 'false'}, 'active'), ({'totp_exempt': 'false'}, 'totp_exempt'),
                           ({'activ': False}, 'activ')):
            _refused(auth_client.put(path, json=bad), field)
        data = auth_client.get(path).get_json()['data']
        assert auth_client.put(path, json=data).status_code == 200
    finally:
        assert auth_client.delete(path).status_code in (200, 204)


@pytest.mark.parametrize('path', ['/api/v2/rbac/roles', '/api/v2/groups'])
def test_a_role_and_a_group(auth_client, path):
    body = {'name': f'r-{uuid.uuid4().hex[:8]}', 'permissions': ['read:cas']}
    _refused(auth_client.post(path, json={**body, 'scoped_permission': ['read:csrs'], 'ca_ids': []}), 'scoped_permission')
    created = auth_client.post(path, json=body)
    assert created.status_code in (200, 201), created.data
    one = f"{path}/{created.get_json()['data']['id']}"
    try:
        _refused(auth_client.put(one, json={'ca_id': [1]}), 'ca_id')
        data = auth_client.get(one).get_json()['data']
        assert auth_client.put(one, json=data).status_code == 200
    finally:
        assert auth_client.delete(one).status_code in (200, 204)


def test_the_crl_and_ocsp_switches_of_a_ca(auth_client, create_ca):
    ca = create_ca()
    for switch in ('ocsp_enabled', 'cdp_enabled', 'aia_ca_issuers_enabled', 'cps_enabled'):
        _refused(auth_client.patch(f"/api/v2/cas/{ca['id']}", json={switch: 'false'}), switch)
    base = f"/api/v2/crl/{ca['id']}"
    for path, body, field in (('auto-regen', {'enabled': 'false'}, 'enabled'), ('auto-regen', {'enable': False}, 'enable'),
                              ('config', {'validity_days': True}, 'validity_days'),
                              ('config', {'crl_validity_days': 30}, 'crl_validity_days'),
                              ('config', {'publish_interval_hours': 'daily'}, 'publish_interval_hours'),
                              ('delta-config', {'enabled': 'false'}, 'enabled'),
                              ('delta-config', {'interval': 0}, 'interval')):
        _refused(auth_client.post(f'{base}/{path}', json=body), field)
    assert auth_client.post(f'{base}/config', json={
        'validity_days': 7, 'publish_interval_hours': None, 'digest': 'sha256'}).status_code == 200


def test_a_scep_profile_an_intune_app_and_a_windows_profile(auth_client, create_ca):
    ca = create_ca()
    profile = {'name': f's-{uuid.uuid4().hex[:8]}', 'ca_id': ca['id']}
    for bad, field in (({'auto_approve': 'false'}, 'auto_approve'), ({'challenge': 'hunter2-secret'}, 'challenge'),
                       ({'enabled': 0}, 'enabled')):
        r = auth_client.post('/api/v2/scep/profiles', json={**profile, **bad})
        _refused(r, field)
        assert b'hunter2' not in r.data
    created = auth_client.post('/api/v2/scep/profiles', json=profile)
    assert created.status_code in (200, 201), created.data
    path = f"/api/v2/scep/profiles/{created.get_json()['data']['id']}"
    row = next(p for p in auth_client.get('/api/v2/scep/profiles').get_json()['data']
               if p['name'] == profile['name'])
    assert auth_client.put(path, json=row).status_code == 200
    assert auth_client.delete(path).status_code in (200, 204)
    _refused(auth_client.post('/api/v2/scep/intune-apps', json={'tenant': 'x'}), 'tenant')
    _refused(auth_client.post('/api/v2/windows-profiles', json={'allowed_ad_groups': 'x'}), 'allowed_ad_groups')


def test_true_is_not_the_first_proxy_account(auth_client, unchanged):
    for value in (True, 'first', 1.5):
        _refused(auth_client.patch('/api/v2/acme/client/settings', json={'proxy_acme_account_id': value}),
                 'proxy_acme_account_id')
    assert unchanged()


def test_the_acme_domains(auth_client):
    for path in ('/api/v2/acme/domains', '/api/v2/acme/local-domains'):
        _refused(auth_client.post(path, json={'domain': 'a.example', 'auto_approve': 'false'}), 'auto_approve')
        _refused(auth_client.post(path, json={'domain': 'a.example', 'autoapprove': True}), 'autoapprove')
