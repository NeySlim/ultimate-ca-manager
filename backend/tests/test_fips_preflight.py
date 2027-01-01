"""FIPS preflight: each detector finds what FIPS mode will refuse, on SQLite
and on PostgreSQL, and a clean standard instance has nothing to report.

Every case seeds an installation of its own (a SQLite file, or a schema of
this file's own on the PostgreSQL bench) inside a transaction it rolls back.
"""
import base64
import json
import logging
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, mldsa, rsa
from cryptography.x509.oid import NameOID
from sqlalchemy import create_engine, text

import fips_mode
from config.settings import Config
from models import UserSSOIdentity
from models import (CA, AcmeClientOrder, Certificate, CertificatePolicy, CertificateTemplate,
                    DeployTarget, DnsProvider, HsmKey, HsmProvider, MicrosoftCA, SSHCertificate,
                    SSHCertificateAuthority, SystemConfig, User, db)
from services import fips_preflight
from tests.own_thread import on_this_thread
from tests.test_backup_cross_installation import _bound_to
from utils.datetime_utils import utc_now
from utils.db_url import postgres_gssenc_problem, postgres_tls_problem
from utils.key_algorithms import mldsa_supported
from utils.password_hash import hash_password

_PG_URL = os.environ.get('UCM_TEST_PG_URL')
SCRYPT_HASH = 'scrypt:32768:8:1$abcdefgh$' + 'ab' * 64

BACKENDS = [
    pytest.param('sqlite', id='sqlite'),
    pytest.param('postgresql', id='postgresql', marks=[
        pytest.mark.postgres,
        pytest.mark.skipif(not _PG_URL, reason='UCM_TEST_PG_URL not set')]),
]


@contextmanager
def _pg_schema():
    name = f'fips_preflight_{os.getpid()}'
    admin = create_engine(_PG_URL, pool_pre_ping=True)
    try:
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS {name} CASCADE'))
            connection.execute(text(f'CREATE SCHEMA {name}'))
        separator = '&' if '?' in _PG_URL else '?'
        yield f'{_PG_URL}{separator}options=-csearch_path%3D{name}'
    finally:
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS {name} CASCADE'))
        admin.dispose()


@pytest.fixture(scope='module', params=BACKENDS)
def installation(request, app, tmp_path_factory):
    if request.param == 'sqlite':
        url = f"sqlite:///{tmp_path_factory.mktemp('fips-preflight') / 'ucm.db'}"
        with _bound_to(app, url):
            yield request.param
    else:
        with _pg_schema() as url, _bound_to(app, url, is_postgresql=True):
            yield request.param


@pytest.fixture
def session(app, installation, monkeypatch, tmp_path):
    """An app context on the installation; nothing seeded survives the test."""
    monkeypatch.setattr(Config, 'BACKUP_DIR', tmp_path / 'backups', raising=False)
    (tmp_path / 'backups').mkdir()
    monkeypatch.setitem(app.config, 'HTTPS_CERT_PATH', tmp_path / 'absent.pem')
    monkeypatch.setitem(app.config, 'SQLALCHEMY_DATABASE_URI', 'sqlite:///:memory:')
    with app.app_context():
        assert db.engine.dialect.name == installation
        try:
            yield db.session
        finally:
            db.session.rollback()


def _finding(report, detector_id):
    found = [f for f in report['findings'] if f['id'] == detector_id]
    return found[0] if found else None


def _assert_found(detector_id, count, *needles):
    report = fips_preflight.run()
    assert report['errors'] == []
    finding = _finding(report, detector_id)
    assert finding is not None, f'{detector_id} found nothing'
    assert finding['count'] == count
    for needle in needles:
        assert any(needle in example for example in finding['examples']), finding['examples']
    return finding


# --- material ---------------------------------------------------------------

def _certificate(key, cn='preflight.test', days=365):
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=days)))
    digest = None if isinstance(key, (ed25519.Ed25519PrivateKey, mldsa.MLDSA65PrivateKey)) else hashes.SHA256()
    return builder.sign(key, digest)


def _stored(cert):
    return base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode()


def _ca(key, descr):
    ca = CA(refid=str(uuid.uuid4()), descr=descr, crt=_stored(_certificate(key, descr)))
    db.session.add(ca)
    db.session.flush()
    return ca


def _ed25519():
    return ed25519.Ed25519PrivateKey.generate()


def _rsa(bits):
    return rsa.generate_private_key(public_exponent=65537, key_size=bits)


def _leaf(descr, key=None, untyped=False, **extra):
    """An active certificate; key_algo follows crt, as on every issuance path."""
    cert = Certificate(refid=str(uuid.uuid4()), descr=descr, subject_cn=descr,
                       crt=_stored(_certificate(key or ec.generate_private_key(ec.SECP256R1()))),
                       valid_to=utc_now() + timedelta(days=30), **extra)
    if untyped:
        cert.key_algo = None
    db.session.add(cert)
    db.session.flush()
    return cert


def _config(key, value):
    db.session.add(SystemConfig(key=key, value=value))
    db.session.flush()


def _openssh_public(key):
    return key.public_key().public_bytes(serialization.Encoding.OpenSSH,
                                         serialization.PublicFormat.OpenSSH).decode()


def _ssh_ca(descr, key_type, key):
    ca = SSHCertificateAuthority(descr=descr, ca_type='user', public_key=_openssh_public(key),
                                 private_key='unused', key_type=key_type, fingerprint=descr)
    db.session.add(ca)
    db.session.flush()
    return ca


# --- one case per detector ----------------------------------------------------

@pytest.mark.parametrize('spelling, approved', [
    ('RSA 2048', True), ('RSA-4096', True), ('RSA 8192', True), ('EC secp256r1', True),
    ('EC-P384', True), ('RSA 1024', False), ('RSA-1024', False), ('Ed25519', False),
    ('ED448', False), ('EC brainpoolP256r1', False), ('DSA 2048', False), ('', False),
])
def test_stored_label_approved(spelling, approved):
    assert fips_preflight.stored_label_approved(spelling) is approved


def test_users_password_scrypt(session):
    session.add(User(username='scrypt-user', email='s@example.com', password_hash=SCRYPT_HASH))
    session.add(User(username='pbkdf2-user', email='p@example.com',
                     password_hash=hash_password('a long password')))
    sso = User(username='sso-user', email='o@example.com', password_hash=SCRYPT_HASH)
    sso.sso_identities.append(UserSSOIdentity(orphan_of='oauth2:https://idp.example'))
    session.add(sso)
    session.flush()
    _assert_found('users.password_scrypt', 1, 'scrypt-user')


def test_users_backup_codes_scrypt(session):
    session.add(User(username='codes-user', email='c@example.com',
                     password_hash=hash_password('a long password'),
                     backup_codes=json.dumps([SCRYPT_HASH, hash_password('code')])))
    session.flush()
    _assert_found('users.backup_codes_scrypt', 1, 'codes-user')


def test_protocol_secrets_scrypt(session):
    from models import WindowsEnrollmentProfile
    _config('est_password', SCRYPT_HASH)
    # The 2.x setting is read by nothing: the Windows profile holds the account
    _config('xcep_password', SCRYPT_HASH)
    session.add(WindowsEnrollmentProfile(name='fips-scrypt', wstep_password=SCRYPT_HASH,
                                         xcep_password='legacy plaintext'))
    session.flush()
    finding = _assert_found('protocols.secret_scrypt', 2, 'EST', 'WSTEP')
    assert finding['severity'] == 'blocker'
    assert not any('XCEP' in example for example in finding['examples'])


def test_ca_eddsa_key(session):
    _ca(ed25519.Ed25519PrivateKey.generate(), 'Edwards Root')
    _ca(ec.generate_private_key(ec.SECP384R1()), 'EC Root')
    _assert_found('ca.eddsa_key', 1, 'Edwards Root')


def test_ca_weak_key(session):
    _ca(rsa.generate_private_key(public_exponent=65537, key_size=1024), 'Short RSA Root')
    _ca(ec.generate_private_key(ec.BrainpoolP256R1()), 'Brainpool Root')
    _ca(rsa.generate_private_key(public_exponent=65537, key_size=3072), 'RSA Root')
    _assert_found('ca.weak_key', 2, 'Short RSA Root (#', 'RSA 1024', 'EC brainpoolP256r1')


needs_mldsa = pytest.mark.skipif(not mldsa_supported(), reason='this build has no ML-DSA')


@needs_mldsa
def test_ca_mldsa_key_is_an_unapproved_algorithm_not_a_weak_key(session):
    _ca(mldsa.MLDSA65PrivateKey.generate(), 'PQ Root')
    _ca(rsa.generate_private_key(public_exponent=65537, key_size=1024), 'Short RSA Root')
    finding = _assert_found('ca.unapproved_algorithm', 1, 'PQ Root (#', 'ML-DSA-65')
    assert 'ML-DSA' in finding['title'] and 'weak' not in finding['title'].lower()
    weak = _assert_found('ca.weak_key', 1, 'Short RSA Root (#')
    assert not any('ML-DSA' in example for example in weak['examples'])
    assert 'ML-DSA' not in weak['title']


@needs_mldsa
def test_ca_mldsa_key_is_named_on_a_build_without_mldsa(session):
    """The registry holds ML-DSA only when the build can use it: the CA is still told by name."""
    from unittest.mock import patch
    from utils import key_algorithms
    _ca(mldsa.MLDSA65PrivateKey.generate(), 'PQ Root Old Build')
    try:
        with patch.object(key_algorithms, 'mldsa_supported', lambda: False):
            key_algorithms._load()
            assert key_algorithms.get('ML-DSA-65') is None
            _assert_found('ca.unapproved_algorithm', 1, 'PQ Root Old Build (#', 'ML-DSA-65')
            assert fips_preflight._ca_weak() == []
    finally:
        key_algorithms._load()


@needs_mldsa
def test_policies_allowing_mldsa_are_named(session):
    session.add(CertificatePolicy(name='pq', rules=json.dumps(
        {'allowed_key_types': ['RSA-2048', 'ML-DSA-65']})))
    session.flush()
    finding = _assert_found('policies.unapproved_key_type', 1, 'pq (#', 'ML-DSA-65')
    assert 'ML-DSA' in finding['title']


def test_eddsa_is_told_without_loading_the_key(session, monkeypatch):
    _ca(ed25519.Ed25519PrivateKey.generate(), 'Unloadable Root')

    def refuse(*_a, **_k):
        raise AssertionError('the key was loaded')
    monkeypatch.setattr(x509.Certificate, 'public_key', refuse, raising=False)
    names = fips_preflight._ca_eddsa()
    assert any('Unloadable Root' in n for n in names)


def test_ssh_ca_eddsa_key(session):
    _ssh_ca('Edwards SSH CA', 'ed25519', ed25519.Ed25519PrivateKey.generate())
    _ssh_ca('ECDSA SSH CA', 'ecdsa-p256', ec.generate_private_key(ec.SECP256R1()))
    _assert_found('ssh_ca.eddsa_key', 1, 'Edwards SSH CA')


def test_ssh_certificates_eddsa_key(session):
    ca = _ssh_ca('Signer', 'ecdsa-p256', ec.generate_private_key(ec.SECP256R1()))
    # One serial per certificate of a CA: the database holds each once
    for serial, (key_id, key_type, valid_to) in enumerate((('alice-ed', 'ed25519', 1), ('bob-ec', 'ecdsa-p256', 1),
                                                           ('old-ed', 'ed25519', -1)), start=1):
        session.add(SSHCertificate(ssh_ca_id=ca.id, cert_type='user', key_id=key_id,
                                   public_key='k', certificate='c', principals='[]', serial=serial,
                                   valid_from=utc_now() - timedelta(days=2),
                                   valid_to=utc_now() + timedelta(days=valid_to),
                                   key_type=key_type, fingerprint=key_id))
    session.flush()
    finding = _assert_found('ssh_certificates.eddsa_key', 1, 'alice-ed')
    assert finding['severity'] == 'info'


def test_deploy_ssh_eddsa_key(session):
    session.add(DeployTarget(name='edwards-host', host='h1', username='u', private_key='x',
                             public_key=_openssh_public(ed25519.Ed25519PrivateKey.generate())))
    session.add(DeployTarget(name='ecdsa-host', host='h2', username='u', private_key='x',
                             public_key=_openssh_public(ec.generate_private_key(ec.SECP256R1()))))
    session.flush()
    _assert_found('deploy.ssh_eddsa_key', 1, 'edwards-host')


def test_deploy_ssh_eddsa_host_key(session):
    for name, pin in (('edwards-pin', 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEd'),
                      ('ecdsa-pin', 'ecdsa-sha2-nistp256 AAAAE2VjZHNh'), ('no-pin', None)):
        session.add(DeployTarget(name=name, host=name, username='u', private_key='x',
                                 host_key=pin))
    session.flush()
    finding = _assert_found('deploy.ssh_eddsa_host_key', 1, 'edwards-pin')
    assert finding['severity'] == 'blocker'


def test_ocsp_responder_unapproved_key(session):
    responder = _leaf('ocsp-responder', _ed25519())
    _config('ocsp_responder_cert_1', str(responder.id))
    _assert_found('ocsp.responder_unapproved_key', 1, 'ocsp-responder')


def test_tsa_signer_unapproved_key(session):
    signer = _leaf('tsa-signer', _rsa(1024))
    _config('tsa_signer_cert_refid', signer.refid)
    _config('tsa_enabled', 'true')
    _assert_found('tsa.signer_unapproved_key', 1, 'tsa-signer')


@needs_mldsa
def test_ocsp_responder_mldsa_key_is_named(session):
    responder = _leaf('pq-responder', mldsa.MLDSA65PrivateKey.generate())
    _config('ocsp_responder_cert_1', str(responder.id))
    finding = _assert_found('ocsp.responder_unapproved_key', 1, 'pq-responder', 'ML-DSA-65')
    assert 'ML-DSA' in finding['title']


@needs_mldsa
def test_tsa_signer_mldsa_key_is_named(session):
    signer = _leaf('pq-tsa', mldsa.MLDSA65PrivateKey.generate())
    _config('tsa_signer_cert_refid', signer.refid)
    _config('tsa_enabled', 'true')
    finding = _assert_found('tsa.signer_unapproved_key', 1, 'pq-tsa', 'ML-DSA-65')
    assert 'ML-DSA' in finding['title']


@needs_mldsa
def test_https_mldsa_key_is_named(session, app, tmp_path, monkeypatch):
    path = tmp_path / 'https_cert.pem'
    path.write_bytes(_certificate(mldsa.MLDSA65PrivateKey.generate()).public_bytes(
        serialization.Encoding.PEM))
    monkeypatch.setitem(app.config, 'HTTPS_CERT_PATH', path)
    finding = _assert_found('https.unapproved_key', 1, 'https_cert.pem: ML-DSA-65')
    assert 'ML-DSA' in finding['title']


def test_certificates_unapproved_key(session):
    _leaf('ed-leaf', _ed25519())
    _leaf('short-leaf', _rsa(1024))
    _leaf('untyped-ed-leaf', _ed25519(), untyped=True)
    _leaf('rsa-leaf', _rsa(3072))
    _leaf('ec-leaf')
    _leaf('revoked-ed-leaf', _ed25519(), revoked=True)
    _leaf('archived-ed-leaf', _ed25519(), archived=True)
    finding = _assert_found('certificates.unapproved_key', 3, 'ed-leaf', 'short-leaf',
                            'untyped-ed-leaf')
    assert finding['severity'] == 'info'


def test_certificates_rsa_sizes_follow_the_fips_rule(session):
    """key_algo decides: odd lengths and moduli over 16384 bits are listed, RSA 8192 is not."""
    for descr, key_algo in (('odd-rsa', 'RSA 2049'), ('huge-rsa', 'RSA 16386'),
                            ('big-rsa', 'RSA 8192'), ('max-rsa', 'RSA 16384')):
        _leaf(descr, key_algo=key_algo)
    _assert_found('certificates.unapproved_key', 2, 'odd-rsa', 'huge-rsa')


def test_templates_unapproved_key_type(session):
    for name, key_type in (('ed-template', 'ED25519'), ('rsa-template', 'RSA-2048'),
                           ('rsa1024-template', 'RSA-1024')):
        session.add(CertificateTemplate(name=name, template_type='custom', key_type=key_type,
                                        extensions_template='{}'))
    session.flush()
    _assert_found('templates.unapproved_key_type', 2, 'ed-template', 'rsa1024-template')


def test_policies_unapproved_key_type(session):
    session.add(CertificatePolicy(name='mixed', rules=json.dumps(
        {'allowed_key_types': ['RSA-2048', 'ED25519', 'ED448']})))
    session.add(CertificatePolicy(name='approved', rules=json.dumps(
        {'allowed_key_types': ['RSA-2048', 'EC-P384']})))
    session.flush()
    _assert_found('policies.unapproved_key_type', 1, 'mixed (#', 'ED25519, ED448')


def test_acme_client_unapproved_key_type(session):
    _config('acme.client.key_type', 'ED25519')
    source = _leaf('acme-source', _ed25519())
    session.add(AcmeClientOrder(domains=json.dumps(['reuse.example']), key_source='reuse',
                                source_certificate_id=source.id))
    session.add(AcmeClientOrder(domains=json.dumps(['fresh.example']), key_type='EC-P256'))
    session.flush()
    _assert_found('acme_client.unapproved_key_type', 2, 'acme.client.key_type', 'reuse.example')


@pytest.mark.skipif(not mldsa_supported(), reason='this build has no ML-DSA')
def test_acme_unapproved_account_key(session):
    from models import AcmeAccount, AcmeClientAccount
    _config('acme.client.account_key_type', 'ML-DSA-44')
    for label, alg in (('pq-ca', 'ML-DSA-87'), ('ec-ca', 'ES256')):
        session.add(AcmeClientAccount(directory_url=f'https://{label}.example/directory', label=label,
                                      email='a@example.test', account_key_algorithm=alg))
    for name, jwk in (('pq-client', {'kty': 'AKP', 'alg': 'ML-DSA-65', 'pub': 'AA'}),
                      ('ec-client', {'kty': 'EC', 'crv': 'P-256', 'x': 'AA', 'y': 'AA'})):
        session.add(AcmeAccount(account_id=name, jwk=json.dumps(jwk), jwk_thumbprint=name, status='valid'))
    for status in ('deactivated', 'revoked'):  # closed: its key signs nothing any more
        session.add(AcmeAccount(account_id=f'pq-{status}', jwk=json.dumps({'kty': 'AKP', 'alg': 'ML-DSA-65', 'pub': 'AA'}),
                                jwk_thumbprint=status, status=status))
    session.flush()
    _assert_found('acme.unapproved_account_key', 3, 'acme.client.account_key_type: ML-DSA-44', 'pq-ca', 'pq-client')


@pytest.mark.skipif(not mldsa_supported(), reason='this build has no ML-DSA')
def test_acme_account_keys_are_read_not_searched_for_a_word(session):
    """Only kty AKP with a known alg is an ML-DSA key; a strange JWK never hides the next ones."""
    from models import AcmeAccount
    rsa_jwk = {'kty': 'RSA', 'e': 'AQAB', 'n': 'AA', 'x': 'AKP'}
    akp = {'kty': 'AKP', 'pub': 'AA'}
    strange = [{**rsa_jwk, 'alg': ['a']}, {**rsa_jwk, 'alg': 'ML-DSA-44'}, akp, {**akp, 'alg': ['ML-DSA-44']},
               {**akp, 'alg': {}}, {**akp, 'alg': None}, {**akp, 'alg': 'ML-DSA-99'}, ['AKP'], 'AKP']
    texts = [json.dumps(jwk) for jwk in strange] + ['{"kty": "AKP"', '"AKP"}']
    for i, stored in enumerate(texts):
        session.add(AcmeAccount(account_id=f'strange-{i}', jwk=stored, jwk_thumbprint=f'strange-{i}', status='valid'))
    session.flush()
    session.add(AcmeAccount(account_id='pq-last', jwk=json.dumps({**akp, 'alg': 'ML-DSA-65'}),
                            jwk_thumbprint='pq-last', status='valid'))
    session.flush()
    _assert_found('acme.unapproved_account_key', 1, 'pq-last')


@pytest.mark.skipif(not mldsa_supported(), reason='this build has no ML-DSA')
def test_acme_mldsa_account_keys_pass_a_module_that_approves_them(session, monkeypatch):
    from models import AcmeClientAccount
    monkeypatch.setattr(fips_mode, 'switch_approves', lambda alg: True)
    _config('acme.client.account_key_type', 'ML-DSA-44')
    session.add(AcmeClientAccount(directory_url='https://pq.example/directory', label='pq-ca',
                                  email='a@example.test', account_key_algorithm='ML-DSA-87'))
    session.flush()
    assert 'acme.unapproved_account_key' not in {f['id'] for f in fips_preflight.run()['findings']}


def _csr_pem(key):
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'csr.example')]))
           .sign(key, None if isinstance(key, (ed25519.Ed25519PrivateKey, mldsa.MLDSA65PrivateKey))
                 else hashes.SHA256()))
    return csr.public_bytes(serialization.Encoding.PEM).decode()


@pytest.mark.skipif(not mldsa_supported(), reason='this build has no ML-DSA')
def test_acme_client_external_csr_keys(session):
    for domain, key in (('ed-csr.example', _ed25519()),
                        ('mldsa-csr.example', mldsa.MLDSA65PrivateKey.generate()),
                        ('rsa-csr.example', _rsa(2048))):
        session.add(AcmeClientOrder(domains=json.dumps([domain]), key_source='csr',
                                    csr_pem=_csr_pem(key)))
    session.flush()
    finding = _assert_found('acme_client.unapproved_key_type', 2,
                            'ed-csr.example', 'mldsa-csr.example (#')
    assert any(e.endswith(': ML-DSA-65') for e in finding['examples']), finding['examples']
    assert not any('rsa-csr.example' in e for e in finding['examples'])


def test_hsm_softhsm(session):
    session.add(HsmProvider(name='Soft', type='pkcs11',
                            config=json.dumps({'module_path': '/usr/lib/softhsm/libsofthsm2.so'})))
    session.add(HsmProvider(name='Hardware', type='pkcs11',
                            config=json.dumps({'module_path': '/usr/lib/vendor/libhsm.so'})))
    session.flush()
    _assert_found('hsm.softhsm', 1, 'Soft')


def test_hsm_gcp_grpc(session):
    session.add(HsmProvider(name='Cloud KMS', type='google-kms', config='{}'))
    session.flush()
    _assert_found('hsm.gcp_grpc', 1, 'Cloud KMS')


def test_hsm_unapproved_keys(session):
    # Signing keys are judged as HsmService.sign judges them; other keys only for ChaCha20
    provider = HsmProvider(name='Bao', type='openbao', config='{}')
    session.add(provider)
    session.flush()
    for label, algorithm, purpose in (('ed-key', 'Ed25519', 'signing'), ('chacha-key', 'ChaCha20', 'encryption'),
                                      ('rsa-key', 'RSA-3072', 'signing'), ('aes-key', 'AES-256', 'encryption'),
                                      ('unreadable', 'UNKNOWN', 'signing'), ('azure-oct', 'oct-HSM', 'signing')):
        session.add(HsmKey(provider_id=provider.id, key_identifier=label, label=label, algorithm=algorithm,
                           key_type='asymmetric' if purpose == 'signing' else 'symmetric', purpose=purpose))
    session.flush()
    finding = _assert_found('hsm.unapproved_keys', 4, 'ed-key', 'chacha-key', 'unreadable', 'azure-oct')
    assert not any(e.startswith(('rsa-key', 'aes-key')) for e in finding['examples']), finding['examples']


def test_dns_tsig_hmac_md5(session):
    for name, algorithm in (('md5-dns', 'hmac-md5'), ('sha-dns', 'hmac-sha256')):
        provider = DnsProvider(name=name, provider_type='rfc2136')
        provider.credentials = json.dumps({'server': 'ns', 'tsig_key_name': 'k',
                                           'tsig_key_secret': 's', 'tsig_algorithm': algorithm})
        session.add(provider)
    session.flush()
    _assert_found('dns.tsig_hmac_md5', 1, 'md5-dns')


def test_short_dns_provider_secrets_and_eab_keys(session):
    """Secrets readable as stored: a provider or account whose secret does not decrypt is not
    listed; the TSIG and webhook cases are covered with the save-time refusal."""
    from models.acme_client_account import AcmeClientAccount
    short_totp = base64.b32encode(b'\x01' * 10).decode()  # 80 bits
    for name, kind, credentials in (
            ('short-constellix', 'constellix', {'api_key': 'a', 'secret_key': 'short'}),
            ('long-constellix', 'constellix', {'api_key': 'a', 'secret_key': 's' * 14}),
            ('short-dme', 'dnsmadeeasy', {'api_key': 'a', 'secret_key': 'short'}),
            ('short-tencent', 'tencentcloud', {'secret_id': 'i', 'secret_key': 's' * 10}),
            ('long-tencent', 'tencentcloud', {'secret_id': 'i', 'secret_key': 's' * 11}),
            ('short-inwx', 'inwx', {'username': 'u', 'password': 'p', 'shared_secret': short_totp}),
            ('plain-inwx', 'inwx', {'username': 'u', 'password': 'p'})):
        provider = DnsProvider(name=name, provider_type=kind)
        provider.credentials = json.dumps(credentials)
        session.add(provider)
    for label, key in (('short-eab', b'e' * 10), ('long-eab', b'e' * 14)):
        session.add(AcmeClientAccount(
            directory_url=f'https://{label}.example/directory', label=label, email='a@example.test',
            eab_kid='kid',
            eab_hmac_key=base64.urlsafe_b64encode(key).rstrip(b'=').decode()))
    session.flush()
    finding = _assert_found('hmac.short_secret', 5, 'short-constellix', 'short-dme',
                            'short-tencent', 'short-inwx', 'short-eab')
    assert not any(e.startswith(('long-', 'plain-')) for e in finding['examples']), finding['examples']


@pytest.mark.parametrize('env, stored, flagged', [
    ('short-key', None, True), ('short-key', 's' * 32, False), ('k' * 32, None, False),
    # Not readable here: a stored key this process cannot open, no SECRET_KEY at all
    ('short-key', 'unopenable', False), (None, None, False)])
def test_session_secret_key_under_14_bytes(session, app, monkeypatch, env, stored, flagged):
    """The key that signs: the stored one, else the environment's."""
    from security import encryption, session_key
    monkeypatch.setitem(app.config, 'SECRET_KEY', env)
    monkeypatch.setitem(app.extensions, 'ucm_session_key', {'env': env})
    if stored:
        monkeypatch.setattr(encryption.key_encryption, 'is_encrypted', lambda value: True)

        def decrypt(value, kind):
            if stored == 'unopenable':
                raise ValueError('another key')
            return stored
        monkeypatch.setattr(encryption, 'decrypt_master_key_value', decrypt)
        _config(session_key.ACTIVE_KEY, 'sealed')
    finding = _finding(fips_preflight.run(), 'session.short_secret_key')
    if flagged:
        assert finding['severity'] == 'blocker' and finding['examples'] == ['9 bytes'], finding
    else:
        assert finding is None, finding


def test_session_secret_key_from_the_environment_is_judged_when_the_stored_one_did_not_open(
        session, app, monkeypatch):
    """At start a stored key that does not open leaves the environment's key signing."""
    from security import encryption, session_key
    monkeypatch.setitem(app.config, 'SECRET_KEY', 'short-key')
    monkeypatch.setitem(app.extensions, 'ucm_session_key', {'env': 'short-key', 'source': 'environment'})
    monkeypatch.setattr(encryption.key_encryption, 'is_encrypted', lambda value: True)

    def decrypt(value, kind):
        raise ValueError('another key')
    monkeypatch.setattr(encryption, 'decrypt_master_key_value', decrypt)
    _config(session_key.ACTIVE_KEY, 'sealed')
    finding = _finding(fips_preflight.run(), 'session.short_secret_key')
    assert finding and finding['examples'] == ['9 bytes'], finding


def test_a_session_key_read_that_fails_leaves_the_session_usable(session, app, monkeypatch):
    """PostgreSQL aborts the transaction of a failed statement: the next check must not inherit it."""
    from sqlalchemy import text
    from models import db
    from security import session_key

    def broken():
        db.session.execute(text('SELECT missing FROM no_such_table_fips36'))
    monkeypatch.setattr(session_key, '_read_rows', broken)
    assert session_key.signing_key(app) is None
    assert db.session.execute(text('SELECT 1')).scalar() == 1


def test_msca_winrm_ntlm(session):
    for name, transport, enabled in (('ntlm-ca', 'ntlm', True), ('krb-ca', 'kerberos', True),
                                     ('off-ca', 'ntlm', False)):
        session.add(MicrosoftCA(name=name, server='adcs', auth_method='basic',
                                winrm_enabled=enabled, winrm_transport=transport))
    session.flush()
    finding = _assert_found('msca.winrm_ntlm', 1, 'ntlm-ca')
    # Kerberos is no way out in the Docker image: its Kerberos library does its own cryptography
    assert finding['remedy'].startswith('Turn off the WinRM channel')
    assert 'FIPS:AD-SUPPORT' in finding['remedy']


@pytest.mark.parametrize('problem', ['/lib/libk5crypto.so.3 does its own cryptography', None])
def test_msca_kerberos_outside_fips(session, monkeypatch, problem):
    from services.msca import kerberos
    monkeypatch.setattr(kerberos, 'fips_crypto_problem', lambda: problem)
    for name, auth, transport, enabled in (('krb-certsrv', 'kerberos', 'ntlm', False),
                                           ('krb-winrm', 'basic', None, True),
                                           ('krb-both', 'kerberos', 'kerberos', True),
                                           ('krb-none', 'basic', 'ntlm', True),
                                           ('krb-off', 'certificate', 'kerberos', False)):
        session.add(MicrosoftCA(name=name, server='adcs', auth_method=auth,
                                winrm_enabled=enabled, winrm_transport=transport))
    session.flush()
    if problem is None:
        assert _finding(fips_preflight.run(), 'msca.kerberos_outside_fips') is None
        return
    finding = _assert_found('msca.kerberos_outside_fips', 3, 'krb-certsrv', 'krb-winrm', 'krb-both')
    assert finding['severity'] == 'blocker'
    assert sorted(e.split(' (#')[0] + ':' + e.split(': ')[1] for e in finding['examples']) == [
        'krb-both:certsrv and WinRM', 'krb-certsrv:certsrv', 'krb-winrm:WinRM']


@pytest.mark.parametrize('warning', ['not_approved', 'default_provider', 'unjudged', None])
def test_kerberos_krb5kdf_warnings(session, monkeypatch, warning):
    from services.msca import kerberos
    monkeypatch.setattr(kerberos, 'fips_krb5kdf_warning', lambda: warning)
    monkeypatch.setattr(kerberos, 'fips_crypto_problem', lambda: None)
    for name, auth, transport, enabled in (('kdf-certsrv', 'kerberos', None, False),
                                           ('kdf-winrm', 'basic', 'kerberos', True),
                                           ('kdf-none', 'basic', 'ntlm', True)):
        session.add(MicrosoftCA(name=name, server='adcs', auth_method=auth,
                                winrm_enabled=enabled, winrm_transport=transport))
    session.flush()
    report = fips_preflight.run()
    assert report['errors'] == []
    for kind in ('not_approved', 'default_provider', 'unjudged'):
        finding = _finding(report, f'kerberos.krb5kdf_{kind}')
        if kind != warning:
            assert finding is None
            continue
        assert finding['severity'] == 'warning' and finding['count'] == 2
        assert sorted(e.split(' (#')[0] + ':' + e.split(': ')[1] for e in finding['examples']) == [
            'kdf-certsrv:certsrv', 'kdf-winrm:WinRM']
    assert _finding(report, 'msca.kerberos_outside_fips') is None


def test_without_kerberos_in_use_krb5kdf_is_not_measured(session, monkeypatch):
    from services.msca import kerberos
    monkeypatch.setattr(kerberos, 'fips_verdict', lambda: pytest.fail('the Kerberos library was probed'))
    session.add(MicrosoftCA(name='kdf-basic', server='adcs', auth_method='basic', winrm_enabled=False))
    session.flush()
    report = fips_preflight.run()
    assert report['errors'] == []
    assert not [f for f in report['findings'] if f['id'].startswith('kerberos.')]


def test_krb5kdf_outside_the_module_warns_and_blocks_nothing(session, monkeypatch):
    """The verdict 'outside' (RHEL in FIPS mode, a rebuilt krb5) is accepted with its warning."""
    from services.msca import kerberos
    monkeypatch.setattr(kerberos, 'fips_verdict', lambda: kerberos.FipsVerdict(None, 'outside'))
    session.add(MicrosoftCA(name='kdf-outside', server='adcs', auth_method='kerberos', winrm_enabled=False))
    session.flush()
    report = fips_preflight.run()
    assert report['errors'] == []
    assert _finding(report, 'msca.kerberos_outside_fips') is None
    warning = _finding(report, 'kerberos.krb5kdf_default_provider')
    assert warning['severity'] == 'warning' and warning['count'] == 1
    assert 'FIPS:AD-SUPPORT' in warning['title'] and 'UCM_FIPS_ALLOW_KRB5KDF' not in warning['title']
    assert _finding(report, 'kerberos.krb5kdf_not_approved') is None


def test_kerberos_on_openssl_outside_fips_mode_warns_before_the_switch(session, monkeypatch):
    """Not yet in FIPS mode: what FIPS mode will make of KRB5KDF is said, not kept silent."""
    from services.msca import kerberos
    monkeypatch.setattr(kerberos, 'fips_verdict', lambda: kerberos.FipsVerdict(None, 'unjudged'))
    session.add(MicrosoftCA(name='kdf-before', server='adcs', auth_method='kerberos', winrm_enabled=False))
    session.flush()
    report = fips_preflight.run()
    assert report['errors'] == [] and _finding(report, 'msca.kerberos_outside_fips') is None
    warning = _finding(report, 'kerberos.krb5kdf_unjudged')
    assert warning['severity'] == 'warning' and warning['count'] == 1
    assert 'only in FIPS mode' in warning['title']


@pytest.mark.parametrize('kdf, flagged', [('argon2id', True), ('pbkdf2', False)])
def test_backup_schedule_argon2id(session, kdf, flagged):
    _config('auto_backup_enabled', 'true')
    _config('backup_kdf', kdf)
    finding = _finding(fips_preflight.run(), 'backup.schedule_argon2id')
    assert (finding is not None) is flagged


def test_backup_archives_argon2id(session):
    from services.backup import container
    directory = Config.BACKUP_DIR
    for name, kdf_id in (('ucm_backup_a.ucmbkp', container.KDF_ARGON2ID),
                         ('ucm_backup_b.ucmbkp', container.KDF_PBKDF2)):
        header = container.build_header(format_version=3, flags=0, kdf_id=kdf_id, metadata={})
        (directory / name).write_bytes(header + b'ciphertext')
    _assert_found('backup.archives_argon2id', 1, 'ucm_backup_a.ucmbkp')


def test_database_postgres_without_tls(session, app, monkeypatch):
    monkeypatch.setitem(app.config, 'SQLALCHEMY_DATABASE_URI',
                        'postgresql+psycopg2://ucm:pw@db.example:5432/ucm')
    monkeypatch.delenv('PGSSLMODE', raising=False)
    _assert_found('database.postgres_without_tls', 1, 'sslmode=prefer')


@pytest.mark.parametrize('url, env, problem', [
    ('postgresql://u:p@db.example/ucm', {}, 'sslmode=prefer'),
    ('postgresql://u:p@db.example/ucm?sslmode=disable', {}, 'sslmode=disable'),
    ('postgresql://u:p@db.example/ucm?sslmode=require', {}, None),
    ('postgresql://u:p@db.example/ucm?sslmode=verify-full', {}, None),
    ('postgresql://u:p@db.example/ucm', {'PGSSLMODE': 'verify-ca'}, None),
    ('postgresql://u:p@/ucm?host=/var/run/postgresql', {}, None),
    ('postgresql://u:p@/ucm', {}, None),
    ('postgresql://u:p@/ucm', {'PGHOST': 'db.example'}, 'sslmode=prefer'),
    ('sqlite:////opt/ucm/data/ucm.db', {}, None),
])
def test_postgres_tls_problem(url, env, problem):
    assert postgres_tls_problem(url, env) == problem


@pytest.mark.parametrize('url, env, problem', [
    ('postgresql://u@db/ucm?sslmode=require', {}, None),
    ('postgresql://u@db/ucm?gssencmode=disable', {'PGGSSENCMODE': 'prefer'}, None),
    ('postgresql://u@db/ucm?gssencmode=prefer', {}, 'gssencmode=prefer'),
    ('postgresql://u@db/ucm', {'PGGSSENCMODE': 'require'}, 'gssencmode=require'),
    ('postgresql://u@/ucm?host=/run/postgresql&gssencmode=require', {}, None),
    ('sqlite:////var/lib/ucm/ucm.db', {'PGGSSENCMODE': 'require'}, None),
])
def test_postgres_gssenc_problem(url, env, problem):
    assert postgres_gssenc_problem(url, env) == problem


@pytest.mark.parametrize('url, env, flagged', [
    ('postgresql+psycopg2://ucm:pw@db.example/ucm?sslmode=require&gssencmode=prefer', None, True),
    ('postgresql+psycopg2://ucm:pw@db.example/ucm?sslmode=require', 'require', True),
    ('postgresql+psycopg2://ucm:pw@db.example/ucm?sslmode=require', None, False),
])
def test_database_postgres_gssenc(session, app, monkeypatch, url, env, flagged):
    monkeypatch.setitem(app.config, 'SQLALCHEMY_DATABASE_URI', url)
    if env:
        monkeypatch.setenv('PGGSSENCMODE', env)
    else:
        monkeypatch.delenv('PGGSSENCMODE', raising=False)
    finding = _finding(fips_preflight.run(), 'database.postgres_gssenc')
    assert (finding is not None) is flagged
    if flagged:
        assert finding['severity'] == 'blocker' and 'gssencmode=' in finding['examples'][0]


@pytest.mark.parametrize('enabled', [False, True])
def test_keys_no_master_key(session, monkeypatch, enabled):
    from security import encryption
    monkeypatch.setattr(encryption.key_encryption, '_enabled', enabled)
    finding = _finding(fips_preflight.run(), 'keys.no_master_key')
    assert (finding is not None) is not enabled
    if finding:
        assert finding['severity'] == 'warning'
        assert finding['examples'] == [f'{encryption.MASTER_KEY_PATH}, KEY_ENCRYPTION_KEY']
        # Also raised with a KEK kept after a disable: the title must not claim there is none
        assert not finding['title'].startswith('No master key')
        assert 'encryption disabled' in finding['title']


def test_https_unapproved_key(session, app, tmp_path, monkeypatch):
    path = tmp_path / 'https_cert.pem'
    path.write_bytes(_certificate(ed25519.Ed25519PrivateKey.generate()).public_bytes(
        serialization.Encoding.PEM))
    monkeypatch.setitem(app.config, 'HTTPS_CERT_PATH', path)
    _assert_found('https.unapproved_key', 1, 'https_cert.pem: Ed25519')


# --- the whole run ------------------------------------------------------------

def test_a_clean_instance_has_nothing_to_report(session, app, tmp_path, monkeypatch):
    from security import encryption
    from services.template_service import TemplateService
    monkeypatch.setattr(encryption.key_encryption, '_enabled', True)
    TemplateService.seed_system_templates()
    session.add(User(username='admin-clean', email='a@example.com',
                     password_hash=hash_password('a long password')))
    _ca(ec.generate_private_key(ec.SECP256R1()), 'Clean Root')
    _leaf('clean-leaf', _rsa(2048))
    _ssh_ca('Clean SSH CA', 'ecdsa-p256', ec.generate_private_key(ec.SECP256R1()))
    session.add(CertificatePolicy(name='clean-policy', rules=json.dumps(
        {'allowed_key_types': ['RSA-2048', 'RSA-4096', 'EC-P256', 'EC-P384']})))
    _config('auto_backup_enabled', 'true')
    _config('backup_kdf', 'pbkdf2')
    https = tmp_path / 'https_cert.pem'
    https.write_bytes(_certificate(ec.generate_private_key(ec.SECP384R1())).public_bytes(
        serialization.Encoding.PEM))
    monkeypatch.setitem(app.config, 'HTTPS_CERT_PATH', https)
    session.flush()

    report = fips_preflight.run()
    assert report['errors'] == []
    assert report['findings'] == []
    assert report['ready'] is True
    assert report['summary'] == {'blocker': 0, 'warning': 0, 'info': 0}
    assert set(report['checked']) == {d.id for d in fips_preflight.DETECTORS}


def test_findings_are_ordered_and_counted(session, monkeypatch):
    from security import encryption
    monkeypatch.setattr(encryption.key_encryption, '_enabled', True)
    _leaf('info-leaf', _ed25519())
    session.add(HsmProvider(name='Cloud', type='google-kms', config='{}'))
    session.add(User(username='blocked', email='b@example.com', password_hash=SCRYPT_HASH))
    session.flush()
    report = fips_preflight.run()
    severities = [f['severity'] for f in report['findings']]
    assert severities == sorted(severities, key=fips_preflight.SEVERITIES.index)
    assert report['summary'] == {'blocker': 1, 'warning': 1, 'info': 1}
    assert report['ready'] is False


def test_examples_are_capped(session):
    for i in range(fips_preflight.MAX_EXAMPLES + 3):
        session.add(User(username=f'many-{i}', email=f'm{i}@example.com', password_hash=SCRYPT_HASH))
    session.flush()
    finding = _assert_found('users.password_scrypt', fips_preflight.MAX_EXAMPLES + 3)
    assert len(finding['examples']) == fips_preflight.MAX_EXAMPLES


def test_a_failing_check_is_reported_and_the_others_still_run(session):
    def broken():
        raise RuntimeError('boom')
    detectors = [fips_preflight.Detector('test.broken', 'blocker', 't', 'r', broken),
                 fips_preflight.Detector('test.ok', 'info', 't', 'r', lambda: ['x'])]
    report = fips_preflight.run(detectors)
    assert report['errors'] == [{'id': 'test.broken', 'error': 'RuntimeError: boom'}]
    assert [f['id'] for f in report['findings']] == ['test.ok']
    assert report['ready'] is False


def test_detector_ids_are_unique_and_severities_known():
    ids = [d.id for d in fips_preflight.DETECTORS]
    assert len(ids) == len(set(ids))
    assert {d.severity for d in fips_preflight.DETECTORS} <= set(fips_preflight.SEVERITIES)
    assert all(d.remedy and d.title for d in fips_preflight.DETECTORS)


def test_every_check_has_its_english_strings_in_the_interface():
    """The panel shows the en.json strings: they must say what the report says."""
    path = os.path.join(os.path.dirname(__file__), '..', '..', 'frontend', 'src', 'i18n',
                        'locales', 'en.json')
    with open(path, encoding='utf-8') as handle:
        checks = json.load(handle)['settings']['fipsPreflight']['checks']
    for item in fips_preflight.DETECTORS:
        key = item.id.replace('.', '_')
        assert checks.get(key) == {'title': item.title, 'remedy': item.remedy}, item.id


# --- at startup in FIPS mode -----------------------------------------------------

def _seed_two_blockers(session):
    session.add(User(username='scrypt-at-start', email='start@example.com', password_hash=SCRYPT_HASH))
    provider = DnsProvider(name='md5-at-start', provider_type='rfc2136')
    provider.credentials = json.dumps({'server': 'ns', 'tsig_key_name': 'k', 'tsig_key_secret': 's',
                                       'tsig_algorithm': 'hmac-md5'})
    session.add(provider)
    session.flush()


def _errors(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]


class TestStartupBlockers:
    @pytest.fixture(autouse=True)
    def _forget(self, monkeypatch):
        monkeypatch.setattr(fips_preflight, '_startup', {'blockers': None, 'checked_at': None})

    def test_each_blocker_is_an_error_line_with_its_remedy(self, session, monkeypatch, caplog):
        _seed_two_blockers(session)
        monkeypatch.setattr(fips_mode, 'enabled', lambda: True)
        caplog.set_level(logging.INFO)
        fips_preflight.log_startup_blockers(logging.getLogger('ucm.test'))
        by_id = {d.id: d for d in fips_preflight.DETECTORS}
        for detector_id, name in (('users.password_scrypt', 'scrypt-at-start'),
                                  ('dns.tsig_hmac_md5', 'md5-at-start')):
            lines = [m for m in _errors(caplog) if detector_id in m]
            assert len(lines) == 1, _errors(caplog)
            assert name in lines[0] and by_id[detector_id].remedy in lines[0], lines[0]
        assert {b['id'] for b in fips_preflight.startup_blockers()} == {
            'users.password_scrypt', 'dns.tsig_hmac_md5'}

    def test_only_blockers_run_and_their_cost_does_not_grow_with_certificates(self, session,
                                                                               monkeypatch):
        from sqlalchemy import event
        monkeypatch.setattr(fips_mode, 'enabled', lambda: True)
        statements = []

        @on_this_thread
        def count(*args):
            statements.append(args[2])

        event.listen(db.engine, 'before_cursor_execute', count)
        try:
            fips_preflight.log_startup_blockers(logging.getLogger('ucm.test'))
            empty = len(statements)
            for i in range(25):
                _leaf(f'many-{i}', _ed25519())
            del statements[:]
            fips_preflight.log_startup_blockers(logging.getLogger('ucm.test'))
        finally:
            event.remove(db.engine, 'before_cursor_execute', count)
        assert 0 < empty == len(statements)
        # At most one statement per blocker check (14 for 15 checks when this was written)
        assert empty <= len([d for d in fips_preflight.DETECTORS if d.severity == 'blocker'])
        # The certificate table is read only by key (the TSA signer), never scanned
        scans = [s for s in statements if 'FROM certificates' in s
                 and 'certificates.id = ' not in s and 'certificates.refid = ' not in s]
        assert scans == [], scans

    def test_outside_fips_mode_nothing_runs(self, session, monkeypatch, caplog):
        monkeypatch.setattr(fips_mode, 'enabled', lambda: False)
        monkeypatch.setattr(fips_preflight, 'run_detectors', lambda *a, **k: pytest.fail('ran'))
        fips_preflight.log_startup_blockers(logging.getLogger('ucm.test'))
        assert fips_preflight.startup_blockers() is None and _errors(caplog) == []

    def test_a_failure_is_logged_never_raised(self, session, monkeypatch, caplog):
        monkeypatch.setattr(fips_mode, 'enabled', lambda: True)

        def broken(*args, **kwargs):
            raise RuntimeError('database gone')
        monkeypatch.setattr(fips_preflight, 'run_detectors', broken)
        fips_preflight.log_startup_blockers(logging.getLogger('ucm.test'))
        assert any('database gone' in m for m in _errors(caplog)), _errors(caplog)
        assert fips_preflight.startup_blockers() is None

    def test_a_detector_that_fails_is_an_error_line(self, session, monkeypatch, caplog):
        monkeypatch.setattr(fips_mode, 'enabled', lambda: True)

        def broken():
            raise RuntimeError('unreadable table')
        failing = fips_preflight.Detector('users.password_scrypt', fips_preflight.BLOCKER, 't', 'r', broken)
        monkeypatch.setattr(fips_preflight, 'DETECTORS', [failing])
        fips_preflight.log_startup_blockers(logging.getLogger('ucm.test'))
        assert any('users.password_scrypt' in m and 'unreadable table' in m for m in _errors(caplog))

    def test_an_on_demand_check_leaves_the_startup_state(self, session, app, monkeypatch):
        """The status shows the check of the start, the same in every worker forked after it;
        the route answers a fresh report without changing it."""
        monkeypatch.setattr(fips_mode, 'enabled', lambda: True)
        fips_preflight.log_startup_blockers(logging.getLogger('ucm.test'))
        state = fips_preflight.startup_state()
        assert state['blockers'] == [] and state['checked_at'].endswith('Z')
        _seed_two_blockers(session)
        report = fips_preflight.run()
        assert {f['id'] for f in report['findings'] if f['severity'] == 'blocker'} == {
            'users.password_scrypt', 'dns.tsig_hmac_md5'}
        assert fips_preflight.startup_state() == state


@pytest.mark.parametrize('check_id, key', [
    ('msca.winrm_ntlm', 'msca_winrm_ntlm'),
    ('msca.kerberos_outside_fips', 'msca_kerberos_outside_fips'),
    ('kerberos.acceptor_outside_fips', 'kerberos_acceptor_outside_fips'),
])
def test_kerberos_remedies_name_the_certificate_policy_and_match_the_locale(check_id, key):
    import json, os
    path = os.path.join(os.path.dirname(__file__), '..', '..', 'frontend', 'src', 'i18n',
                        'locales', 'en.json')
    with open(path, encoding='utf-8') as fh:
        en = json.load(fh)['settings']['fipsPreflight']['checks'][key]['remedy']
    remedy = next(d for d in fips_preflight.DETECTORS if d.id == check_id).remedy
    assert remedy == en
    assert '/ADPolicyProvider_CEP_Certificate/service.svc' in remedy
    assert 'FIPS:AD-SUPPORT' in remedy


@pytest.mark.parametrize('check_id', ['msca.kerberos_outside_fips', 'kerberos.acceptor_outside_fips'])
def test_kerberos_blocker_titles_name_every_refusal(check_id):
    """The predicate is fips_crypto_problem(): own cryptography, OpenSSL outside FIPS mode, keys
    that cannot be derived, a library that cannot be probed; the title names them all."""
    title = next(d for d in fips_preflight.DETECTORS if d.id == check_id).title
    for cause in ('its own cryptography', 'not in FIPS mode', 'AES-SHA1', 'cannot probe'):
        assert cause in title, (check_id, cause)
    assert 'does its own cryptography, outside the FIPS module:' not in title


def test_the_unapproved_krb5kdf_remedy_does_not_send_rhel_there():
    """RHEL in FIPS mode serves KRB5KDF from the default provider: its warning is the other one."""
    remedy = next(d for d in fips_preflight.DETECTORS if d.id == 'kerberos.krb5kdf_not_approved').remedy
    assert 'RHEL' not in remedy and 'FIPS:AD-SUPPORT' not in remedy


@pytest.mark.parametrize('check_id, key', [
    ('kerberos.krb5kdf_not_approved', 'kerberos_krb5kdf_not_approved'),
    ('kerberos.krb5kdf_default_provider', 'kerberos_krb5kdf_default_provider'),
    ('kerberos.krb5kdf_unjudged', 'kerberos_krb5kdf_unjudged'),
])
def test_krb5kdf_remedies_name_the_certificate_policy_and_match_the_locale(check_id, key):
    import json, os
    path = os.path.join(os.path.dirname(__file__), '..', '..', 'frontend', 'src', 'i18n',
                        'locales', 'en.json')
    with open(path, encoding='utf-8') as fh:
        en = json.load(fh)['settings']['fipsPreflight']['checks'][key]['remedy']
    remedy = next(d for d in fips_preflight.DETECTORS if d.id == check_id).remedy
    assert remedy == en
    assert '/ADPolicyProvider_CEP_Certificate/service.svc' in remedy
    assert 'Certificate binding' not in remedy
