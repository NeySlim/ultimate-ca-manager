"""An attachment is encoded a chunk at a time, into the bytes the whole message gave before."""
import email.generator
import smtplib
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from types import SimpleNamespace

import pytest

import services.email_service as email_module
from services.email_service import EmailService
from utils.datetime_utils import utc_now

NOW = utc_now()


def _sent(app, monkeypatch, attachments):
    """What goes on the wire, through smtplib's own ``sendmail`` and ``data``."""
    config = SimpleNamespace(enabled=True, smtp_content_type='html', smtp_from='ucm@example.test',
                             smtp_from_name='UCM é', smtp_host='mail.example.test', smtp_port=25,
                             delivery_state='ready')
    wire = []

    class Server(smtplib.SMTP):
        does_esmtp = False

        def ehlo_or_helo_if_needed(self):
            pass

        def mail(self, *a, **k):
            return 250, b''

        def rcpt(self, *a, **k):
            return 250, b''

        def putcmd(self, *a):
            self.data_asked = True

        def getreply(self):
            return (354 if not wire else 250), b''

        def send(self, s):
            wire.append(s)

        def quit(self):
            pass

    monkeypatch.setattr(EmailService, 'get_smtp_config', staticmethod(lambda: config))
    monkeypatch.setattr(email_module, '_smtp_connect', lambda cfg, timeout: Server())
    monkeypatch.setattr(email_module, '_smtp_authenticate', lambda server, cfg: None)
    monkeypatch.setattr(email_module, 'utc_now', lambda: NOW)
    boundaries = iter(range(1000))
    monkeypatch.setattr(email.generator.Generator, '_make_boundary',
                        classmethod(lambda cls, text=None: f'=={next(boundaries)}=='))
    with app.app_context():
        ok, message = EmailService.send_email(
            recipients=['ops@example.test'], subject='Report é', body_html='<p>.x\n.y</p>', body_text='.hi\n',
            notification_type='report', attachments=attachments)
    assert ok, message
    return b''.join(wire)


def _whole(attachments):
    """The message as it was built before, quoted as ``SMTP.data`` quotes it."""
    boundaries = iter(range(1000))
    body = MIMEMultipart('alternative')
    body.attach(MIMEText('.hi\n', 'plain', 'utf-8'))
    body.attach(MIMEText('<p>.x\n.y</p>', 'html', 'utf-8'))
    msg = MIMEMultipart('mixed')
    msg.attach(body)
    for filename, content, mimetype in attachments:
        part = MIMEApplication(content, _subtype=mimetype.split('/', 1)[1])
        part.replace_header('Content-Type', mimetype)
        part.add_header('Content-Disposition', 'attachment', filename=filename)
        msg.attach(part)
    msg['Subject'] = 'Report é'
    msg['From'] = 'UCM é <ucm@example.test>'
    msg['To'] = 'ops@example.test'
    msg['Date'] = NOW.strftime('%a, %d %b %Y %H:%M:%S +0000')
    original = email.generator.Generator._make_boundary
    email.generator.Generator._make_boundary = classmethod(lambda cls, text=None: f'=={next(boundaries)}==')
    try:
        text = msg.as_string()
    finally:
        email.generator.Generator._make_boundary = original
    data = smtplib._quote_periods(smtplib._fix_eols(text).encode('ascii'))
    return data + (b'' if data.endswith(b'\r\n') else b'\r\n') + b'.\r\n'


CHUNK = 57 * 4096


@pytest.mark.parametrize('sizes', [(0,), (1,), (56,), (57,), (58,), (CHUNK - 1,), (CHUNK,), (CHUNK + 1,),
                                   (3 * CHUNK + 5, 0, 2)])
def test_the_message_is_the_one_built_whole(app, monkeypatch, sizes):
    attachments = [(f'r é{i}.csv', (b'.a,b\r\n\n' * (size // 7 + 1))[:size], 'text/csv')
                   for i, size in enumerate(sizes)]
    sent = _sent(app, monkeypatch, attachments)
    expected = _whole(attachments)
    assert sent == expected


def test_a_large_attachment_gives_turns(app, monkeypatch):
    turns = []
    monkeypatch.setattr(email_module, 'give_turn', lambda: turns.append(True), raising=False)
    _sent(app, monkeypatch, [('r.csv', b'x' * (20 * CHUNK), 'text/csv')])
    assert len(turns) >= 20
