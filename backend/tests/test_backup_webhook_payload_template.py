"""The payload template of a webhook (#526) travels in the archive; one written before 3.13 has none."""
import uuid

import pytest

from models import db
from services.webhook_service import WebhookEndpoint
from tests.test_backup_cross_installation import PASSWORD, Keys, _installation, _only, _service

TEMPLATE = '{"title": "UCM: {{event}}", "texte": "é {{summary}}"}'


def _row(name, template):
    db.session.add(WebhookEndpoint(name=name, url='https://receiver.example.net/', payload_template=template))
    db.session.commit()


@pytest.mark.parametrize('mode', ['merge', 'replace'])
@pytest.mark.parametrize('held', [None, '{"old": 1}'])
def test_the_template_is_archived_and_restored(app, tmp_path, mode, held):
    name = f'archived-{uuid.uuid4().hex[:6]}'
    with _installation(app, f"sqlite:///{tmp_path / 'source.db'}", Keys(tmp_path, 'source')), app.app_context():
        _row(name, TEMPLATE)
        blob = _service().create_backup(PASSWORD, include=_only('webhook_endpoints'))
    with _installation(app, f"sqlite:///{tmp_path / 'target.db'}", Keys(tmp_path, 'target')), app.app_context():
        if held:
            _row(name, held)
        _service().restore_backup(blob, PASSWORD, mode=mode)
        assert WebhookEndpoint.query.filter_by(name=name).one().payload_template == TEMPLATE


@pytest.mark.parametrize('mode', ['merge', 'replace'])
def test_an_archive_written_before_the_field_is_restored(app, tmp_path, monkeypatch, mode):
    """The archive of a 3.12: its rows do not hold the key."""
    from services.backup import manifest
    name = f'older-{uuid.uuid4().hex[:6]}'
    section = manifest.SECTIONS['webhook_endpoints']
    with _installation(app, f"sqlite:///{tmp_path / 'source.db'}", Keys(tmp_path, 'source')), app.app_context():
        _row(name, TEMPLATE)
        with monkeypatch.context() as patched:
            patched.setitem(section.exclude, 'payload_template', 'as 3.12 wrote it')
            blob = _service().create_backup(PASSWORD, include=_only('webhook_endpoints'))
    with _installation(app, f"sqlite:///{tmp_path / 'target.db'}", Keys(tmp_path, 'target')), app.app_context():
        _service().restore_backup(blob, PASSWORD, mode=mode)
        row = WebhookEndpoint.query.filter_by(name=name).one()
        assert row.payload_template is None and row.url == 'https://receiver.example.net/'
