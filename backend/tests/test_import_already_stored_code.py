"""A 409 that means "already stored" says so by its code (already_stored), so a client can tell it
from the other conflicts of an import (several matching records, a key changed meanwhile)."""
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from tests.conftest import get_json

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _pem(cn, ca=False):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def _import(client, pem, path='/api/v2/certificates/import'):
    return client.post(path, data={'pem_content': pem, 'update_existing': 'false'}, content_type='multipart/form-data')


def _code(response):
    return ((get_json(response) or {}).get('details') or {}).get('code')


@pytest.mark.parametrize('path, ca', [('/api/v2/certificates/import', False), ('/api/v2/cas/import', True)])
def test_a_second_import_is_refused_as_already_stored(auth_client, path, ca):
    pem = _pem(f'stored-{uuid.uuid4().hex[:8]}.example.com', ca=ca)
    assert _import(auth_client, pem, path).status_code in (200, 201)
    r = _import(auth_client, pem, path)
    assert r.status_code == 409, r.data
    assert _code(r) == 'already_stored'


def test_a_certificate_already_in_the_trust_store_is_already_stored(auth_client):
    pem = _pem(f'Trusted {uuid.uuid4().hex[:8]}', ca=True)
    body = {'name': 'already stored test', 'certificate_pem': pem, 'purpose': 'root_ca'}
    first = auth_client.post('/api/v2/truststore', data=json.dumps(body), content_type='application/json')
    assert first.status_code in (200, 201), first.data
    try:
        r = auth_client.post('/api/v2/truststore', data=json.dumps(body), content_type='application/json')
        assert r.status_code == 409, r.data
        assert _code(r) == 'already_stored'
    finally:
        auth_client.delete(f"/api/v2/truststore/{get_json(first)['data']['id']}")
