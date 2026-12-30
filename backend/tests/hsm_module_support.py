"""A SoftHSM token behind slow_pkcs11.c: every call can be made to wait in C, every login is counted."""
import shutil
import subprocess
import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest

from tests.optional_backends import needs

SOFTHSM_MODULE = '/usr/lib/softhsm/libsofthsm2.so'
AVAILABLE = bool(shutil.which('softhsm2-util')) and Path(SOFTHSM_MODULE).exists() and bool(shutil.which('gcc'))
needs_module = needs('softhsm', AVAILABLE, 'needs SoftHSM and gcc')
PIN = '1234'


class Module:
    """The compiled module, its token and what drives them."""

    def __init__(self, root):
        self.root = root
        self.control = root / 'control'
        self.path = str(root / 'slow_pkcs11.so')
        self.label = f'ucm-{uuid.uuid4().hex[:8]}'
        self.env = {'SOFTHSM2_CONF': str(root / 'softhsm2.conf'), 'SLOW_PKCS11_DIR': str(self.control),
                    'SLOW_PKCS11_MODULE': SOFTHSM_MODULE}

    def config(self, pin=PIN, **extra):
        return {'module_path': self.path, 'token_label': self.label, 'user_pin': pin, **extra}

    def slow(self, function, seconds):
        (self.control / function).write_text(str(seconds))

    def quick(self):
        for path in self.control.iterdir():
            if path.name.startswith('C_'):
                path.unlink()

    def _log(self):
        path = self.control / 'log'
        return path.read_text().splitlines() if path.exists() else []

    def logins(self):
        return sum(line.startswith('login') for line in self._log())

    def overlaps(self):
        return self._log().count('OVERLAP')

    @contextmanager
    def session(self):
        """The token opened outside UCM, as its administrator would."""
        import pkcs11
        with pkcs11.lib(self.path).get_token(token_label=self.label).open(rw=True, user_pin=self.pin) as session:
            yield session

    pin = PIN

    def change_pin(self, new):
        with self.session() as session:
            session.set_pin(self.pin, new)
        self.pin = new


@pytest.fixture
def module(tmp_path, monkeypatch):
    import pkcs11
    built = Module(tmp_path)
    for name in ('tokens', 'control'):
        (tmp_path / name).mkdir()
    (tmp_path / 'softhsm2.conf').write_text(
        f'directories.tokendir = {tmp_path / "tokens"}\nobjectstore.backend = file\nlog.level = ERROR\n')
    for name, value in built.env.items():
        monkeypatch.setenv(name, value)
    source = Path(__file__).with_name('slow_pkcs11.c')
    subprocess.run(['gcc', '-shared', '-fPIC', '-o', built.path, str(source), '-ldl'], check=True)
    subprocess.run(['softhsm2-util', '--init-token', '--free', '--label', built.label, '--pin', PIN,
                    '--so-pin', '5678'], check=True, capture_output=True)
    pkcs11.unload(SOFTHSM_MODULE)  # the library reads SOFTHSM2_CONF once, when loaded
    yield built
    built.quick()
    pkcs11.unload(built.path)


def hsm_ca(client, module, algorithm='EC-P256', **config):
    """(provider id, CA as the API returns it): a root whose key was generated on the token."""
    r = client.post('/api/v2/hsm/providers', json={
        'name': f'module-{uuid.uuid4().hex[:8]}', 'type': 'pkcs11', 'config': module.config(**config)})
    assert r.status_code == 201, r.data
    provider_id = r.get_json()['data']['id']
    r = client.post('/api/v2/cas', json={
        'type': 'root', 'commonName': f'HSM root {uuid.uuid4().hex[:8]}', 'organization': 'T', 'validityYears': 5,
        'hsm_provider_id': provider_id, 'hsm_key_label': f'k-{uuid.uuid4().hex[:8]}',
        'hsm_key_algorithm': algorithm})
    assert r.status_code == 201, r.data
    ca = r.get_json()['data']
    r = client.patch(f"/api/v2/cas/{ca['id']}", json={'ocsp_enabled': True, 'cdp_enabled': True})
    assert r.status_code == 200, r.data
    return provider_id, ca


def issue(client, ca_id, name=None):
    name = name or f'{uuid.uuid4().hex[:8]}.test'
    return client.post('/api/v2/certificates', json={
        'ca_id': ca_id, 'cn': name, 'san_dns': [name], 'validity_days': 30, 'key_type': 'EC',
        'key_size': 'P-256', 'certificate_type': 'server'})


def ocsp_request(app, ca_id, serial=4242):
    """A request about *serial* with a nonce, which no cached response answers."""
    import base64
    import os
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.x509 import ocsp
    from models import CA, db
    with app.app_context():
        cert = x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca_id).crt))
    digest = hashes.Hash(hashes.SHA256())
    digest.update(cert.subject.public_bytes())
    key = hashes.Hash(hashes.SHA256())
    from asn1crypto.core import Sequence
    spki = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    key.update(Sequence.load(spki)[1].contents[1:])  # the bit string without its count of unused bits
    return (ocsp.OCSPRequestBuilder()
            .add_certificate_by_hash(digest.finalize(), key.finalize(), serial, hashes.SHA256())
            .add_extension(x509.OCSPNonce(os.urandom(16)), critical=False)
            .build().public_bytes(serialization.Encoding.DER))


def ask_ocsp(app, client, ca_id):
    """The status name an anonymous client reads."""
    from cryptography.x509 import ocsp
    r = client.post('/ocsp', data=ocsp_request(app, ca_id), content_type='application/ocsp-request')
    return ocsp.load_der_ocsp_response(r.data).response_status.name
