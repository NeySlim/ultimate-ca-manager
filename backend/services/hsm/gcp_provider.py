"""
Google Cloud KMS HSM Provider

Based on google-cloud-kms library.
Supports Google Cloud HSM (Cloud HSM) and software-backed keys.

A key pair is a VERSION of a CryptoKey (.../cryptoKeys/K/cryptoKeyVersions/N): only a symmetric key has a
primary version, so UCM names the version. Earlier releases stored the CryptoKey: ``version_of`` finds its version.
"""

import hashlib
import logging
import re
import time
from contextlib import contextmanager
from typing import Dict, List, Optional, Any

from utils import key_algorithms
from services.hsm.base_provider import (
    BaseHsmProvider, HsmKeyInfo,
    LONG_CALL, HsmConnectionError, HsmCredentialsRefused, HsmOperationError, HsmKeyAmbiguous, HsmKeyDisabled,
    HsmKeyExistsError, HsmKeyNeverMade, HsmKeyNotFoundError, HsmKeyNotReady, HsmKeyToBeDestroyed, HsmNewKeyUnsure,
    HsmOverQuota, HsmSignsOtherwise, HsmConfigError, HsmSecretKey
)
from services.hsm.key_binding import spki_of_pem

logger = logging.getLogger(__name__)

# Try to import Google Cloud libraries - they're optional
GCP_AVAILABLE = False
ALGORITHM_TO_GCP = {}
PURPOSE_TO_GCP = {}
GCP_ALGORITHM_NAMES = {}
SECRET_PURPOSES = frozenset()
# Mapped from the KMS API, not run against the service (google-cloud-kms 3.4+ names them)
UNTESTED_ALGORITHMS = frozenset({'ML-DSA-44', 'ML-DSA-65', 'ML-DSA-87'})
# AsymmetricSignRequest.data is capped at 64 KiB (the gcloud CLI enforces 65536 bytes):
# an ML-DSA version signs the data itself, so a CRL past that size cannot be signed.
KMS_SIGN_DATA_MAX = 64 * 1024
ML_DSA_VERSIONS = {}  # KMS algorithm -> label, versions that sign the data itself
VERSION = '/cryptoKeyVersions/'
# {key ring: {CryptoKey: when this process last read its versions}}: a large ring takes several syncs
_READ = {}
# Requests made for one answer: what comes back damaged is asked again (AsymmetricSignResponse, PublicKey)
INTEGRITY_ATTEMPTS = 3
# RSA_SIGN_PKCS1_3072_SHA256: what a version signs with, and nothing else
_SIGNS = re.compile(r'(RSA_SIGN_PKCS1|RSA_SIGN_PSS|EC_SIGN)_(?:\d+|P\d+|SECP256K1)_SHA(256|384|512)')
_SCHEMES = {'RSA_SIGN_PKCS1': 'RSA PKCS#1 v1.5', 'RSA_SIGN_PSS': 'RSA-PSS', 'EC_SIGN': 'ECDSA'}

try:
    from google.cloud import kms_v1
    from google.cloud.kms_v1 import types as kms_types
    from google.api_core import exceptions as gcp_exceptions, retry as gcp_retry
    from google.auth.exceptions import RefreshError
    from google.oauth2 import service_account
    GCP_AVAILABLE = True
    
    # Algorithm mappings (only defined if GCP is available)
    ALGORITHM_TO_GCP = {
        'RSA-2048': kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm.RSA_SIGN_PKCS1_2048_SHA256,
        'RSA-3072': kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm.RSA_SIGN_PKCS1_3072_SHA256,
        'RSA-4096': kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm.RSA_SIGN_PKCS1_4096_SHA512,
        'EC-P256': kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm.EC_SIGN_P256_SHA256,
        'EC-P384': kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm.EC_SIGN_P384_SHA384,
    }
    
    _STATE = kms_types.CryptoKeyVersion.CryptoKeyVersionState

    # Purpose mappings
    PURPOSE_TO_GCP = {
        'signing': kms_types.CryptoKey.CryptoKeyPurpose.ASYMMETRIC_SIGN,
        'encryption': kms_types.CryptoKey.CryptoKeyPurpose.ASYMMETRIC_DECRYPT,
    }
    
    # The purposes of a symmetric key; an older client library does not name them all
    SECRET_PURPOSES = frozenset(
        purpose for purpose in kms_types.CryptoKey.CryptoKeyPurpose
        if purpose.name in ('ENCRYPT_DECRYPT', 'RAW_ENCRYPT_DECRYPT', 'MAC', 'AES_WRAPPING'))

    # Algorithm names for reverse lookup
    GCP_ALGORITHM_NAMES = {
        kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm.RSA_SIGN_PKCS1_2048_SHA256: 'RSA-2048',
        kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm.RSA_SIGN_PKCS1_3072_SHA256: 'RSA-3072',
        kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm.RSA_SIGN_PKCS1_4096_SHA256: 'RSA-4096',
        kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm.RSA_SIGN_PKCS1_4096_SHA512: 'RSA-4096',
        kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm.EC_SIGN_P256_SHA256: 'EC-P256',
        kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm.EC_SIGN_P384_SHA384: 'EC-P384',
        kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm.RSA_DECRYPT_OAEP_2048_SHA256: 'RSA-2048',
        kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm.RSA_DECRYPT_OAEP_3072_SHA256: 'RSA-3072',
        kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm.RSA_DECRYPT_OAEP_4096_SHA512: 'RSA-4096',
    }

    for _label in sorted(UNTESTED_ALGORITHMS):
        _version = getattr(kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm,
                           f"PQ_SIGN_{_label.replace('-', '_')}", None)
        if _version is not None:
            ALGORITHM_TO_GCP[_label] = _version
            GCP_ALGORITHM_NAMES[_version] = _label
            ML_DSA_VERSIONS[_version] = _label
except ImportError:
    kms_v1 = None
    kms_types = None
    gcp_exceptions = None


def _grant_refused(error) -> bool:
    """Whether Google's token service answered that it refuses the account (RFC 6749 section 5.2), and
    did not merely fail to answer."""
    answer = error.args[1] if len(error.args) > 1 else None
    return isinstance(answer, dict) and answer.get('error') in (
        'invalid_grant', 'invalid_client', 'unauthorized_client')


def _crc32c_table():
    for value in range(256):
        for _ in range(8):
            value = (value >> 1) ^ (0x82F63B78 if value & 1 else 0)
        yield value


_CRC32C = tuple(_crc32c_table())


def _crc32c(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for byte in data:
        crc = (crc >> 8) ^ _CRC32C[(crc ^ byte) & 0xFF]
    return crc ^ 0xFFFFFFFF


def _same_name(one: str, other: str) -> Optional[bool]:
    """Whether two resource names are of one resource; None when one names its project and the other numbers it."""
    def parts(name):
        project, _, rest = name.partition('projects/')[2].partition('/')
        return project, rest or name
    (project, rest), (other_project, other_rest) = parts(one), parts(other)
    if rest != other_rest or project == other_project:
        return rest == other_rest
    return None if project.isdigit() != other_project.isdigit() else False


def _unusable(version) -> Exception:
    """Why a version that is not ENABLED gives neither a signature nor its public key."""
    state = version.state
    said = f"{version.name} is {getattr(state, 'name', state)}"
    if state == _STATE.DISABLED:
        return HsmKeyDisabled(said)
    if state in (_STATE.PENDING_GENERATION, _STATE.PENDING_IMPORT):
        return HsmKeyNotReady(said)
    if state == _STATE.DESTROY_SCHEDULED:
        return HsmKeyToBeDestroyed(said)
    if state in (_STATE.GENERATION_FAILED, _STATE.IMPORT_FAILED):
        return HsmKeyNeverMade(said)
    return HsmKeyNotFoundError(said)


@contextmanager
def _asking(what, key_identifier=None, permission=None):
    """What Google answers inside the block, as an HsmError; *permission*: the right a refusal is about."""
    try:
        yield
    except gcp_exceptions.NotFound:
        raise HsmKeyNotFoundError(f"Key not found: {key_identifier}")
    except gcp_exceptions.ResourceExhausted as e:
        raise HsmOverQuota(f"{what}: {e}")
    except gcp_exceptions.GoogleAPIError as e:
        error = HsmOperationError(f"{what}: {e}")
        error.permission = permission if isinstance(e, gcp_exceptions.PermissionDenied) else None
        raise error


class GcpKmsProvider(BaseHsmProvider):
    """
    Google Cloud KMS HSM Provider
    
    Config:
        project_id: GCP project ID
        location: KMS location (e.g., 'us-east1', 'global')
        key_ring: Key ring name
        service_account_json: Service account JSON (optional, uses default credentials if not provided)
        protection_level: 'HSM' or 'SOFTWARE' (default: 'HSM')
    """
    
    SIGNS_ML_DSA = bool(ML_DSA_VERSIONS)
    ML_DSA_LIBRARY = 'google-cloud-kms 3.11.0'
    HASH_NEEDS_CONNECTION = True
    MAKES_KEYS_LATER = True
    COUNTS_REFUSALS = False

    def __init__(self, config: Dict[str, Any]):
        if not GCP_AVAILABLE:
            raise HsmConfigError(
                "Google Cloud KMS library not installed. "
                "Install with: pip install google-cloud-kms"
            )
        
        super().__init__(config)
        
        # Validate config
        self.project_id = config.get('project_id')
        self.location = config.get('location', 'global')
        self.key_ring = config.get('key_ring')
        self.service_account_json = config.get('service_account_json')
        self.protection_level = config.get('protection_level', 'HSM')
        
        if not self.project_id:
            raise HsmConfigError("project_id is required")
        if not self.key_ring:
            raise HsmConfigError("key_ring is required")
        
        self._client: Optional[kms_v1.KeyManagementServiceClient] = None
        self._key_ring_path: Optional[str] = None
    
    def connect(self) -> bool:
        """Connect to Google Cloud KMS"""
        try:
            # Create client
            if self.service_account_json:
                # Use provided service account
                import json
                sa_info = json.loads(self.service_account_json)
                credentials = service_account.Credentials.from_service_account_info(sa_info)
                self._client = kms_v1.KeyManagementServiceClient(credentials=credentials)
            else:
                # Use default credentials (ADC)
                self._client = kms_v1.KeyManagementServiceClient()
            
            # Build key ring path
            self._key_ring_path = self._client.key_ring_path(
                self.project_id, self.location, self.key_ring
            )
            
            # Test connection by getting key ring
            self._client.get_key_ring(name=self._key_ring_path)
            
            self._connected = True
            logger.info(f"Connected to GCP KMS key ring: {self._key_ring_path}")
            return True
            
        except gcp_exceptions.NotFound:
            self._connected = False
            raise HsmConnectionError(f"Key ring not found: {self.key_ring}")
        except (gcp_exceptions.Unauthenticated, RefreshError) as e:
            self._connected = False
            # The key ring read above is the login. A missing right (403) says nothing of the credentials
            if isinstance(e, RefreshError) and not _grant_refused(e):
                raise HsmConnectionError(f"GCP KMS connection failed: {e}") from e
            raise HsmCredentialsRefused('Google Cloud KMS refused the credentials') from e
        except gcp_exceptions.ResourceExhausted as e:
            self._connected = False
            raise HsmOverQuota(f"GCP KMS connection failed: {e}")
        except gcp_exceptions.GoogleAPIError as e:
            self._connected = False
            raise HsmConnectionError(f"GCP KMS connection failed: {str(e)}")
        except Exception as e:
            self._connected = False
            raise HsmConnectionError(f"Connection failed: {str(e)}")
    
    def disconnect(self) -> None:
        """Disconnect from GCP KMS"""
        self._client = None
        self._key_ring_path = None
        self._connected = False
        logger.debug(f"Disconnected from GCP KMS")
    
    def test_connection(self) -> Dict[str, Any]:
        """Test connection to GCP KMS"""
        try:
            self.connect()
            
            # Count keys
            key_count = sum(1 for _ in self._client.list_crypto_keys(parent=self._key_ring_path))
            
            info = {
                'success': True,
                'message': 'Connection successful',
                'details': {
                    'project_id': self.project_id,
                    'location': self.location,
                    'key_ring': self.key_ring,
                    'key_count': key_count,
                    'protection_level': self.protection_level
                }
            }
            
            self.disconnect()
            return info
            
        except HsmConnectionError as e:
            return {
                'success': False,
                'message': str(e),
                'cause': e.cause,
            }
        except Exception as e:
            return {
                'success': False,
                'message': f"Test failed: {str(e)}"
            }
    
    def list_keys(self) -> List[HsmKeyInfo]:
        """List all keys in the key ring"""
        if not self._client:
            raise HsmOperationError("Not connected")
        
        self.list_errors = []  # an unread key is not an absent key (sync_keys)
        # A request begun before that end is over before the whole call is given up: past it the module would be
        # said not to answer, and nothing would be signed for a while
        self._list_until = time.monotonic() + self.call_seconds * (LONG_CALL - 2.5)  # then one more for version_among
        crypto_keys, infos = [], {}

        with _asking("Failed to list keys", self._key_ring_path):
            for crypto_key in self._client.list_crypto_keys(parent=self._key_ring_path, **self._bounded()):
                crypto_keys.append(crypto_key)
                if self._list_ended():
                    break
        read = _READ.setdefault(self._key_ring_path, {})
        for crypto_key in self._in_turn(crypto_keys, read):
            name = crypto_key.name
            if self._list_ended():
                self.list_errors.append("the other keys were not read in time")
                break
            try:
                infos[name], pending = self._key_infos(crypto_key)
            except Exception as e:
                logger.warning(f"Failed to read key: {e}")
                self.list_errors.append(f"{name}: {e}")
                if self._list_ended():
                    break
                pending = False
            if not pending:  # else it keeps its turn, for the next sync to find it
                read[name] = time.monotonic()
        return [info for crypto_key in crypto_keys for info in infos.get(crypto_key.name, ())]

    def _in_turn(self, crypto_keys, read):
        """The keys nothing is asked for, those with a row that lacks its version, those new to UCM, then the others,
        the one read the longest ago first."""
        rows = self.known_identifiers
        known = {identifier.partition(VERSION)[0] for identifier in rows}

        def rank(name):
            return 3 if name in read else 1 if name in rows else 3 if name in known else 2
        return sorted(crypto_keys, key=lambda k: (
            0 if k.purpose in SECRET_PURPOSES else rank(k.name), read.get(k.name, 0)))

    def _bounded(self) -> dict:
        """One request ends within the provider's time limit; the library would ask again for a minute."""
        return {'timeout': self.call_seconds, 'retry': gcp_retry.Retry(
            predicate=gcp_retry.if_exception_type(gcp_exceptions.ServiceUnavailable), timeout=self.call_seconds / 2)}

    def _list_ended(self) -> bool:
        return time.monotonic() >= self._list_until
    
    def _key_infos(self, crypto_key):
        """(a symmetric key, or each version of a key pair that can be used; whether a version is still being made).
        What this client library does not know, a purpose or an algorithm Google added since, is left out."""
        name = crypto_key.name.split('/')[-1]
        if not isinstance(crypto_key.purpose, kms_types.CryptoKey.CryptoKeyPurpose):
            logger.info("Google KMS key %s left out: unknown purpose %s", name, crypto_key.purpose)
            return [], False
        pending = False
        if crypto_key.purpose in SECRET_PURPOSES:
            found = [(crypto_key.name, name, crypto_key.primary or crypto_key.version_template)]
        else:
            found = []
            for version in self._client.list_crypto_key_versions(parent=crypto_key.name, **self._bounded()):
                if self._list_ended():
                    raise HsmOperationError("its versions were not read in time")
                pending = pending or version.state in (_STATE.PENDING_GENERATION, _STATE.PENDING_IMPORT)
                if version.state == _STATE.ENABLED:
                    number = version.name.split('/')[-1]
                    found.append((version.name, name if number == '1' else f'{name}/{number}', version))
        infos = []
        for identifier, label, holder in found:
            if isinstance(holder.algorithm, kms_types.CryptoKeyVersion.CryptoKeyVersionAlgorithm):
                infos.append(self._key_info(crypto_key, identifier, label, holder))
            else:
                logger.info("Google KMS key %s left out: unknown algorithm %s", label, holder.algorithm)
        return infos, pending

    def version_among(self, key_identifier, spki, listed):
        versions = [info for info in listed if info.key_identifier.startswith(key_identifier + VERSION)]
        if spki is None and len(versions) != 1:
            return None
        for info in versions:
            if time.monotonic() >= self._list_until + self.call_seconds:
                return None
            with _asking("Failed to get public key", info.key_identifier):
                info.public_key_pem = self._public_key(info.key_identifier, info.algorithm, **self._bounded())
            if spki is None or spki_of_pem(info.public_key_pem) == spki:
                return info
        return None

    @staticmethod
    def _key_info(crypto_key, identifier, label, holder) -> HsmKeyInfo:
        """*holder*: what says the algorithm and the protection level, a version or the template of the next ones"""
        purposes = kms_types.CryptoKey.CryptoKeyPurpose
        return HsmKeyInfo(
            key_identifier=identifier,
            label=label,
            algorithm=GCP_ALGORITHM_NAMES.get(holder.algorithm) or holder.algorithm.name,
            key_type='symmetric' if crypto_key.purpose in SECRET_PURPOSES else 'asymmetric',
            purpose={purposes.ASYMMETRIC_SIGN: 'signing', purposes.ASYMMETRIC_DECRYPT: 'encryption',
                     purposes.ENCRYPT_DECRYPT: 'encryption'}.get(crypto_key.purpose, 'all'),
            is_extractable=False,  # GCP KMS keys are never extractable
            metadata={'protection_level': getattr(holder.protection_level, 'name', None) or str(holder.protection_level)},
        )
    
    def generate_key(
        self,
        label: str,
        algorithm: str,
        purpose: str = 'signing',
        extractable: bool = False
    ) -> HsmKeyInfo:
        """Ask GCP KMS for a new key, named without its version: ``finish_key`` gives it once made"""
        self.refuse_unsupported_algorithm(algorithm)
        if not self._client:
            raise HsmOperationError("Not connected")
        
        if algorithm not in ALGORITHM_TO_GCP:
            raise HsmOperationError(f"Unsupported algorithm: {algorithm}")
        
        if extractable:
            logger.warning("GCP KMS keys cannot be extractable, ignoring extractable=True")
        
        try:
            # Determine purpose
            if purpose == 'signing':
                gcp_purpose = kms_types.CryptoKey.CryptoKeyPurpose.ASYMMETRIC_SIGN
            elif purpose == 'encryption':
                gcp_purpose = kms_types.CryptoKey.CryptoKeyPurpose.ASYMMETRIC_DECRYPT
            else:
                gcp_purpose = kms_types.CryptoKey.CryptoKeyPurpose.ASYMMETRIC_SIGN
            
            # Determine protection level
            if self.protection_level.upper() == 'HSM':
                protection = kms_types.ProtectionLevel.HSM
            else:
                protection = kms_types.ProtectionLevel.SOFTWARE
            
            # Create key
            crypto_key = kms_types.CryptoKey(
                purpose=gcp_purpose,
                version_template=kms_types.CryptoKeyVersionTemplate(
                    algorithm=ALGORITHM_TO_GCP[algorithm],
                    protection_level=protection
                )
            )
            
            created_key = self._client.create_crypto_key(
                parent=self._key_ring_path,
                crypto_key_id=label,
                crypto_key=crypto_key
            )
            
            logger.info(f"Asked GCP KMS for key '{label}' ({algorithm})")
            return HsmKeyInfo(
                key_identifier=created_key.name,
                label=label,
                algorithm=algorithm,
                key_type='asymmetric',
                purpose=purpose,
                is_extractable=False,
                metadata={'protection_level': protection.name}
            )
            
        except gcp_exceptions.AlreadyExists:
            raise HsmKeyExistsError(f"Key already exists: {label}. To use it, sync the keys and choose it as an "
                                    f"existing key; if the sync does not list it, give another name")
        except gcp_exceptions.ResourceExhausted as e:
            raise HsmOverQuota(f"Failed to generate key: {str(e)}")
        except gcp_exceptions.ClientError as e:  # 4xx: refused, nothing was made
            raise HsmOperationError(f"Failed to generate key: {str(e)}")
        except gcp_exceptions.GoogleAPIError as e:
            raise HsmNewKeyUnsure(f"Failed to generate key: {str(e)}")
    
    def finish_key(self, made):
        with _asking("Failed to read the new key", made.key_identifier, 'cloudkms.cryptoKeyVersions.list'):
            version = next(iter(self._client.list_crypto_key_versions(
                parent=made.key_identifier, **self._bounded())), None)
        if version is None or version.state == _STATE.PENDING_GENERATION:
            return None
        if version.state != _STATE.ENABLED:
            raise _unusable(version)
        made.key_identifier = version.name
        # A key just made is kept without its public key, whatever kept it from being read
        try:
            made.public_key_pem = self._public_key(version.name, made.algorithm)
        except Exception as e:
            logger.warning(f"Failed to get public key: {e}")
        return made

    @classmethod
    def names_several(cls, key_identifier):
        return VERSION not in key_identifier

    def version_of(self, key_identifier, spki):
        """A symmetric key keeps its own name: it is used, and deleted, as a whole."""
        if not self.names_several(key_identifier):
            return key_identifier
        with _asking("Failed to read the versions of the key", key_identifier):
            if self._client.get_crypto_key(name=key_identifier).purpose in SECRET_PURPOSES:
                return key_identifier
            versions = list(self._client.list_crypto_key_versions(parent=key_identifier))
            usable = [v for v in versions if v.state == _STATE.ENABLED]
            if spki is None and len(usable) > 1:
                raise HsmKeyAmbiguous(f"{key_identifier} has {len(usable)} versions in use")
            for version in usable:
                if spki is None or spki_of_pem(self._public_key(
                        version.name, GCP_ALGORITHM_NAMES.get(version.algorithm))) == spki:
                    return version.name
        # Its own is among those that cannot be used, if it is still there: the one that can come back says so
        why = [_unusable(v) for v in versions if v.state != _STATE.ENABLED]
        for kind in (HsmKeyDisabled, HsmKeyNotReady, HsmKeyToBeDestroyed):
            for error in why:
                if isinstance(error, kind):
                    raise error
        raise HsmKeyNotFoundError(f"No version of {key_identifier} is this key")

    def _version(self, key_identifier: str):
        """The version *key_identifier* names, ENABLED, or the only one it can mean"""
        name = self.version_of(key_identifier, None)
        if self.names_several(name):
            raise HsmSecretKey('The key is symmetric')
        version = self._client.get_crypto_key_version(name=name)
        if version.state != _STATE.ENABLED:
            raise _unusable(version)
        return version

    def _intact(self, ask, intact):
        """The answer of *ask*, asked again when it is not *intact*: the client library checks nothing itself."""
        for _ in range(INTEGRITY_ATTEMPTS):
            answer = ask()
            if intact(answer):
                return answer
        raise HsmOperationError('The answer of Google Cloud KMS failed its integrity check')

    def _public_key(self, name, algorithm, **bounds) -> str:
        """Public key PEM of the ENABLED version *name*, whose *algorithm* is UCM's label"""
        if algorithm not in ML_DSA_VERSIONS.values():
            return self._intact(
                lambda: self._client.get_public_key(request={'name': name}, **bounds),
                lambda a: _same_name(a.name, name) is not False and a.pem_crc32c == _crc32c(a.pem.encode())).pem
        # KMS serves no PEM for a post-quantum version: the raw FIPS 204 key, as SPKI here
        request = {'name': name, 'public_key_format': kms_types.PublicKey.PublicKeyFormat.NIST_PQC}
        answer = self._intact(
            lambda: self._client.get_public_key(request=request, **bounds),
            lambda a: _same_name(a.name, name) is not False
            and a.public_key.crc32c_checksum == _crc32c(a.public_key.data))
        registered = key_algorithms.get(algorithm)
        if registered is None:
            raise HsmOperationError(f'{algorithm} keys are not available on this build')
        from cryptography.hazmat.primitives import serialization
        return registered.public_class.from_public_bytes(bytes(answer.public_key.data)).public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()

    @classmethod
    def erases_too(cls, key_identifier, config, other_identifier, other_config):
        """The version named goes, alone. A name without one may mean any of them; its public key told them apart."""
        (key, _, version), (other, _, other_version) = (
            identifier.partition(VERSION) for identifier in (key_identifier, other_identifier))
        same = _same_name(key, other)
        if same is False or (version and other_version and version != other_version):
            return False
        return same if version == other_version else None

    def delete_key(self, key_identifier: str) -> bool:
        """Schedule the destruction of the version named, or of every version of a symmetric key"""
        if not self._client:
            raise HsmOperationError("Not connected")
        
        with _asking("Failed to delete key", key_identifier):
            name = self.version_of(key_identifier, None)
            versions = (list(self._client.list_crypto_key_versions(parent=name)) if self.names_several(name)
                        else [self._client.get_crypto_key_version(name=name)])
            for version in versions:
                if version.state in (_STATE.PENDING_GENERATION, _STATE.PENDING_IMPORT):
                    raise _unusable(version)  # KMS cannot destroy it yet
            for version in versions:
                if version.state in (_STATE.ENABLED, _STATE.DISABLED):
                    self._client.destroy_crypto_key_version(name=version.name)
        logger.info(f"Scheduled the destruction of key: {name}")
        return True

    def get_public_key(self, key_identifier: str) -> str:
        """Get public key in PEM format"""
        if not self._client:
            raise HsmOperationError("Not connected")
        
        with _asking("Failed to get public key", key_identifier):
            version = self._version(key_identifier)
            return self._public_key(version.name, GCP_ALGORITHM_NAMES.get(version.algorithm))

    @staticmethod
    def _signs_with(version):
        """(padding or curve family, digest) a KMS key version is bound to, as its algorithm names them
        (RSA_SIGN_PKCS1_3072_SHA256 signs with SHA-256, not SHA-384); None for ML-DSA, which signs the
        data itself. Any other is refused."""
        algorithm = getattr(version, 'algorithm', None)
        if algorithm in ML_DSA_VERSIONS:
            return None
        name = getattr(algorithm, 'name', '') or str(algorithm or '')
        bound = _SIGNS.fullmatch(name)
        if bound is None:
            raise HsmOperationError(f"KMS key version {name or '?'} names no digest UCM signs with")
        return bound[1], f'sha{bound[2]}'

    def hash_for_key(self, key_identifier, key_algorithm, requested='sha256'):
        """KMS binds the digest to the key version: the signature must name
        that digest whatever was requested."""
        if not self._client:
            raise HsmOperationError("Not connected")
        with _asking("Failed to read the key", key_identifier):
            bound = self._signs_with(self._version(key_identifier))
        return bound[1] if bound else requested

    def sign(
        self,
        key_identifier: str,
        data: bytes,
        algorithm: Optional[str] = None,
        hash_algorithm: Optional[str] = None,
        padding: Optional[str] = None
    ) -> bytes:
        """Sign data with the version named: its algorithm decides, and another one asked for is refused"""
        if not self._client:
            raise HsmOperationError("Not connected")
        
        with _asking("Signing failed", key_identifier):
            version = self._version(key_identifier)
            bound = self._signs_with(version)
            if bound is None:
                # ML-DSA: KMS signs the data itself, pure with an empty context
                if hash_algorithm or padding:
                    raise HsmOperationError("ML-DSA signs the data itself: no digest applies")
                if len(data) > KMS_SIGN_DATA_MAX:
                    raise HsmOperationError(
                        f"Google Cloud KMS signs at most 64 KiB with ML-DSA, which signs the data "
                        f"itself; this request carries {len(data)} bytes (a CRL this large needs "
                        f"another provider)")
                request, verified = {'data': data, 'data_crc32c': _crc32c(data)}, 'verified_data_crc32c'
            else:
                scheme, digest_name = bound
                if (hash_algorithm or digest_name) != digest_name or (padding == 'pss') != (scheme == 'RSA_SIGN_PSS'):
                    raise HsmSignsOtherwise(f"{_SCHEMES[scheme]} with SHA-{digest_name[3:]}")
                digest = hashlib.new(digest_name, data).digest()
                request, verified = ({'digest': {digest_name: digest}, 'digest_crc32c': _crc32c(digest)},
                                     'verified_digest_crc32c')
            response = self._intact(
                lambda: self._client.asymmetric_sign(request={'name': version.name, **request}),
                lambda a: getattr(a, verified) and _same_name(a.name, version.name) is not False
                and a.signature_crc32c == _crc32c(a.signature))
        logger.debug(f"Signed {len(data)} bytes with key {key_identifier}")
        return response.signature


def is_available() -> bool:
    """Check if GCP KMS provider is available"""
    return GCP_AVAILABLE
