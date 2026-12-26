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


def test_a_row_without_a_port_goes_there_and_back(app, auth_client, row):
    with app.app_context():
        # The column's default stands in for an ORM value of None
        SMTPConfig.query.update({'smtp_port': None})
        db.session.commit()
    shown = auth_client.get(URL).get_json()['data']
    assert shown['smtp_port'] is None
    r = auth_client.patch(URL, json=shown)
    assert r.status_code == 200, r.get_json()
    assert _port(app) == (None, 'kept')
    # The first port typed is not another target than the default one
    assert auth_client.patch(URL, json={'smtp_port': '587'}).status_code == 200
    assert _port(app) == (587, 'kept')
