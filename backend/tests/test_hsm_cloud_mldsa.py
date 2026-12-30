"""ML-DSA on the cloud providers. Google Cloud KMS signs PQ_SIGN_ML_DSA_* versions over
the data itself and serves their public key in NIST_PQC form (mapped, not tested
against the real service). Azure Key Vault has no ML-DSA: every path says so."""
import pytest

from services.hsm.base_provider import HsmOperationError
from tests.kms_service import Algorithm, google, kms, kms_server  # noqa: F401 - fixtures
from utils import key_algorithms

pytestmark = pytest.mark.skipif(not key_algorithms.mldsa_supported(), reason='this build has no ML-DSA')

LEVELS = ('ML-DSA-44', 'ML-DSA-65', 'ML-DSA-87')


def _gcp():
    try:
        from google.cloud.kms_v1 import types
        from services.hsm import gcp_provider
    except ImportError:
        pytest.skip('google-cloud-kms not installed')
    if not gcp_provider.GCP_AVAILABLE:
        pytest.skip('google-cloud-kms not installed')
    return gcp_provider, types


@pytest.mark.parametrize('label', LEVELS)
def test_gcp_maps_ml_dsa_both_ways(label):
    gcp_provider, types = _gcp()
    algorithm = getattr(types.CryptoKeyVersion.CryptoKeyVersionAlgorithm, f"PQ_SIGN_{label.replace('-', '_')}")
    assert gcp_provider.ALGORITHM_TO_GCP[label] == algorithm
    assert gcp_provider.GCP_ALGORITHM_NAMES[algorithm] == label


@pytest.fixture
def ml_dsa(google, kms):  # noqa: F811
    """(the provider, a version that signs with ML-DSA-65, its public key)"""
    version = kms.key('pq', Algorithm.PQ_SIGN_ML_DSA_65) + '/cryptoKeyVersions/1'
    return google, version, kms.material[version].public_key()


def test_gcp_ml_dsa_refuses_a_digest(ml_dsa, kms):  # noqa: F811
    provider, version, _public = ml_dsa
    with pytest.raises(HsmOperationError, match='ML-DSA'):
        provider.sign(version, b'tbs', 'ML-DSA-65', hash_algorithm='sha256')
    assert kms.asked('AsymmetricSign') == []


def test_gcp_ml_dsa_signs_data_up_to_the_kms_cap(ml_dsa, kms):  # noqa: F811
    from services.hsm.gcp_provider import KMS_SIGN_DATA_MAX
    provider, version, public = ml_dsa
    data = b'\x30' * KMS_SIGN_DATA_MAX
    public.verify(provider.sign(version, data, 'ML-DSA-65'), data)
    assert KMS_SIGN_DATA_MAX == 64 * 1024 and len(kms.asked('AsymmetricSign')) == 1
    with pytest.raises(HsmOperationError, match='64 KiB'):
        provider.sign(version, data + b'\x30', 'ML-DSA-65')
    assert len(kms.asked('AsymmetricSign')) == 1, 'refused before the call'


# ---- Azure Key Vault --------------------------------------------------------------

def test_the_service_says_which_providers_hold_ml_dsa():
    import services.hsm  # noqa: F401  registers the providers
    from services.hsm import HsmService
    message = HsmService.mldsa_refusal('azure-keyvault', 'ML-DSA-65')
    assert 'ML-DSA' in message and 'azure-keyvault' in message and 'not available' in message
    assert HsmService.mldsa_refusal('azure-keyvault', 'EC-P256') is None
    assert HsmService.mldsa_refusal('pkcs11', 'ML-DSA-65') is None
    assert HsmService.mldsa_refusal('openbao', 'ML-DSA-87') is None


@pytest.mark.parametrize('provider_type, library', [
    ('google-kms', 'google-cloud-kms 3.11.0'), ('pkcs11', 'python-pkcs11 0.9.5')])
def test_a_client_library_too_old_is_named_not_the_type(monkeypatch, provider_type, library):
    import services.hsm  # noqa: F401
    from services.hsm import HsmService
    provider_class = HsmService._provider_registry.get(provider_type)
    if provider_class is None:
        pytest.skip(f'{provider_type} not registered')
    monkeypatch.setattr(provider_class, 'SIGNS_ML_DSA', False)
    for message in (HsmService.mldsa_refusal(provider_type, 'ML-DSA-65'),
                    _refusal_of(object.__new__(provider_class), 'ML-DSA-65')):
        assert 'ML-DSA keys are not available' in message and library in message
        assert 'needs a PKCS#11 3.2 token' not in message


@pytest.mark.parametrize('provider_type', ['google-kms', 'pkcs11'])
def test_the_library_named_is_the_floor_requirements_install(provider_type):
    import pathlib
    import services.hsm  # noqa: F401
    from services.hsm import HsmService
    provider_class = HsmService._provider_registry.get(provider_type)
    if provider_class is None:
        pytest.skip(f'{provider_type} not registered')
    package, version = provider_class.ML_DSA_LIBRARY.split()
    requirements = (pathlib.Path(__file__).parents[1] / 'requirements.txt').read_text().split()
    assert f'{package}>={version}' in requirements


def _refusal_of(provider, algorithm):
    with pytest.raises(HsmOperationError) as raised:
        provider.refuse_unsupported_algorithm(algorithm)
    return str(raised.value)


def test_the_azure_provider_itself_refuses_with_the_same_words():
    try:
        from services.hsm.azure_provider import AzureKeyVaultProvider
    except ImportError:
        pytest.skip('Azure SDK not installed')
    import services.hsm  # noqa: F401
    provider = object.__new__(AzureKeyVaultProvider)
    with pytest.raises(HsmOperationError, match="ML-DSA keys are not available with provider type 'azure-keyvault'"):
        provider.generate_key('pq', 'ML-DSA-65')


def _provider_row(app, type_name):
    from models import db
    from models.hsm import HsmProvider
    with app.app_context():
        row = HsmProvider(name=f'pq-refuse-{type_name}', type=type_name, config='{}')
        db.session.add(row)
        db.session.commit()
        return row.id


def _drop(app, provider_id):
    from models import db
    from models.hsm import HsmKey, HsmProvider
    with app.app_context():
        db.session.query(HsmKey).filter_by(provider_id=provider_id).delete()
        db.session.query(HsmProvider).filter_by(id=provider_id).delete()
        db.session.commit()


def test_key_generation_api_refuses_ml_dsa_on_azure(app, auth_client):
    pid = _provider_row(app, 'azure-keyvault')
    try:
        resp = auth_client.post(f'/api/v2/hsm/providers/{pid}/keys', json={
            'label': 'pq', 'algorithm': 'ML-DSA-65', 'purpose': 'signing'})
        assert resp.status_code == 400, resp.get_json()
        assert 'ML-DSA keys are not available' in resp.get_data(as_text=True)
    finally:
        _drop(app, pid)


def test_key_generation_api_says_the_build_lacks_ml_dsa(app, auth_client, monkeypatch):
    import services.hsm  # noqa: F401
    from services.hsm import HsmService
    if 'pkcs11' not in HsmService._provider_registry:
        pytest.skip('python-pkcs11 not installed')
    pid = _provider_row(app, 'pkcs11')
    monkeypatch.setattr(key_algorithms, 'mldsa_supported', lambda: False)
    key_algorithms._load()
    try:
        resp = auth_client.post(f'/api/v2/hsm/providers/{pid}/keys', json={
            'label': 'pq', 'algorithm': 'ML-DSA-65', 'purpose': 'signing'})
        assert resp.status_code == 400, resp.get_json()
        assert 'not available on this build' in resp.get_data(as_text=True)
    finally:
        monkeypatch.undo()
        key_algorithms._load()
        _drop(app, pid)


def test_ca_creation_refuses_a_new_ml_dsa_key_on_azure(app, auth_client):
    pid = _provider_row(app, 'azure-keyvault')
    try:
        resp = auth_client.post('/api/v2/cas', json={
            'type': 'root', 'commonName': 'pq-azure.test', 'organization': 'T',
            'hsm_provider_id': pid, 'hsm_key_label': 'pq', 'hsm_key_algorithm': 'ML-DSA-65'})
        assert resp.status_code == 400, resp.get_json()
        assert 'ML-DSA keys are not available' in resp.get_data(as_text=True)
    finally:
        _drop(app, pid)
