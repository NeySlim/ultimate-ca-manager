"""DNS credential labels are translated by client keys; the registry and en.json must agree.

The server schema stays English (API clients read it); the UI looks up
dnsProviderFields.<type>.<field>.label/.help and falls back to the server text.
"""
import json
import os
import uuid

from models import db
from models.acme_models import DnsProvider
from services.acme.dns_providers import PROVIDER_REGISTRY

EN_JSON = os.path.join(os.path.dirname(__file__), '..', '..', 'frontend', 'src', 'i18n', 'locales', 'en.json')


def _registry_texts():
    texts = {}
    for ptype, cls in PROVIDER_REGISTRY.items():
        for field in cls.get_credential_schema():
            for part in ('label', 'help'):
                if field.get(part):
                    texts[(ptype, field['name'], part)] = field[part]
    return texts


def _en_texts():
    with open(EN_JSON, encoding='utf-8') as fh:
        tree = json.load(fh).get('dnsProviderFields', {})
    return {(p, f, part): text for p, fields in tree.items()
            for f, parts in fields.items() for part, text in parts.items()}


def test_every_registry_field_has_its_en_key_with_the_server_text():
    en = _en_texts()
    wrong = {k: (v, en.get(k)) for k, v in _registry_texts().items() if en.get(k) != v}
    assert not wrong, f'missing or different in en.json dnsProviderFields: {sorted(wrong)[:10]}'


def test_no_orphan_key_in_en_json():
    orphans = set(_en_texts()) - set(_registry_texts())
    assert not orphans, f'en.json keys without a registry field: {sorted(orphans)[:10]}'


def test_refused_test_record_carries_a_reason_code(app, auth_client, monkeypatch):
    class Refusing:
        def create_txt_record(self, *_a, **_k):
            return False, 'zone not found'

    with app.app_context():
        row = DnsProvider(name=f'man-{uuid.uuid4().hex[:6]}', provider_type='manual')
        db.session.add(row)
        db.session.commit()
        pid = row.id
    monkeypatch.setattr('services.acme.dns_providers.create_provider', lambda *_a, **_k: Refusing())
    r = auth_client.post('/api/v2/acme/domains/test', json={'domain': 'example.com', 'dns_provider_id': pid})
    body = r.get_json()
    assert r.status_code == 400
    assert body['details']['reason'] == 'record_create_failed'
    assert body['details']['provider_message'] == 'zone not found'


def test_undeletable_test_record_carries_a_reason_code(app, auth_client, monkeypatch):
    class Stuck:
        def create_txt_record(self, *_a, **_k):
            return True, ''

        def delete_txt_record(self, *_a, **_k):
            return False, 'forbidden'

    with app.app_context():
        row = DnsProvider(name=f'man-{uuid.uuid4().hex[:6]}', provider_type='manual')
        db.session.add(row)
        db.session.commit()
        pid = row.id
    monkeypatch.setattr('services.acme.dns_providers.create_provider', lambda *_a, **_k: Stuck())
    monkeypatch.setattr('time.sleep', lambda *_a: None)
    r = auth_client.post('/api/v2/acme/domains/test', json={'domain': 'example.com', 'dns_provider_id': pid})
    body = r.get_json()
    assert r.status_code == 400
    assert body['details']['reason'] == 'record_delete_failed'
    assert body['details']['provider_message'] == 'forbidden'
