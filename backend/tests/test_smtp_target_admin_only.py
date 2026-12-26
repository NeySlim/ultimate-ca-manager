"""The SMTP target receives every password-reset link: like base_url, only
admin:settings moves it. write:settings still saves the rest of the card."""
import json

import pytest

from models import db
from models.email_notification import SMTPConfig

pytestmark = pytest.mark.usefixtures('drop_new_users')

URL = '/api/v2/settings/email'
_COLUMNS = ('enabled', 'smtp_host', 'smtp_port', 'smtp_user', 'smtp_from', 'smtp_from_name',
            'smtp_use_tls', 'smtp_use_ssl', 'smtp_auth', 'smtp_auth_method',
            'smtp_oauth_provider', 'smtp_oauth_tenant_id', 'smtp_oauth_authorize_url',
            'smtp_oauth_token_url', 'smtp_oauth_redirect_uri', '_smtp_password',
            '_smtp_oauth_client_secret', '_smtp_oauth_refresh_token', 'smtp_content_type',
            'email_template', 'email_text_template', 'smtp_oauth_client_id')

STORED = dict(enabled=True, smtp_host='relay.example.com', smtp_port=587, smtp_user=None,
              smtp_from='ucm@example.com', smtp_from_name='UCM', smtp_use_tls=True,
              smtp_use_ssl=False, smtp_auth=False, smtp_auth_method='password',
              smtp_oauth_provider=None, smtp_oauth_tenant_id=None,
              smtp_oauth_authorize_url=None, smtp_oauth_token_url=None,
              smtp_oauth_redirect_uri=None, _smtp_password=None,
              _smtp_oauth_client_secret=None, _smtp_oauth_refresh_token=None,
              smtp_content_type='html')

# The card as the interface saves it, unchanged
FORM = {'smtp_host': 'relay.example.com', 'smtp_port': 587, 'smtp_username': '',
        'smtp_password': '', 'smtp_security': 'starttls', 'smtp_auth': False,
        'smtp_content_type': 'html', 'from_email': 'ucm@example.com', 'from_name': 'UCM',
        'enabled': True, 'smtp_auth_method': 'none', 'smtp_oauth_provider': 'google',
        'smtp_oauth_tenant_id': '', 'smtp_oauth_client_id': '',
        'smtp_oauth_authorize_url': '', 'smtp_oauth_token_url': '', 'smtp_oauth_scope': '',
        'smtp_oauth_redirect_uri': ''}


def _login(app, create_user, username, role):
    create_user(username=username, role=role)
    client = app.test_client()
    r = client.post('/api/v2/auth/login',
                    data=json.dumps({'username': username, 'password': 'TestPass123!'}),
                    content_type='application/json')
    assert r.status_code == 200, r.data
    return client


@pytest.fixture(scope='module')
def operator_client(app, create_user):
    return _login(app, create_user, 'op_smtp_target', 'operator')


@pytest.fixture(scope='module')
def auditor_client(app, create_user):
    return _login(app, create_user, 'aud_smtp_target', 'auditor')


@pytest.fixture
def stored_smtp(app):
    """One SMTP row set to STORED, put back as it was afterwards."""
    with app.app_context():
        row = SMTPConfig.query.first()
        saved = {c: getattr(row, c) for c in _COLUMNS} if row else None
        if row is None:
            row = SMTPConfig()
            db.session.add(row)
        for c, v in STORED.items():
            setattr(row, c, v)
        db.session.commit()
    yield
    with app.app_context():
        row = SMTPConfig.query.first()
        if saved is None:
            db.session.delete(row)
        else:
            for c, v in saved.items():
                setattr(row, c, v)
        db.session.commit()


def _patch(client, body):
    return client.patch(URL, data=json.dumps(body), content_type='application/json')


def _row():
    db.session.expire_all()
    row = SMTPConfig.query.first()
    return {c: getattr(row, c) for c in STORED}


@pytest.mark.parametrize('body, named', [
    ({'smtp_host': 'mail.attacker.example'}, 'smtp_host'),
    ({'smtp_port': 2525}, 'smtp_port'),
    ({'smtp_security': 'none'}, 'smtp_security'),
    ({'smtp_tls': False}, 'smtp_security'),
    ({'from_email': 'x@attacker.example'}, 'from_email'),
    ({'smtp_auth': True}, 'smtp_auth_method'),
    ({'smtp_auth_method': 'oauth2'}, 'smtp_auth_method'),
    (dict(FORM, smtp_host='mail.attacker.example', smtp_port=2525, smtp_security='none',
          from_email='x@attacker.example'), 'smtp_host'),
])
def test_an_operator_cannot_move_the_smtp_target(app, operator_client, stored_smtp, body, named):
    r = _patch(operator_client, body)
    assert r.status_code == 403, r.data
    assert named in r.get_json()['message']
    with app.app_context():
        assert _row() == STORED


def test_an_operator_saves_the_card_with_the_target_unchanged(app, operator_client, stored_smtp):
    r = _patch(operator_client, dict(FORM, from_name='Certificates', smtp_content_type='text'))
    assert r.status_code == 200, r.data
    with app.app_context():
        row = _row()
    assert (row['smtp_from_name'], row['smtp_content_type']) == ('Certificates', 'text')
    assert row['smtp_host'] == 'relay.example.com'


def test_no_port_is_a_target_of_its_own(app, operator_client, stored_smtp):
    with app.app_context():
        SMTPConfig.query.first().smtp_port = None
        db.session.commit()
    r = _patch(operator_client, {'smtp_port': 587})
    assert r.status_code == 403 and 'smtp_port' in r.get_json()['message'], r.data
    # Sent back as the GET gives it, it is not a move
    assert _patch(operator_client, {'smtp_port': None, 'from_name': 'Certificates'}).status_code == 200


def test_the_default_port_of_a_first_row_is_not_a_move(app, operator_client, stored_smtp):
    with app.app_context():
        SMTPConfig.query.delete()
        db.session.commit()
    try:
        r = _patch(operator_client, {'smtp_port': 587, 'from_name': 'Certificates'})
        assert r.status_code == 200, r.data
    finally:
        with app.app_context():
            if SMTPConfig.query.first() is None:
                db.session.add(SMTPConfig())
                db.session.commit()


def test_an_operator_cannot_move_the_oauth_endpoints(app, operator_client, stored_smtp):
    with app.app_context():
        row = SMTPConfig.query.first()
        row.smtp_auth, row.smtp_auth_method, row.smtp_oauth_provider = True, 'oauth2', 'custom'
        row.smtp_oauth_authorize_url = 'https://idp.example.com/authorize'
        row.smtp_oauth_token_url = 'https://idp.example.com/token'
        db.session.commit()
    r = _patch(operator_client, {'smtp_oauth_token_url': 'https://idp.attacker.example/token'})
    assert r.status_code == 403, r.data
    assert 'smtp_oauth_token_url' in r.get_json()['message']
    r = _patch(operator_client, {'smtp_oauth_redirect_uri': 'https://attacker.example/cb'})
    assert r.status_code == 403, r.data
    with app.app_context():
        assert SMTPConfig.query.first().smtp_oauth_token_url == 'https://idp.example.com/token'


@pytest.mark.parametrize('body', [{'redirect_uri': 'https://attacker.example/cb'}, {}])
def test_an_operator_cannot_start_an_oauth_consent(app, operator_client, stored_smtp, body):
    """A consent picks the mailbox that sends: the operator would sign in with its own."""
    r = operator_client.post(f'{URL}/oauth/authorize-url', data=json.dumps(body),
                             content_type='application/json')
    assert r.status_code == 403, r.data


def _sign_in_with_password(app):
    with app.app_context():
        row = SMTPConfig.query.first()
        row.smtp_auth, row.smtp_auth_method, row.smtp_user = True, 'password', 'mailer@example.com'
        row.smtp_password = 'old-secret'
        db.session.commit()


def test_an_operator_cannot_change_the_smtp_account(app, operator_client, stored_smtp):
    """The account signs the mail as much as the host does."""
    _sign_in_with_password(app)
    r = _patch(operator_client, {'smtp_username': 'mine@attacker.example',
                                 'smtp_password': 'attacker-secret'})
    assert r.status_code == 403, r.data
    assert 'smtp_username' in r.get_json()['message']
    with app.app_context():
        db.session.expire_all()
        assert SMTPConfig.query.first().smtp_user == 'mailer@example.com'


def test_an_operator_types_the_password_of_the_same_account(app, operator_client, stored_smtp):
    _sign_in_with_password(app)
    r = _patch(operator_client, {'smtp_username': 'mailer@example.com',
                                 'smtp_password': 'rotated-secret'})
    assert r.status_code == 200, r.data
    with app.app_context():
        db.session.expire_all()
        assert SMTPConfig.query.first().smtp_password == 'rotated-secret'


def test_an_operator_cannot_change_the_oauth_client(app, operator_client, stored_smtp):
    with app.app_context():
        row = SMTPConfig.query.first()
        row.smtp_auth, row.smtp_auth_method, row.smtp_oauth_provider = True, 'oauth2', 'google'
        row.smtp_oauth_client_id = 'ucm-client'
        db.session.commit()
    r = _patch(operator_client, {'smtp_oauth_client_id': 'attacker-client'})
    assert r.status_code == 403, r.data
    assert 'smtp_oauth_client_id' in r.get_json()['message']
    with app.app_context():
        db.session.expire_all()
        assert SMTPConfig.query.first().smtp_oauth_client_id == 'ucm-client'


def test_the_admin_moves_the_target(app, auth_client, stored_smtp):
    r = _patch(auth_client, {'smtp_host': 'relay2.example.com', 'smtp_port': 465,
                             'smtp_security': 'ssl'})
    assert r.status_code == 200, r.data
    with app.app_context():
        assert _row()['smtp_host'] == 'relay2.example.com'


def test_the_auditor_writes_nothing(app, auditor_client, stored_smtp):
    assert _patch(auditor_client, {'from_name': 'x'}).status_code == 403
    with app.app_context():
        assert _row() == STORED


@pytest.mark.parametrize('method, path, body', [
    ('patch', '/template', {'template': "<img src='https://x.example/?{{content}}'>"}),
    ('post', '/template/reset', None),
])
def test_an_operator_cannot_rewrite_the_mail_template(app, operator_client, stored_smtp,
                                                      method, path, body):
    """The template wraps every reset link: rewriting it is moving the target."""
    with app.app_context():
        SMTPConfig.query.first().email_template = '<p>{{content}}</p>'
        db.session.commit()
    r = getattr(operator_client, method)(URL + path, data=json.dumps(body or {}),
                                        content_type='application/json')
    assert r.status_code == 403, r.data
    with app.app_context():
        db.session.expire_all()
        assert SMTPConfig.query.first().email_template == '<p>{{content}}</p>'


def test_the_admin_rewrites_the_mail_template(app, auth_client, stored_smtp):
    r = auth_client.patch(URL + '/template', data=json.dumps({'template': '<p>{{content}}!</p>'}),
                          content_type='application/json')
    assert r.status_code == 200, r.data
    assert auth_client.post(URL + '/template/reset').status_code == 200
    with app.app_context():
        db.session.expire_all()
        assert SMTPConfig.query.first().email_template is None


# An API key never moves the target, whatever its scopes: a session does
@pytest.fixture(scope='module')
def keys(auth_client):
    made = {}
    for name, scopes in (('star', ['*']), ('settings', ['write:settings', 'admin:settings'])):
        r = auth_client.post('/api/v2/account/apikeys', data=json.dumps(
            {'password': 'changeme123', 'name': f'smtp-target-{name}', 'permissions': scopes}),
            content_type='application/json')
        assert r.status_code == 201, r.data
        made[name] = r.get_json()['data']
    yield {name: key['key'] for name, key in made.items()}
    for key in made.values():
        auth_client.delete(f"/api/v2/account/apikeys/{key['id']}")


def _as_key(app, key, method, path, body=None):
    return getattr(app.test_client(), method)(
        URL + path, data=json.dumps(body or {}), content_type='application/json',
        headers={'X-API-Key': key})


@pytest.mark.parametrize('key', ['star', 'settings'])
@pytest.mark.parametrize('body, named', [
    ({'smtp_host': 'mail.attacker.example'}, 'smtp_host'),
    ({'from_email': 'x@attacker.example'}, 'from_email'),
    ({'smtp_auth_method': 'oauth2'}, 'smtp_auth_method'),
    (dict(FORM, smtp_host='mail.attacker.example'), 'smtp_host'),
])
def test_an_api_key_cannot_move_the_smtp_target(app, keys, stored_smtp, key, body, named):
    r = _as_key(app, keys[key], 'patch', '', body)
    assert r.status_code == 403, r.data
    message = r.get_json()['message']
    assert named in message and 'signed-in session' in message, message
    with app.app_context():
        assert _row() == STORED


def test_an_api_key_saves_the_card_with_the_target_unchanged(app, keys, stored_smtp):
    r = _as_key(app, keys['settings'], 'patch', '', dict(FORM, from_name='Certificates'))
    assert r.status_code == 200, r.data
    with app.app_context():
        assert _row()['smtp_from_name'] == 'Certificates'


@pytest.mark.parametrize('method, path, body', [
    ('post', '/oauth/authorize-url', {}),
    ('get', '/oauth/callback', None),
    ('patch', '/template', {'template': "<img src='https://x.example/?{{content}}'>"}),
    ('post', '/template/reset', None),
])
def test_an_api_key_cannot_rewrite_the_mail_or_pick_its_mailbox(app, keys, stored_smtp,
                                                               method, path, body):
    with app.app_context():
        SMTPConfig.query.first().email_template = '<p>{{content}}</p>'
        db.session.commit()
    r = _as_key(app, keys['star'], method, path, body)
    assert r.status_code == 403, r.data
    assert 'interactive session' in r.get_json()['message']
    with app.app_context():
        db.session.expire_all()
        assert SMTPConfig.query.first().email_template == '<p>{{content}}</p>'
