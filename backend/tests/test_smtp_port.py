"""PATCH /settings/email: a port that is none answers 400, and what the GET gives is accepted back."""
import pytest

from models import db
from models.email_notification import SMTPConfig

URL = '/api/v2/settings/email'


@pytest.fixture
def row(app, auth_client):
    """An SMTP row with a stored password; what was there before is put back."""
    columns = [c.name for c in SMTPConfig.__table__.columns]
    with app.app_context():
        kept = [{c: getattr(r, c) if hasattr(r, c) else getattr(r, '_' + c) for c in columns} for r in SMTPConfig.query]
        SMTPConfig.query.delete()
        smtp = SMTPConfig(smtp_host='mail.example.com', smtp_port=587, smtp_user='ucm', smtp_from='ucm@example.com',
                          smtp_auth=True, smtp_auth_method='password', enabled=False)
        smtp.smtp_password = 'kept'
        db.session.add(smtp)
        db.session.commit()
    yield
    with app.app_context():
        SMTPConfig.query.delete()
        if kept:
            db.session.execute(SMTPConfig.__table__.insert(), kept)
        db.session.commit()


def _port(app):
    with app.app_context():
        smtp = SMTPConfig.query.one()
        return smtp.smtp_port, smtp.smtp_password


@pytest.mark.parametrize('port', ['abc', '', '9' * 5000, 0, 70000, True, 587.5, [587], {}], ids=lambda p: str(p)[:12])
def test_a_port_that_is_none_is_refused(app, auth_client, row, port):
    r = auth_client.patch(URL, json={'smtp_port': port, 'smtp_password': 'typed'})
    assert r.status_code == 400 and 'smtp_port' in r.get_json()['message'], r.data
    assert _port(app) == (587, 'kept')


def _no_port(app, **values):
    with app.app_context():
        SMTPConfig.query.update({'smtp_port': None, **values})
        db.session.commit()


def test_a_row_without_a_port_goes_there_and_back(app, auth_client, row):
    _no_port(app)
    shown = auth_client.get(URL).get_json()['data']
    assert shown['smtp_port'] is None
    r = auth_client.patch(URL, json=shown)
    assert r.status_code == 200, r.get_json()
    assert _port(app) == (None, 'kept')


def test_the_first_port_typed_is_another_target_than_none(app, auth_client, row):
    _no_port(app)
    r = auth_client.patch(URL, json={'smtp_port': '587'})
    assert r.status_code == 400
    assert r.get_json()['details'] == {'code': 'secret_required_for_target', 'fields': ['smtp_port']}
    assert _port(app) == (None, 'kept')
    assert auth_client.patch(URL, json={'smtp_port': '587', 'smtp_password': 'typed'}).status_code == 200
    assert _port(app) == (587, 'typed')
    # And none is another than 587
    assert auth_client.patch(URL, json={'smtp_port': None}).status_code == 400


def test_a_first_server_saved_without_a_port_has_none(app, auth_client, row):
    with app.app_context():
        SMTPConfig.query.delete()
        db.session.commit()
    assert auth_client.patch(URL, json={'smtp_host': 'mail.example.com', 'smtp_port': None}).status_code == 200
    assert auth_client.get(URL).get_json()['data']['smtp_port'] is None
    with app.app_context():
        SMTPConfig.query.delete()
        db.session.commit()
    # Left out, it is the default one
    assert auth_client.patch(URL, json={'smtp_host': 'mail.example.com'}).status_code == 200
    assert auth_client.get(URL).get_json()['data']['smtp_port'] == 587


@pytest.mark.parametrize('missing, ssl', [({}, False), ({}, True), ({'smtp_port': 587, 'smtp_from': ' '}, False)],
                         ids=['port', 'port-tls', 'from'])
def test_nothing_is_sent_without_a_port_or_a_sender(app, auth_client, row, monkeypatch, missing, ssl):
    from services import email_service
    opened = []
    for name in ('SMTP', 'SMTP_SSL'):
        monkeypatch.setattr(email_service.smtplib, name, lambda *a, **k: opened.append(a) or (_ for _ in ()).throw(OSError('reached')))
    _no_port(app, enabled=True, smtp_use_ssl=ssl, **missing)
    with app.app_context():
        tested = email_service.EmailService.test_connection()
        sent = email_service.EmailService.send_email(['ops@example.com'], 'Subject', '<p>Body</p>')
    assert sent == tested == (False, 'SMTP configuration incomplete (host, port, from required)')
    assert opened == []
    r = auth_client.post(URL + '/test', json={'email': 'ops@example.com'})
    assert 'incomplete' in str(r.get_json()) and opened == []


def test_under_oauth2_the_first_port_erases_the_token_and_asks_no_secret(app, auth_client, row):
    with app.app_context():
        smtp = SMTPConfig.query.one()
        smtp.smtp_port, smtp.smtp_auth_method, smtp.smtp_oauth_provider = None, 'oauth2', 'google'
        smtp.smtp_oauth_client_secret, smtp.smtp_oauth_refresh_token = 'client', 'token'
        db.session.commit()
    assert auth_client.patch(URL, json={'smtp_port': 587}).status_code == 200
    with app.app_context():
        smtp = SMTPConfig.query.one()
        assert (smtp.smtp_port, smtp.smtp_oauth_client_secret, smtp.smtp_oauth_refresh_token) == (587, 'client', None)
