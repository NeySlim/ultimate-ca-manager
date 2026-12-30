"""Google Cloud KMS, where the key of an authority is a VERSION of a key: UCM names it, waits for it, signs with it
and deletes it alone. Against tests/kms_service.py, asked by the real client library."""
import base64
import time
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from models import CA, HsmKey, HsmProvider, db
from services.hsm import HsmService, module_lane
from services.hsm.base_provider import (
    HsmError, HsmKeyDisabled, HsmKeyExistsError, HsmKeyNotFoundError, HsmOperationError, HsmSecretKey)
from tests.hsm_module_support import ask_ocsp, issue
from tests.kms_service import (  # noqa: F401 - fixtures
    CONFIG, RING, Algorithm, Purpose, State, crc32c, google, kms, kms_server, types)
from utils import key_algorithms

needs_mldsa = pytest.mark.skipif(not key_algorithms.mldsa_supported(), reason='this build has no ML-DSA')
SIGNING = {'RSA-2048': ('RSA_SIGN_PKCS1_2048_SHA256', 'sha256'), 'RSA-3072': ('RSA_SIGN_PKCS1_3072_SHA256', 'sha256'),
           'RSA-4096': ('RSA_SIGN_PKCS1_4096_SHA512', 'sha512'), 'EC-P256': ('EC_SIGN_P256_SHA256', 'sha256'),
           'EC-P384': ('EC_SIGN_P384_SHA384', 'sha384')}
DIGESTS = {'sha256': hashes.SHA256(), 'sha384': hashes.SHA384(), 'sha512': hashes.SHA512()}


def _verify(public, signature, data, digest):
    if isinstance(public, rsa.RSAPublicKey):
        public.verify(signature, data, padding.PKCS1v15(), DIGESTS[digest])
    elif isinstance(public, ec.EllipticCurvePublicKey):
        public.verify(signature, data, ec.ECDSA(DIGESTS[digest]))
    else:
        public.verify(signature, data)


def _load(pem):
    return serialization.load_pem_public_key(pem.encode())


def _spki(kms, version):  # noqa: F811
    return kms.material[version].public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _cause(work):
    with pytest.raises(HsmError) as raised:
        work()
    return raised.value.cause


def _make(provider, label, algorithm):
    """A key asked for, then looked at until it can be used."""
    asked = provider.generate_key(label, algorithm)
    for _ in range(9):
        made = provider.finish_key(asked)
        if made is not None:
            return made


# ---------------------------------------------------------------- the four operations, on every kind of key

@pytest.mark.parametrize('label', sorted(SIGNING))
def test_a_key_is_made_read_and_signs(google, kms, label):  # noqa: F811
    algorithm, digest = SIGNING[label]
    made = _make(google, 'ca', label)
    version = f'{RING}/cryptoKeys/ca/cryptoKeyVersions/1'
    assert (made.key_identifier, made.label, made.algorithm) == (version, 'ca', label)
    assert made.metadata['protection_level'] == 'HSM'
    assert kms.versions[f'{RING}/cryptoKeys/ca'][version].algorithm == Algorithm[algorithm]
    public = _load(made.public_key_pem)
    assert public == kms.material[version].public_key() == _load(google.get_public_key(version))
    assert google.hash_for_key(version, label, 'sha256') == digest
    for asked in (digest, None):
        _verify(public, google.sign(version, b'tbs', label, hash_algorithm=asked), b'tbs', digest)
    assert set(kms.asked('AsymmetricSign')) == {version}


@pytest.mark.parametrize('algorithm, digest', [('RSA_SIGN_PSS_2048_SHA256', 'sha256'),
                                               ('RSA_SIGN_PSS_4096_SHA512', 'sha512')])
def test_a_pss_version_signs_when_pss_is_asked(google, kms, algorithm, digest):  # noqa: F811
    """By the provider: UCM offers no RSA-PSS on this type yet (SIGNS_PSS)."""
    version, bound = kms.key('ca', Algorithm[algorithm]) + '/cryptoKeyVersions/1', DIGESTS[digest]
    kms.material[version].public_key().verify(
        google.sign(version, b'tbs', hash_algorithm=digest, padding='pss'), b'tbs',
        padding.PSS(padding.MGF1(bound), bound.digest_size), bound)


@pytest.mark.parametrize('level', ['HSM', 'SOFTWARE'])
def test_the_protection_level_asked_for(kms, level):  # noqa: F811
    from services.hsm.gcp_provider import GcpKmsProvider
    with GcpKmsProvider({**CONFIG, 'protection_level': level}) as provider:
        made = _make(provider, 'ca', 'EC-P256')
        assert made.metadata == {'protection_level': level}
        assert [k.metadata for k in provider.list_keys()] == [{'protection_level': level}]
    assert kms.versions[f'{RING}/cryptoKeys/ca'][made.key_identifier].protection_level.name == level


@needs_mldsa
@pytest.mark.parametrize('label', ['ML-DSA-44', 'ML-DSA-65', 'ML-DSA-87'])
def test_an_ml_dsa_key_is_made_read_and_signs(google, label):  # noqa: F811
    made = _make(google, 'ca', label)
    public = _load(made.public_key_pem)
    assert key_algorithms.label_for_public_key(public) == label
    public.verify(google.sign(made.key_identifier, b'tbs', label), b'tbs')
    assert google.hash_for_key(made.key_identifier, label, 'sha256') == 'sha256', 'none of its own'


def test_every_version_that_signs_is_listed(google, kms):  # noqa: F811
    """One row each, those that cannot sign left out, over as many pages as it takes."""
    ca = kms.key('ca', versions=3)
    for state in State:
        if state not in (State.ENABLED, State.CRYPTO_KEY_VERSION_STATE_UNSPECIFIED):
            kms.rotate(ca, state=state)
    kms.rotate(ca, Algorithm.EC_SIGN_P384_SHA384)
    kms.key('soft', Algorithm.RSA_SIGN_PKCS1_4096_SHA256, level=types.ProtectionLevel.SOFTWARE)
    kms.key('pss', Algorithm.RSA_SIGN_PSS_2048_SHA256)
    kms.key('decrypt', Algorithm.RSA_DECRYPT_OAEP_2048_SHA256, Purpose.ASYMMETRIC_DECRYPT)
    kms.key('aes', Algorithm.GOOGLE_SYMMETRIC_ENCRYPTION, Purpose.ENCRYPT_DECRYPT, versions=2)
    kms.key('mac', Algorithm.HMAC_SHA256, Purpose.MAC)
    kms.key('raw', Algorithm.AES_256_GCM, Purpose.RAW_ENCRYPT_DECRYPT)
    kms.key('empty', versions=0)
    listed = {k.key_identifier.removeprefix(f'{RING}/cryptoKeys/'): k for k in google.list_keys()}
    assert google.list_errors == []
    shown = {name: (k.label, k.algorithm, k.key_type, k.purpose, k.metadata['protection_level'])
             for name, k in listed.items()}
    last = len(kms.versions[ca])
    assert shown == {
        'ca/cryptoKeyVersions/1': ('ca', 'EC-P256', 'asymmetric', 'signing', 'HSM'),
        'ca/cryptoKeyVersions/2': ('ca/2', 'EC-P256', 'asymmetric', 'signing', 'HSM'),
        'ca/cryptoKeyVersions/3': ('ca/3', 'EC-P256', 'asymmetric', 'signing', 'HSM'),
        f'ca/cryptoKeyVersions/{last}': (f'ca/{last}', 'EC-P384', 'asymmetric', 'signing', 'HSM'),
        'soft/cryptoKeyVersions/1': ('soft', 'RSA-4096', 'asymmetric', 'signing', 'SOFTWARE'),
        'pss/cryptoKeyVersions/1': ('pss', 'RSA_SIGN_PSS_2048_SHA256', 'asymmetric', 'signing', 'HSM'),
        'decrypt/cryptoKeyVersions/1': ('decrypt', 'RSA-2048', 'asymmetric', 'encryption', 'HSM'),
        'aes': ('aes', 'GOOGLE_SYMMETRIC_ENCRYPTION', 'symmetric', 'encryption', 'HSM'),
        'mac': ('mac', 'HMAC_SHA256', 'symmetric', 'all', 'HSM'),
        'raw': ('raw', 'AES_256_GCM', 'symmetric', 'all', 'HSM')}


def test_a_key_whose_versions_cannot_be_read_is_an_unread_key(google, kms):  # noqa: F811
    kms.key('good')
    denied = kms.key('denied')
    kms.denied.add(('ListCryptoKeyVersions', denied))
    assert [k.label for k in google.list_keys()] == ['good']
    assert len(google.list_errors) == 1 and 'denied' in google.list_errors[0]


# ---------------------------------------------------------------- a new key is not ready at once

def test_a_new_key_is_none_until_it_can_be_used(google, kms):  # noqa: F811
    kms.pending = 3
    asked = google.generate_key('ca', 'EC-P256')
    assert [google.finish_key(asked) for _ in range(3)] == [None] * 3
    made = google.finish_key(asked)
    assert made.public_key_pem and kms.state(made.key_identifier) == State.ENABLED


def test_a_name_already_taken(google, kms):  # noqa: F811
    kms.key('ca')
    with pytest.raises(HsmKeyExistsError):
        google.generate_key('ca', 'EC-P256')
    assert len(kms.versions[f'{RING}/cryptoKeys/ca']) == 1


# ---------------------------------------------------------------- the algorithm of the version decides

@pytest.mark.parametrize('algorithm, digest, pad, says', [
    ('RSA_SIGN_PKCS1_2048_SHA256', 'sha512', None, 'RSA PKCS#1 v1.5 with SHA-256'),
    ('RSA_SIGN_PKCS1_2048_SHA256', 'sha256', 'pss', 'RSA PKCS#1 v1.5 with SHA-256'),
    ('RSA_SIGN_PSS_2048_SHA256', 'sha256', None, 'RSA-PSS with SHA-256'),
    ('RSA_SIGN_PSS_4096_SHA512', None, None, 'RSA-PSS with SHA-512'),
    ('EC_SIGN_P384_SHA384', 'sha256', None, 'ECDSA with SHA-384')])
def test_another_digest_or_padding_is_refused_before_the_call(google, kms, algorithm, digest, pad, says):  # noqa: F811
    from services.hsm.provider_guard import noted, sentence
    version = kms.key('ca', Algorithm[algorithm]) + '/cryptoKeyVersions/1'
    with pytest.raises(HsmOperationError) as raised:
        google.sign(version, b'tbs', hash_algorithm=digest, padding=pad)
    assert raised.value.cause == 'signs_otherwise' and says in str(raised.value)
    assert says in sentence(noted(raised.value, 'kms')) and "'kms'" in sentence(raised.value)
    assert kms.asked('AsymmetricSign') == []


@pytest.mark.parametrize('algorithm', ['RSA_SIGN_RAW_PKCS1_2048', 'EC_SIGN_ED25519', 'PQ_SIGN_ML_DSA_65_EXTERNAL_MU',
                                       'PQ_SIGN_HASH_SLH_DSA_SHA2_128S_SHA256', 'RSA_DECRYPT_OAEP_2048_SHA256'])
def test_an_algorithm_ucm_does_not_sign_with(google, kms, algorithm):  # noqa: F811
    version = kms.key('ca', Algorithm[algorithm]) + '/cryptoKeyVersions/1'
    with pytest.raises(HsmOperationError, match=algorithm):
        google.sign(version, b'tbs')
    assert kms.asked('AsymmetricSign') == []


# ---------------------------------------------------------------- a version that cannot sign says why

@pytest.mark.parametrize('state, cause', [
    (State.DISABLED, 'key_disabled'), (State.PENDING_GENERATION, 'key_not_ready'),
    (State.PENDING_IMPORT, 'key_not_ready'), (State.DESTROY_SCHEDULED, 'key_missing'), (State.DESTROYED, 'key_missing'),
    (State.IMPORT_FAILED, 'key_missing'), (State.GENERATION_FAILED, 'key_missing')])
def test_the_state_of_its_version(google, kms, state, cause):  # noqa: F811
    """Named with its version or not, alone or beside a version that signs: another never does it."""
    key = kms.key('ca')
    version = f'{key}/cryptoKeyVersions/1'
    known = _spki(kms, version)
    kms.set(version, state)
    for work in (lambda: google.sign(version, b'tbs'), lambda: google.get_public_key(version),
                 lambda: google.sign(key, b'tbs'), lambda: google.version_of(key, None),
                 lambda: google.version_of(key, known)):
        assert _cause(work) == cause
    kms.rotate(key)
    for work in (lambda: google.sign(version, b'tbs'), lambda: google.version_of(key, known)):
        assert _cause(work) == cause
    assert kms.asked('AsymmetricSign') == []


def test_a_version_to_be_destroyed_can_still_be_saved(google, kms):  # noqa: F811
    from services.hsm.provider_guard import noted, sentence
    version = kms.key('ca') + '/cryptoKeyVersions/1'
    kms.set(version, State.DESTROY_SCHEDULED)
    with pytest.raises(HsmKeyNotFoundError) as raised:
        google.sign(version, b'tbs')
    assert 'scheduled for destruction' in sentence(noted(raised.value, 'kms'))
    assert 'restore' in sentence(raised.value)


def test_what_the_library_does_not_know_is_left_out(google, kms):  # noqa: F811
    """Google adds algorithms, states and purposes: the keys that have one cannot be used, the others can."""
    ca = kms.key('ca', versions=3)
    first, second, third = kms.versions[ca]
    kms.versions[ca][second].state = 99
    kms.versions[ca][third].algorithm = 9999
    kms.keys[kms.key('odd')].purpose = 88
    aes = kms.key('aes', Algorithm.GOOGLE_SYMMETRIC_ENCRYPTION, Purpose.ENCRYPT_DECRYPT)
    kms.keys[aes].primary = types.CryptoKeyVersion(name=f'{aes}/cryptoKeyVersions/1', algorithm=9998)
    kms.versions[kms.key('level')][f'{RING}/cryptoKeys/level/cryptoKeyVersions/1'].protection_level = 77
    assert [k.key_identifier.rsplit('/cryptoKeys/')[1] for k in google.list_keys()] == [
        'ca/cryptoKeyVersions/1', 'level/cryptoKeyVersions/1'] and google.list_errors == []
    assert _cause(lambda: google.sign(second, b'tbs')) == 'key_missing'
    assert _cause(lambda: google.sign(third, b'tbs')) == 'operation_failed' and kms.asked('AsymmetricSign') == []


def test_a_version_google_could_not_make_was_never_there(google, kms):  # noqa: F811
    from services.hsm.provider_guard import noted, sentence
    version = kms.key('ca') + '/cryptoKeyVersions/1'
    for state in (State.GENERATION_FAILED, State.IMPORT_FAILED):
        kms.set(version, state)
        with pytest.raises(HsmKeyNotFoundError) as raised:
            google.sign(version, b'tbs')
        said = sentence(noted(raised.value, 'kms'))
        assert 'could not make or import' in said and 'no longer' not in said


def test_a_failure_is_not_an_answer(google, kms):  # noqa: F811
    version = kms.key('ca') + '/cryptoKeyVersions/1'
    assert _cause(lambda: google.sign(version[:-1] + '9', b'tbs')) == 'key_missing'
    for method in ('GetCryptoKeyVersion', 'AsymmetricSign'):
        kms.denied = {method}
        assert _cause(lambda: google.sign(version, b'tbs')) == 'operation_failed'
    kms.denied = {'GetPublicKey'}
    assert _cause(lambda: google.get_public_key(version)) == 'operation_failed'
    key = version.split('/cryptoKeyVersions/')[0]
    assert _cause(lambda: google.sign(key + 'x', b'tbs')) == 'key_missing'
    for method in ('GetCryptoKey', 'ListCryptoKeyVersions'):
        kms.denied = {method}
        assert _cause(lambda: google.sign(key, b'tbs')) == 'operation_failed'


# ---------------------------------------------------------------- a key named without its version

def test_a_key_without_a_version_is_its_only_one_that_signs(google, kms):  # noqa: F811
    key = kms.key('ca', versions=2)
    first, second = kms.versions[key]
    assert _cause(lambda: google.version_of(key, None)) == 'key_ambiguous'
    assert _cause(lambda: google.sign(key, b'tbs')) == 'key_ambiguous'
    assert _cause(lambda: google.delete_key(key)) == 'key_ambiguous'
    assert google.version_of(key, _spki(kms, first)) == first
    assert google.version_of(key, _spki(kms, second)) == second
    kms.set(second, State.DESTROYED)
    assert google.version_of(key, None) == google.version_of(key, _spki(kms, first)) == first
    _verify(kms.material[first].public_key(), google.sign(key, b'tbs'), b'tbs', 'sha256')
    assert _load(google.get_public_key(key)) == kms.material[first].public_key()
    assert set(kms.asked('AsymmetricSign')) == {first}


def test_a_symmetric_key_has_no_version_to_name(google, kms):  # noqa: F811
    for name, algorithm, purpose in (('aes', 'GOOGLE_SYMMETRIC_ENCRYPTION', Purpose.ENCRYPT_DECRYPT),
                                     ('raw', 'AES_256_GCM', Purpose.RAW_ENCRYPT_DECRYPT),
                                     ('mac', 'HMAC_SHA256', Purpose.MAC)):
        key = kms.key(name, Algorithm[algorithm], purpose, versions=2)
        assert google.version_of(key, None) == key
        with pytest.raises(HsmSecretKey):
            google.get_public_key(key)
        assert google.delete_key(key) is True
        assert {v.state for v in kms.versions[key].values()} == {State.DESTROY_SCHEDULED}


# ---------------------------------------------------------------- a deletion takes what it names

@pytest.mark.parametrize('state', [State.ENABLED, State.DISABLED])
def test_one_version_is_deleted(google, kms, state):  # noqa: F811
    first, second, third = kms.versions[kms.key('ca', versions=3)]
    kms.set(second, state)
    assert google.delete_key(second) is True
    assert [kms.state(v) for v in (first, second, third)] == [State.ENABLED, State.DESTROY_SCHEDULED, State.ENABLED]
    assert kms.asked('DestroyCryptoKeyVersion') == [second]
    assert google.delete_key(second) is True, 'gone already: nothing is asked'
    assert kms.asked('DestroyCryptoKeyVersion') == [second]


def test_a_deletion_that_cannot_be(google, kms):  # noqa: F811
    version = kms.key('ca') + '/cryptoKeyVersions/1'
    assert _cause(lambda: google.delete_key(version[:-1] + '9')) == 'key_missing'
    kms.set(version, State.PENDING_GENERATION)
    assert _cause(lambda: google.delete_key(version)) == 'key_not_ready'
    kms.set(version, State.ENABLED)
    kms.denied = {'DestroyCryptoKeyVersion'}
    assert _cause(lambda: google.delete_key(version)) == 'operation_failed'


# ---------------------------------------------------------------- what comes back is what was asked

@pytest.mark.parametrize('spoil', ['answer', 'name', 'request'])
@pytest.mark.parametrize('algorithm', ['EC_SIGN_P256_SHA256', pytest.param('PQ_SIGN_ML_DSA_65', marks=needs_mldsa)])
def test_a_damaged_signature_is_asked_again_then_refused(google, kms, algorithm, spoil):  # noqa: F811
    version = kms.key('ca', Algorithm[algorithm]) + '/cryptoKeyVersions/1'
    kms.corrupt, kms.spoil = 1, spoil
    _verify(kms.material[version].public_key(), google.sign(version, b'tbs'), b'tbs', 'sha256')
    kms.corrupt, kms.spoil = 100, spoil
    asked = len(kms.asked('AsymmetricSign'))
    with pytest.raises(HsmOperationError, match='integrity'):
        google.sign(version, b'tbs')
    assert 1 < len(kms.asked('AsymmetricSign')) - asked < 6


@pytest.mark.parametrize('spoil', ['answer', 'name'])
@pytest.mark.parametrize('algorithm', ['EC_SIGN_P256_SHA256', pytest.param('PQ_SIGN_ML_DSA_65', marks=needs_mldsa)])
def test_a_damaged_public_key_is_refused(google, kms, algorithm, spoil):  # noqa: F811
    version = kms.key('ca', Algorithm[algorithm]) + '/cryptoKeyVersions/1'
    kms.corrupt, kms.spoil = 100, spoil
    with pytest.raises(HsmOperationError, match='integrity'):
        google.get_public_key(version)


def test_the_checksum():
    from services.hsm.gcp_provider import _crc32c
    assert _crc32c(b'123456789') == 0xE3069283 == crc32c(b'123456789')  # the check value of CRC-32C
    assert _crc32c(b'') == 0 and _crc32c(bytes(range(256))) == crc32c(bytes(range(256)))


# ---------------------------------------------------------------- the authorities on it

@pytest.fixture
def ring(app, kms):  # noqa: F811
    """Its provider's id, and what made it."""
    made = []

    def provider(**config):
        with app.app_context():
            row = HsmProvider(name=f'kms-{uuid.uuid4().hex[:8]}', type='google-kms')
            row.set_config({**CONFIG, **config})
            db.session.add(row)
            db.session.commit()
            made.append(row.id)
            return row.id
    module_lane.forget()
    yield provider
    module_lane.forget()
    from models.ssh import SSHCertificateAuthority
    from tests.seeded_rows import delete_cas
    with app.app_context():
        db.session.rollback()
        ids = [k.id for k in HsmKey.query.filter(HsmKey.provider_id.in_(made))]
        SSHCertificateAuthority.query.filter(SSHCertificateAuthority.hsm_key_id.in_(ids)).delete()
        for ca in CA.query.filter(CA.hsm_key_id.in_(ids)).order_by(CA.id.desc()).all():
            delete_cas(CA.query.filter_by(id=ca.id))
        HsmKey.query.filter(HsmKey.id.in_(ids)).delete()
        HsmProvider.query.filter(HsmProvider.id.in_(made)).delete()
        db.session.commit()


pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _new_ca(client, provider_id, algorithm='EC-P256', label=None):
    r = client.post('/api/v2/cas', json={
        'type': 'root', 'commonName': f'KMS root {uuid.uuid4().hex[:8]}', 'organization': 'T', 'validityYears': 5,
        'hsm_provider_id': provider_id, 'hsm_key_label': label or f'k-{uuid.uuid4().hex[:8]}',
        'hsm_key_algorithm': algorithm})
    return r


def _made(client, r):
    assert r.status_code == 201, r.data
    ca = r.get_json()['data']
    r = client.patch(f"/api/v2/cas/{ca['id']}", json={'ocsp_enabled': True, 'cdp_enabled': True})
    assert r.status_code == 200, r.data
    return ca


def _works(app, auth_client, client, ca):
    """It issues, publishes and answers, each signature its own certificate's."""
    r = issue(auth_client, ca['id'])
    assert r.status_code == 201, r.data
    r = auth_client.post(f"/api/v2/crl/{ca['id']}/regenerate")
    assert r.status_code == 200, r.data
    with app.app_context():
        public = x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca['id']).crt)).public_key()
    crl = x509.load_der_x509_crl(client.get(f"/cdp/{ca['refid']}.crl").data)
    assert crl.is_signature_valid(public)
    assert ask_ocsp(app, client, ca['id']) == 'SUCCESSFUL'


def _row(app, ca):
    """(id, identifier) of the key row of *ca*."""
    with app.app_context():
        key = db.session.get(HsmKey, db.session.get(CA, ca['id']).hsm_key_id)
        return key.id, key.key_identifier


def _sync(client, provider_id):
    r = client.post(f'/api/v2/hsm/providers/{provider_id}/sync')
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def _rows(app, provider_id):
    with app.app_context():
        return {k.key_identifier.rsplit('/cryptoKeys/', 1)[-1]: k.id
                for k in HsmKey.query.filter_by(provider_id=provider_id)}


def _without_version(app, key_id, **values):
    """The row as an earlier version of UCM stored it."""
    with app.app_context():
        row = db.session.get(HsmKey, key_id)
        row.key_identifier = row.key_identifier.split('/cryptoKeyVersions/')[0]
        row.algorithm = 'UNKNOWN'
        for name, value in values.items():
            setattr(row, name, value)
        db.session.commit()
    HsmService.forget_signing_hash(key_id)


@pytest.mark.parametrize('algorithm', ['EC-P256', 'EC-P384', 'RSA-2048', 'RSA-4096',
                                       pytest.param('ML-DSA-65', marks=needs_mldsa)])
def test_a_ca_on_a_new_key(app, auth_client, client, ring, algorithm):
    ca = _made(auth_client, _new_ca(auth_client, ring(), algorithm))
    assert _row(app, ca)[1].endswith('/cryptoKeyVersions/1')
    _works(app, auth_client, client, ca)


def test_a_ca_on_a_key_already_there(app, auth_client, client, kms, ring):  # noqa: F811
    provider_id = ring()
    kms.key('held', Algorithm.RSA_SIGN_PKCS1_3072_SHA256, versions=2)
    assert _sync(auth_client, provider_id)['added'] == 2
    key_id = _rows(app, provider_id)['held/cryptoKeyVersions/2']
    r = auth_client.post('/api/v2/cas', json={'type': 'root', 'commonName': 'KMS held', 'validityYears': 5,
                                              'hsm_key_id': key_id})
    ca = _made(auth_client, r)
    _works(app, auth_client, client, ca)
    assert {name.rsplit('/', 1)[-1] for name in kms.asked('AsymmetricSign')} == {'2'}


def test_a_ca_on_a_pss_key_is_told_why_not(auth_client, app, kms, ring):  # noqa: F811
    provider_id = ring()
    kms.key('pss', Algorithm.RSA_SIGN_PSS_2048_SHA256)
    _sync(auth_client, provider_id)
    r = auth_client.post('/api/v2/cas', json={'type': 'root', 'commonName': 'KMS pss', 'validityYears': 5,
                                              'hsm_key_id': _rows(app, provider_id)['pss/cryptoKeyVersions/1']})
    said = r.get_json()
    assert r.status_code == 409 and said['details']['cause'] == 'signs_otherwise', r.data
    assert 'RSA-PSS with SHA-256' in said['message'] and kms.asked('AsymmetricSign') == []


@pytest.mark.parametrize('named', [True, False], ids=['with its version', 'without'])
def test_after_a_rotation_a_ca_keeps_its_version(app, auth_client, client, kms, ring, named):  # noqa: F811
    provider_id = ring()
    ca = _made(auth_client, _new_ca(auth_client, provider_id, 'RSA-4096', label='ca'))
    key_id, version = _row(app, ca)
    if not named:
        _without_version(app, key_id)
    second = kms.rotate(version.split('/cryptoKeyVersions/')[0])
    kms.calls.clear()
    _works(app, auth_client, client, ca)
    assert set(kms.asked('AsymmetricSign')) == {version}
    done = _sync(auth_client, provider_id)
    assert (done['added'], done['removed'], done['missing_kept'], done['changed_referenced_key_ids']) == (1, 0, 0, [])
    assert _row(app, ca) == (key_id, version), 'the same row, named with its version from now on'
    assert _rows(app, provider_id) == {'ca/cryptoKeyVersions/1': key_id,
                                       'ca/cryptoKeyVersions/2': _rows(app, provider_id)['ca/cryptoKeyVersions/2']}
    kms.set(version, State.DISABLED)
    kms.calls.clear()
    r = issue(auth_client, ca['id'])
    assert r.status_code == 409 and r.get_json()['details']['cause'] == 'key_disabled', r.data
    assert kms.asked('AsymmetricSign') == [] and kms.state(second) == State.ENABLED


@pytest.mark.parametrize('read', [True, False], ids=['its public key read', 'unread'])
def test_the_certificate_tells_the_version_of_a_ca(app, auth_client, client, kms, ring, read):  # noqa: F811
    """Its version cannot sign: no other does in its place, whatever the row holds, and it signs again once it can."""
    provider_id = ring()
    ca = _made(auth_client, _new_ca(auth_client, provider_id, label='ca'))
    key_id, version = _row(app, ca)
    _without_version(app, key_id, **({} if read else {'public_key_pem': None}))
    kms.rotate(version.split('/cryptoKeyVersions/')[0])
    kms.set(version, State.DISABLED)
    kms.calls.clear()
    r = issue(auth_client, ca['id'])
    assert r.status_code == 409 and r.get_json()['details']['cause'] == 'key_disabled', r.data
    done = _sync(auth_client, provider_id)
    assert (done['added'], done['removed'], done['missing_kept']) == (1, 0, 1)
    assert _row(app, ca) == (key_id, version.split('/cryptoKeyVersions/')[0]) and kms.asked('AsymmetricSign') == []
    kms.set(version, State.ENABLED)
    _works(app, auth_client, client, ca)
    assert set(kms.asked('AsymmetricSign')) == {version}


@pytest.mark.parametrize('on_second', [False, True], ids=['the first in use', 'both'])
def test_two_rows_of_one_version_become_one(app, auth_client, client, kms, ring, on_second):  # noqa: F811
    """A sync that could not read the public key, or the restore of an older backup, leaves a row for each name."""
    provider_id = ring()
    ca = _made(auth_client, _new_ca(auth_client, provider_id, label='ca'))
    key_id, version = _row(app, ca)
    _without_version(app, key_id)
    kms.denied = {'GetPublicKey'}
    assert _sync(auth_client, provider_id)['added'] == 1
    second = _rows(app, provider_id)['ca/cryptoKeyVersions/1']
    kms.denied = set()
    if on_second:  # an authority of its own, as a restore may leave it: neither row is touched
        with app.app_context():
            db.session.add(CA(refid=str(uuid.uuid4()), descr='KMS second', crt='', hsm_key_id=second))
            db.session.commit()
    before = _rows(app, provider_id)
    _sync(auth_client, provider_id)
    if on_second:
        assert _rows(app, provider_id) == before
    else:
        assert _rows(app, provider_id) == {'ca/cryptoKeyVersions/1': key_id} and _row(app, ca) == (key_id, version)
        _works(app, auth_client, client, ca)


def test_a_key_of_no_ca_named_without_its_version(app, auth_client, kms, ring):  # noqa: F811
    provider_id = ring()
    key = kms.key('free')
    _sync(auth_client, provider_id)
    key_id = _rows(app, provider_id)['free/cryptoKeyVersions/1']
    _without_version(app, key_id)
    path, body = f'/api/v2/hsm/keys/{key_id}/sign', {'data': base64.b64encode(b'x').decode()}
    assert auth_client.post(path, json=body).status_code == 200, 'its only version'
    kms.rotate(key)
    r = auth_client.post(path, json=body)
    said = r.get_json()
    assert r.status_code == 409 and said['details']['cause'] == 'key_ambiguous', r.data
    assert 'several versions' in said['message'] and 'sync the keys' in said['message']
    r = auth_client.delete(f'/api/v2/hsm/keys/{key_id}')
    assert r.status_code == 409 and r.get_json()['details']['cause'] == 'key_ambiguous', r.data
    assert kms.asked('DestroyCryptoKeyVersion') == []
    done = _sync(auth_client, provider_id)
    assert (done['added'], done['removed']) == (2, 1)
    assert set(_rows(app, provider_id)) == {'free/cryptoKeyVersions/1', 'free/cryptoKeyVersions/2'}


# ---------------------------------------------------------------- deletion beside a CA

def test_a_free_key_named_without_its_version_goes_alone(app, auth_client, kms, ring):  # noqa: F811
    """After a rotation, the version whose public key UCM read is the one deleted."""
    provider_id = ring()
    first = kms.key('free') + '/cryptoKeyVersions/1'
    _sync(auth_client, provider_id)
    key_id = _rows(app, provider_id)['free/cryptoKeyVersions/1']
    read = auth_client.get(f'/api/v2/hsm/keys/{key_id}/public').get_json()['data']['pem']
    _without_version(app, key_id, public_key_pem=read)
    second = kms.rotate(first.split('/cryptoKeyVersions/')[0])
    assert auth_client.delete(f'/api/v2/hsm/keys/{key_id}').status_code == 204
    assert (kms.state(first), kms.state(second)) == (State.DESTROY_SCHEDULED, State.ENABLED)


def test_another_version_goes_that_of_a_ca_stays(app, auth_client, client, kms, ring):  # noqa: F811
    provider_id = ring()
    ca = _made(auth_client, _new_ca(auth_client, provider_id, label='ca'))
    key_id, version = _row(app, ca)
    second = kms.rotate(version.split('/cryptoKeyVersions/')[0])
    _sync(auth_client, provider_id)
    r = auth_client.delete(f'/api/v2/hsm/keys/{key_id}')
    assert r.status_code == 409 and 'backs the' in r.get_json()['message'], r.data
    other = _rows(app, provider_id)['ca/cryptoKeyVersions/2']
    assert auth_client.delete(f'/api/v2/hsm/keys/{other}').status_code == 204
    assert kms.asked('DestroyCryptoKeyVersion') == [second] and kms.state(version) == State.ENABLED
    _works(app, auth_client, client, ca)


@pytest.mark.parametrize('mine, theirs', [(True, True), (True, False), (False, True), (False, False)])
def test_nor_does_that_of_a_ca_go_through_a_second_provider(
        app, auth_client, client, kms, ring, mine, theirs):  # noqa: F811
    """One key, seen with its version or without, on either side."""
    ca = _made(auth_client, _new_ca(auth_client, ring(), label='ca'))
    key_id, version = _row(app, ca)
    twin = ring()
    _sync(auth_client, twin)
    (second,) = _rows(app, twin).values()
    for row_id, named in ((key_id, mine), (second, theirs)):
        if not named:
            _without_version(app, row_id)
    offered = {k['id'] for k in auth_client.get('/api/v2/hsm/keys?unused=true').get_json()['data']}
    assert key_id not in offered
    kms.calls.clear()
    for r in (auth_client.delete(f'/api/v2/hsm/keys/{second}'),
              auth_client.post(f'/api/v2/hsm/keys/{second}/sign', json={'data': 'eA=='}),
              auth_client.post('/api/v2/cas', json={'type': 'root', 'commonName': 'KMS twin', 'validityYears': 1,
                                                    'hsm_key_id': second})):
        assert r.status_code == 409 and 'KMS root' in r.get_json()['message'], r.data
    assert kms.asked('DestroyCryptoKeyVersion') == [] and kms.state(version) == State.ENABLED
    _works(app, auth_client, client, ca)


def test_the_new_key_of_a_failed_ca_goes_alone(app, auth_client, kms, ring):  # noqa: F811
    provider_id = ring()
    kept = kms.key('kept', versions=2)
    kms.denied = {'AsymmetricSign'}
    assert _new_ca(auth_client, provider_id, label='made').status_code >= 400
    assert kms.asked('DestroyCryptoKeyVersion') == [f'{RING}/cryptoKeys/made/cryptoKeyVersions/1']
    assert {v.state for v in kms.versions[kept].values()} == {State.ENABLED}
    assert _rows(app, provider_id) == {}


# ---------------------------------------------------------------- synchronisation

def test_a_sync_follows_the_versions(app, auth_client, client, kms, ring):  # noqa: F811
    provider_id = ring()
    ca = _made(auth_client, _new_ca(auth_client, provider_id, label='ca'))
    key_id, version = _row(app, ca)
    free = kms.key('free')
    imported = kms.rotate(free, state=State.PENDING_IMPORT)
    assert _sync(auth_client, provider_id)['added'] == 1
    kms.set(imported, State.ENABLED)
    done = _sync(auth_client, provider_id)
    assert (done['added'], done['removed'], done['unchanged']) == (1, 0, 2)
    before = _rows(app, provider_id)
    assert _sync(auth_client, provider_id)['unchanged'] == 3 and _rows(app, provider_id) == before
    kms.set(f'{free}/cryptoKeyVersions/1', State.DESTROYED)
    for state in (State.DISABLED, State.DESTROY_SCHEDULED, State.DESTROYED):
        kms.set(version, state)
        done = _sync(auth_client, provider_id)
        assert done['missing_kept'] == 1 and _row(app, ca) == (key_id, version)
    assert set(_rows(app, provider_id)) == {'ca/cryptoKeyVersions/1', 'free/cryptoKeyVersions/2'}
    kms.set(version, State.ENABLED)
    assert _sync(auth_client, provider_id)['missing_kept'] == 0
    _works(app, auth_client, client, ca)


def test_a_sync_without_the_right_to_read_versions_removes_nothing(app, auth_client, kms, ring):  # noqa: F811
    provider_id = ring()
    key = kms.key('free')
    _sync(auth_client, provider_id)
    before = _rows(app, provider_id)
    _without_version(app, before['free/cryptoKeyVersions/1'])
    kms.denied = {('ListCryptoKeyVersions', key)}
    done = _sync(auth_client, provider_id)
    assert (done['listing_errors'], done['removed'], done['missing_kept']) == (1, 0, 1)
    assert _rows(app, provider_id) == {'free': before['free/cryptoKeyVersions/1']}
    kms.denied = set()
    done = _sync(auth_client, provider_id)
    assert (done['added'], done['removed']) == (1, 1) and set(_rows(app, provider_id)) == set(before)


@pytest.fixture
def full_ring(app, kms, ring):  # noqa: F811
    """(its provider's id, the ids of its 30 rows named without a version, 5 of them the keys of a CA each)"""
    provider_id = ring()
    with app.app_context():
        for n in range(30):
            symmetric = n >= 25
            name = kms.key(f'k{n}', *((Algorithm.GOOGLE_SYMMETRIC_ENCRYPTION, Purpose.ENCRYPT_DECRYPT) if symmetric else ()))
            db.session.add(HsmKey(provider_id=provider_id, key_identifier=name, label=f'k{n}', purpose='signing',
                                  algorithm='UNKNOWN', key_type='symmetric' if symmetric else 'asymmetric'))
        db.session.flush()
        ids = [k.id for k in HsmKey.query.filter_by(provider_id=provider_id).order_by(HsmKey.id)]
        for key_id in ids[:5]:
            row = db.session.get(HsmKey, key_id)
            row.public_key_pem = kms.material[f'{row.key_identifier}/cryptoKeyVersions/1'].public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
            db.session.add(CA(refid=str(uuid.uuid4()), descr=f'KMS {key_id}', crt='', hsm_key_id=key_id))
        db.session.commit()
    kms.calls.clear()
    return provider_id, ids


def test_a_sync_asks_little(app, auth_client, kms, full_ring):  # noqa: F811
    """One listing of versions for each key pair, one public key for each row an authority uses, and that once."""
    provider_id, ids = full_ring

    def asked():
        found = {method: len(kms.asked(method)) for method in {m for m, _ in kms.calls}}
        kms.calls.clear()
        return found
    done = _sync(auth_client, provider_id)
    pages = {'GetKeyRing': 1, 'ListCryptoKeys': 15}  # two keys in each page of this service
    assert asked() == {**pages, 'ListCryptoKeyVersions': 25, 'GetPublicKey': 5}
    assert (done['added'], done['removed'], done['unchanged'], done['listing_errors']) == (20, 20, 10, 0)
    rows = _rows(app, provider_id)
    assert [rows[f'k{n}/cryptoKeyVersions/1'] for n in range(5)] == ids[:5]
    assert [rows[f'k{n}'] for n in range(25, 30)] == ids[25:]
    done = _sync(auth_client, provider_id)
    assert asked() == {**pages, 'ListCryptoKeyVersions': 25} and done['unchanged'] == 30


def test_a_sync_too_long_stops_by_itself(app, auth_client, client, kms, ring):  # noqa: F811
    """It ends before UCM gives it up, which would stop the signatures too, and removes nothing."""
    provider_id = ring(call_timeout=1)
    ca = _made(auth_client, _new_ca(auth_client, provider_id, label='ca'))
    for n in range(8):
        kms.key(f'k{n}')
    _sync(auth_client, provider_id)
    before = _rows(app, provider_id)
    kms.slow = {'ListCryptoKeyVersions': 0.6}
    began = time.monotonic()
    done = _sync(auth_client, provider_id)
    assert time.monotonic() - began < 4 and done['listing_errors'] and done['removed'] == 0
    assert _rows(app, provider_id) == before
    _works(app, auth_client, client, ca)


@pytest.fixture
def large_ring(kms, ring, monkeypatch):  # noqa: F811
    """(its provider's id, its 12 key pairs): 6 with nothing to list, more than one sync has the time to read."""
    monkeypatch.setattr('services.hsm.gcp_provider._READ', {}, raising=False)
    names = [kms.key(f'k{n:02}') for n in range(12)]
    for name in names[:6]:
        kms.set(f'{name}/cryptoKeyVersions/1', State.DISABLED)
    provider_id = ring(call_timeout=1)
    kms.slow = {'ListCryptoKeyVersions': 0.35}
    return provider_id, names


def test_the_syncs_of_a_large_ring_read_it_all_in_turn(app, auth_client, kms, large_ring):  # noqa: F811
    provider_id, names = large_ring

    def syncs(count):
        kms.calls.clear()
        for _ in range(count):
            done = _sync(auth_client, provider_id)
            assert done['listing_errors'] and done['removed'] == 0
        return set(kms.asked('ListCryptoKeyVersions'))
    first = syncs(1)
    assert first != set(names)
    assert first | syncs(2) == set(names) and len(_rows(app, provider_id)) == 6
    assert syncs(3) == set(names), 'each in turn, those already read included'


def test_a_new_key_at_the_end_of_a_large_ring_is_found_at_once(app, auth_client, kms, large_ring):  # noqa: F811
    provider_id, names = large_ring
    kms.slow = {}
    _sync(auth_client, provider_id)
    from services.hsm import gcp_provider
    gcp_provider._READ.clear()  # another process, which has only the rows to go by
    kms.key('zz')
    for name in names[:6]:  # they have no row either
        del kms.keys[name]
    kms.slow = {'ListCryptoKeyVersions': 0.6}
    assert _sync(auth_client, provider_id)['listing_errors']
    assert 'zz/cryptoKeyVersions/1' in _rows(app, provider_id)


@pytest.mark.parametrize('state', [State.PENDING_GENERATION, State.PENDING_IMPORT])
def test_a_key_seen_while_it_is_made_is_found_by_the_next_sync(app, auth_client, kms, large_ring, state):  # noqa: F811
    provider_id, _names = large_ring
    kms.slow = {}
    _sync(auth_client, provider_id)
    version = kms.key('zz') + '/cryptoKeyVersions/1'
    kms.set(version, state)
    kms.slow = {'ListCryptoKeyVersions': 0.35}
    for _ in range(2):
        assert _sync(auth_client, provider_id)['listing_errors'] and 'zz/cryptoKeyVersions/1' not in _rows(app, provider_id)
    kms.set(version, State.ENABLED)
    _sync(auth_client, provider_id)
    assert 'zz/cryptoKeyVersions/1' in _rows(app, provider_id)


def test_a_large_ring_leaves_time_to_name_the_key_of_a_ca(app, auth_client, kms, large_ring):  # noqa: F811
    provider_id, names = large_ring
    kms.slow = {}
    ca = _made(auth_client, _new_ca(auth_client, provider_id, label='zz'))
    key_id = _row(app, ca)[0]
    _without_version(app, key_id)
    kms.slow = {'ListCryptoKeyVersions': 0.35}
    assert _sync(auth_client, provider_id)['listing_errors']
    assert _rows(app, provider_id)['zz/cryptoKeyVersions/1'] == key_id


def test_a_ring_whose_names_alone_take_too_long(app, auth_client, client, kms, large_ring):  # noqa: F811
    provider_id, _names = large_ring
    ca = _made(auth_client, _new_ca(auth_client, provider_id, label='zz'))
    kms.slow = {'ListCryptoKeys': 0.8}
    assert _sync(auth_client, provider_id)['listing_errors'] == 1
    _works(app, auth_client, client, ca)


def test_a_request_without_an_answer_ends_a_sync_not_the_signatures(app, auth_client, client, kms, ring):  # noqa: F811
    provider_id = ring(call_timeout=1)
    ca = _made(auth_client, _new_ca(auth_client, provider_id, label='ca'))
    kms.slow = {'ListCryptoKeyVersions': 9}
    assert _sync(auth_client, provider_id)['listing_errors'] == 1
    _works(app, auth_client, client, ca)
    kms.slow = {'ListCryptoKeys': 9}
    assert auth_client.post(f'/api/v2/hsm/providers/{provider_id}/sync').status_code == 500
    _works(app, auth_client, client, ca)


def test_a_quota_exceeded_is_not_a_wrong_digest(app, auth_client, client, kms, ring):  # noqa: F811
    """RSA-4096 signs with SHA-512 at Google: without its answer, SHA-256 would be asked and refused."""
    ca = _made(auth_client, _new_ca(auth_client, ring(), 'RSA-4096', label='ca'))
    HsmService.forget_signing_hash(_row(app, ca)[0])
    kms.fails = {'GetCryptoKeyVersion': ['RESOURCE_EXHAUSTED']}  # the quota is back when the signature is asked
    r = issue(auth_client, ca['id'])
    said = r.get_json()
    assert r.status_code == 503 and said['details']['cause'] == 'busy' and 'quota' in said['message'], r.data
    assert 'another key' not in said['message']
    kms.fails = {'GetCryptoKeyVersion': 'RESOURCE_EXHAUSTED'}
    assert auth_client.post(f"/api/v2/crl/{ca['id']}/regenerate").status_code == 503
    kms.fails = {}
    _works(app, auth_client, client, ca)


def test_a_disabled_version_is_not_offered(app, auth_client, kms, ring):  # noqa: F811
    provider_id = ring()
    version = kms.key('free') + '/cryptoKeyVersions/1'
    kms.set(version, State.DISABLED)
    assert _sync(auth_client, provider_id)['added'] == 0
    with pytest.raises(HsmKeyDisabled), app.app_context():
        HsmService._with_provider(db.session.get(HsmProvider, provider_id), lambda hsm: hsm.get_public_key(version))
