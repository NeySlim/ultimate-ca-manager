"""
OpenBao / HashiCorp Vault Transit Secrets Engine HSM Provider

Uses the Transit Secrets Engine API for key management and cryptographic operations.
Compatible with both OpenBao and HashiCorp Vault.

Docs: https://openbao.org/docs/secrets/transit/
"""

import base64
import hashlib
import logging
import re
from typing import Dict, List, Optional, Any

import requests

import fips_mode
from utils import key_algorithms
from services.hsm.base_provider import (
    REMOTE_CALLS, BaseHsmProvider, HsmKeyInfo,
    HsmConnectionError, HsmCredentialsRefused, HsmTimeout, HsmOperationError, HsmKeyExistsError,
    HsmKeyNotFoundError, HsmConfigError, HsmNoPublicKey, HsmSecretKey
)

logger = logging.getLogger(__name__)

# UCM algorithm -> OpenBao Transit key type
ALGORITHM_TO_TRANSIT = {
    'RSA-2048': ('rsa-2048', 'asymmetric'),
    'RSA-3072': ('rsa-3072', 'asymmetric'),
    'RSA-4096': ('rsa-4096', 'asymmetric'),
    'EC-P256': ('ecdsa-p256', 'asymmetric'),
    'EC-P384': ('ecdsa-p384', 'asymmetric'),
    'EC-P521': ('ecdsa-p521', 'asymmetric'),
    'ML-DSA-44': ('mldsa-44', 'asymmetric'),
    'ML-DSA-65': ('mldsa-65', 'asymmetric'),
    'ML-DSA-87': ('mldsa-87', 'asymmetric'),
    'AES-256': ('aes256-gcm96', 'symmetric'),
}

# OpenBao Transit key type -> UCM algorithm (reverse mapping)
TRANSIT_TO_ALGORITHM = {
    'rsa-2048': 'RSA-2048',
    'rsa-3072': 'RSA-3072',
    'rsa-4096': 'RSA-4096',
    'ecdsa-p256': 'EC-P256',
    'ecdsa-p384': 'EC-P384',
    'ecdsa-p521': 'EC-P521',
    'mldsa-44': 'ML-DSA-44',
    'mldsa-65': 'ML-DSA-65',
    'mldsa-87': 'ML-DSA-87',
    'aes256-gcm96': 'AES-256',
    'aes128-gcm96': 'AES-128',
    'ed25519': 'Ed25519',
    'chacha20-poly1305': 'ChaCha20',
}
# The only Transit key types listed in FIPS mode, a type unknown here being left out: OpenBao signs,
# not the loaded module, so EdDSA and ML-DSA stay out whatever that module approves
FIPS_APPROVED_TRANSIT = frozenset({'rsa-2048', 'rsa-3072', 'rsa-4096', 'ecdsa-p256', 'ecdsa-p384', 'ecdsa-p521',
                                   'aes128-gcm96', 'aes256-gcm96', 'hmac', 'aes128-cmac', 'aes192-cmac', 'aes256-cmac'})


def fips_hides_transit(transit_type) -> bool:
    """Whether FIPS mode leaves a Transit key of *transit_type* out of the inventory."""
    return transit_type not in FIPS_APPROVED_TRANSIT and fips_mode.enabled()
# Transit keys that sign the input itself (pure ML-DSA, empty context): no hash_algorithm
PURE_SIGNING_TRANSIT = frozenset({'mldsa-44', 'mldsa-65', 'mldsa-87'})
# The CMAC types are those of Vault Enterprise
_SYMMETRIC_TRANSIT = frozenset({'aes128-gcm96', 'aes256-gcm96', 'chacha20-poly1305', 'xchacha20-poly1305', 'hmac',
                                'aes128-cmac', 'aes192-cmac', 'aes256-cmac'})

# Hash algorithm for signing based on key type
SIGN_HASH_ALGORITHM = {
    'RSA-2048': 'sha2-256',
    'RSA-3072': 'sha2-384',
    'RSA-4096': 'sha2-512',
    'EC-P256': 'sha2-256',
    'EC-P384': 'sha2-384',
    'EC-P521': 'sha2-512',
}

# Signature algorithm name for Transit API
TRANSIT_HASH = {'sha256': 'sha2-256', 'sha384': 'sha2-384', 'sha512': 'sha2-512'}

SIGN_ALGORITHM = {
    'RSA-2048': 'pkcs1v15',
    'RSA-3072': 'pkcs1v15',
    'RSA-4096': 'pkcs1v15',
}


def _public_pem(transit_type: str, public_key: Optional[str]) -> Optional[str]:
    """SubjectPublicKeyInfo PEM of a Transit public key: an ML-DSA one comes as the
    base64 of the raw FIPS 204 key, turned here into the RFC 9881 SPKI."""
    if not public_key or transit_type not in PURE_SIGNING_TRANSIT:
        return public_key
    registered = key_algorithms.get(TRANSIT_TO_ALGORITHM[transit_type])
    if registered is None:
        raise HsmOperationError(f'{TRANSIT_TO_ALGORITHM[transit_type]} keys are not available on this build')
    from cryptography.hazmat.primitives import serialization
    key = registered.public_class.from_public_bytes(base64.b64decode(public_key))
    return key.public_bytes(serialization.Encoding.PEM,
                            serialization.PublicFormat.SubjectPublicKeyInfo).decode()


# What OpenBao and Vault add to "permission denied" when the token itself is unknown, revoked or expired
_DEAD_TOKEN = re.compile(r'\b(invalid|bad) token\b', re.IGNORECASE)


def is_available() -> bool:
    """OpenBao provider uses requests — always available"""
    return True


class OpenBaoProvider(BaseHsmProvider):
    """
    OpenBao / Vault Transit Secrets Engine provider.

    Config:
        url:             OpenBao server URL (e.g. https://openbao.example.com:8200)
        token:           Authentication token
        mount_path:      Transit engine mount path (default: transit)
        namespace:       Optional namespace (enterprise / OpenBao namespaces)
        tls_skip_verify: Skip TLS certificate verification (default: False)
    """

    SIGNS_PSS = True
    SIGNS_ML_DSA = True
    NATIVE_CALLS = False  # requests, over sockets gevent patches
    PARALLEL_CALLS = REMOTE_CALLS
    COUNTS_REFUSALS = False

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self._url = config.get('url', '').rstrip('/')
        self._token = config.get('token', '')
        self._mount = config.get('mount_path', 'transit').strip('/')
        self._namespace = config.get('namespace', '')
        self._verify_tls = not config.get('tls_skip_verify', False)
        self._session: Optional[requests.Session] = None

        if not self._url:
            raise HsmConfigError('OpenBao URL is required')
        if not self._token:
            raise HsmConfigError('OpenBao token is required')

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _request(self, method: str, url: str, **kwargs):
        """One HTTP round trip, over within the time a call may take; HsmError when none came back."""
        try:
            return self._session.request(method, url, timeout=self.call_seconds, **kwargs)
        except requests.Timeout as e:
            raise HsmTimeout(f'No answer from OpenBao: {e}') from e
        except requests.ConnectionError as e:
            raise HsmConnectionError(f'Connection failed: {e}') from e

    @staticmethod
    def _refuse_unusable(resp) -> None:
        """HsmConnectionError for a sealed server or a failing proxy, HsmCredentialsRefused when the server
        says the token is not valid. A plain "permission denied" does not: a live token gets it too, on a
        path its policies leave out, `auth/token/lookup-self` included."""
        status = resp.status_code
        if status in (502, 503, 504):
            raise HsmConnectionError(f'OpenBao cannot answer (HTTP {status})')
        if status in (401, 403):
            try:
                errors = resp.json()['errors']
            except (ValueError, KeyError, TypeError):  # not OpenBao's own answer: a proxy's
                return
            if status == 401 or _DEAD_TOKEN.search(str(errors)):
                raise HsmCredentialsRefused(f'OpenBao refused the token (HTTP {status})')

    @staticmethod
    def _nothing_there(resp) -> bool:
        """Whether a 404 says that the mount holds nothing under this name: the server then lists no error. It
        names one when the path leads to no mount or namespace, and a proxy answers something else."""
        if resp.status_code != 404:
            return False
        try:
            return not resp.json().get('errors')
        except (ValueError, AttributeError):
            return False

    def _api(self, method: str, path: str, **kwargs) -> Dict[str, Any]:
        """Make an API call to OpenBao/Vault"""
        if not self._session:
            raise HsmConnectionError('Not connected')

        url = f'{self._url}/v1/{self._mount}/{path}'
        try:
            resp = self._request(method, url, **kwargs)
            if self._nothing_there(resp):
                return {}
            self._refuse_unusable(resp)
            resp.raise_for_status()
            if resp.status_code == 204:
                return {}
            return resp.json()
        except requests.HTTPError as e:
            body = ''
            try:
                body = e.response.json().get('errors', [e.response.text])
            except Exception:
                body = e.response.text
            raise HsmOperationError(f'API error ({e.response.status_code}): {body}')

    def _sys_api(self, method: str, path: str, **kwargs) -> Dict[str, Any]:
        """Make a sys API call (outside transit mount)"""
        if not self._session:
            raise HsmConnectionError('Not connected')

        url = f'{self._url}/v1/{path}'
        try:
            resp = self._request(method, url, **kwargs)
            self._refuse_unusable(resp)
            resp.raise_for_status()
            return resp.json() if resp.content else {}
        except requests.HTTPError as e:
            raise HsmOperationError(f'Sys API error: {e}')

    # ------------------------------------------------------------------
    # BaseHsmProvider implementation
    # ------------------------------------------------------------------

    def connect(self) -> bool:
        self._session = requests.Session()
        self._session.headers.update({
            'X-Vault-Token': self._token,
        })
        if self._namespace:
            self._session.headers['X-Vault-Namespace'] = self._namespace
        self._session.verify = self._verify_tls

        # Verify connection with health check
        try:
            resp = self._request('GET', f'{self._url}/v1/sys/health')
            if resp.status_code not in (200, 429, 472, 473, 501, 503):
                raise HsmConnectionError(f'Unexpected health status: {resp.status_code}')
            self._connected = True
            return True
        except HsmConnectionError:
            self._session = None
            raise

    def disconnect(self) -> None:
        if self._session:
            self._session.close()
            self._session = None
        self._connected = False

    def test_connection(self) -> Dict[str, Any]:
        try:
            self.connect()

            # Check health
            resp = self._request('GET', f'{self._url}/v1/sys/health')
            health = resp.json() if resp.content else {}

            # Check transit engine is mounted
            try:
                mounts = self._sys_api('GET', 'sys/mounts')
                mount_key = f'{self._mount}/'
                transit_mounted = mount_key in mounts.get('data', mounts)
            except HsmConnectionError:
                raise
            except Exception:
                transit_mounted = None  # the token may not read it: the listing below may tell

            # Try listing keys to verify transit access
            key_count = 0
            if transit_mounted is not False:
                try:
                    result = self._api('LIST', 'keys')
                    keys = result.get('data', {}).get('keys', [])
                    key_count = len(keys)
                    transit_mounted = transit_mounted or bool(keys) or None
                except HsmConnectionError:
                    raise
                except Exception:
                    pass

            server_info = {
                'server_type': 'OpenBao' if health.get('server_time_utc') else 'Vault/OpenBao',
                'version': health.get('version', 'unknown'),
                'sealed': health.get('sealed', False),
                'initialized': health.get('initialized', True),
                'transit_mounted': transit_mounted,
                'mount_path': self._mount,
                'key_count': key_count,
            }

            self.disconnect()

            if not transit_mounted:
                return {
                    'success': False,
                    'message': (f'Transit engine not mounted at {self._mount}/' if transit_mounted is False else
                                f'OpenBao answers, but this token may not see whether {self._mount}/ is mounted '
                                f'and holds keys: whether it may sign was not checked'),
                    'details': server_info,
                }

            return {
                'success': True,
                'message': f'Connected to OpenBao {server_info["version"]}, {key_count} key(s)',
                'details': server_info,
            }
        except HsmConnectionError as e:
            return {'success': False, 'message': str(e), 'details': {}, 'cause': e.cause}
        except Exception as e:
            return {'success': False, 'message': f'Unexpected error: {e}', 'details': {}}

    def list_keys(self) -> List[HsmKeyInfo]:
        result = self._api('LIST', 'keys')
        key_names = result.get('data', {}).get('keys', [])

        keys = []
        self.list_errors = []  # an unread key is not an absent key (sync_keys)
        for name in key_names:
            try:
                detail = self._api('GET', f'keys/{name}')
                data = detail.get('data', {})
                transit_type = data.get('type', 'unknown')
                if fips_hides_transit(transit_type):
                    continue
                algorithm = TRANSIT_TO_ALGORITHM.get(transit_type, transit_type)
                is_symmetric = transit_type in _SYMMETRIC_TRANSIT

                # Get public key for asymmetric keys
                public_pem = None
                if not is_symmetric and data.get('keys'):
                    latest_ver = str(data.get('latest_version', 1))
                    ver_data = data['keys'].get(latest_ver, {})
                    public_pem = _public_pem(transit_type, ver_data.get('public_key', None))

                keys.append(HsmKeyInfo(
                    key_identifier=name,
                    label=name,
                    algorithm=algorithm,
                    key_type='symmetric' if is_symmetric else 'asymmetric',
                    purpose='encryption' if is_symmetric else 'signing',
                    public_key_pem=public_pem,
                    is_extractable=data.get('exportable', False),
                    metadata={
                        'transit_type': transit_type,
                        'min_version': data.get('min_decryption_version', 1),
                        'latest_version': data.get('latest_version', 1),
                        'supports_signing': data.get('supports_signing', False),
                        'supports_derivation': data.get('supports_derivation', False),
                        'deletion_allowed': data.get('deletion_allowed', False),
                    }
                ))
            except HsmConnectionError:
                raise  # one dead connection, not one unreadable key each
            except Exception as e:
                logger.warning(f'Failed to read key {name}: {e}')
                self.list_errors.append(f'{name}: {e}')

        return keys

    def generate_key(
        self,
        label: str,
        algorithm: str,
        purpose: str = 'signing',
        extractable: bool = False
    ) -> HsmKeyInfo:
        self.refuse_unsupported_algorithm(algorithm)
        if algorithm not in ALGORITHM_TO_TRANSIT:
            raise HsmOperationError(
                f'Unsupported algorithm: {algorithm}. '
                f'Supported: {", ".join(ALGORITHM_TO_TRANSIT.keys())}'
            )

        transit_type, key_class = ALGORITHM_TO_TRANSIT[algorithm]

        # Transit answers success for a name it holds and keeps that key: never adopt it,
        # deleting this row later would destroy a key UCM did not create
        if self._api('GET', f'keys/{label}').get('data'):
            raise HsmKeyExistsError(f'Key already exists: {label}')

        payload = {
            'type': transit_type,
            'exportable': extractable,
            'allow_plaintext_backup': extractable,
        }

        self._api('POST', f'keys/{label}', json=payload)

        # Read back the created key
        detail = self._api('GET', f'keys/{label}')
        data = detail.get('data', {})

        public_pem = None
        if key_class == 'asymmetric' and data.get('keys'):
            latest_ver = str(data.get('latest_version', 1))
            ver_data = data['keys'].get(latest_ver, {})
            public_pem = _public_pem(transit_type, ver_data.get('public_key', None))

        return HsmKeyInfo(
            key_identifier=label,
            label=label,
            algorithm=algorithm,
            key_type=key_class,
            purpose=purpose,
            public_key_pem=public_pem,
            is_extractable=extractable,
            metadata={'transit_type': transit_type}
        )

    @classmethod
    def erases_too(cls, key_identifier, config, other_identifier, other_config):
        """Every version of the name goes. One server may answer at two addresses, with the same paths."""
        def path(identifier, target):
            namespace = str(target.get('namespace') or '').strip('/')
            mount = str(target.get('mount_path') or 'transit').strip('/')
            return '/'.join(part for part in ('' if namespace == 'root' else namespace, mount, identifier) if part)
        if path(key_identifier, config) != path(other_identifier, other_config):
            return False
        url, other = (str(target.get('url') or '').rstrip('/').lower() for target in (config, other_config))
        return True if url and url == other else None

    def delete_key(self, key_identifier: str) -> bool:
        # Transit requires deletion_allowed=true before deleting
        try:
            self._api('POST', f'keys/{key_identifier}/config', json={
                'deletion_allowed': True
            })
        except HsmOperationError:
            pass

        try:
            self._api('DELETE', f'keys/{key_identifier}')
            return True
        except HsmOperationError as e:
            raise HsmOperationError(f'Failed to delete key {key_identifier}: {e}')

    def get_public_key(self, key_identifier: str) -> str:
        detail = self._api('GET', f'keys/{key_identifier}')
        data = detail.get('data', {})

        if not data:
            raise HsmKeyNotFoundError(f'Key {key_identifier} not found')

        transit_type = data.get('type', '')
        if transit_type in _SYMMETRIC_TRANSIT:
            raise HsmSecretKey(f'Key {key_identifier} is symmetric, no public key')

        latest_ver = str(data.get('latest_version', 1))
        ver_data = data.get('keys', {}).get(latest_ver, {})
        pem = ver_data.get('public_key')

        if not pem:
            raise HsmNoPublicKey(f'No public key available for {key_identifier}')

        return _public_pem(transit_type, pem)

    def sign(
        self,
        key_identifier: str,
        data: bytes,
        algorithm: Optional[str] = None,
        hash_algorithm: Optional[str] = None,
        padding: Optional[str] = None
    ) -> bytes:
        # A named algorithm must be one Transit knows; the key type decides how it is asked
        if algorithm and algorithm not in ALGORITHM_TO_TRANSIT and algorithm not in TRANSIT_TO_ALGORITHM.values():
            raise HsmOperationError(f'Unsupported algorithm: {algorithm}')
        transit_type = ALGORITHM_TO_TRANSIT.get(algorithm, (None, None))[0] if algorithm else None
        if transit_type is None or transit_type in _SYMMETRIC_TRANSIT:
            detail = self._api('GET', f'keys/{key_identifier}')
            key_data = detail.get('data', {})
            if not key_data:
                raise HsmKeyNotFoundError(f'Key {key_identifier} not found')
            transit_type = key_data.get('type', '')
        ucm_alg = TRANSIT_TO_ALGORITHM.get(transit_type)
        # An unnamed type would be signed without hash_algorithm: refused, not guessed
        if ucm_alg is None or transit_type in _SYMMETRIC_TRANSIT:
            raise HsmOperationError(f'OpenBao key {key_identifier} of type {transit_type!r} cannot sign here')

        if transit_type in PURE_SIGNING_TRANSIT:
            if hash_algorithm or padding:
                raise HsmOperationError(f'{ucm_alg} signs the data itself: no digest or padding applies')
            payload = {'input': base64.b64encode(data).decode('ascii')}
            return self._signature(self._api('POST', f'sign/{key_identifier}', json=payload))

        hash_alg = SIGN_HASH_ALGORITHM.get(ucm_alg, 'sha2-256')
        sig_alg = SIGN_ALGORITHM.get(ucm_alg)

        # The digest the caller declares in the signature wins over the
        # key-size default: a certificate saying sha256WithRSA must have been
        # hashed with SHA-256, whatever the key size (self-review of #347)
        if hash_algorithm in TRANSIT_HASH:
            hash_alg = TRANSIT_HASH[hash_algorithm]

        payload = {
            'input': base64.b64encode(data).decode('ascii'),
        }
        if hash_alg:
            payload['hash_algorithm'] = hash_alg
        if padding == 'pss':
            # Transit's default salt is the largest that fits, not the digest length
            sig_alg = 'pss'
            payload['salt_length'] = 'hash'
        if sig_alg:
            payload['signature_algorithm'] = sig_alg

        return self._signature(self._api('POST', f'sign/{key_identifier}', json=payload))

    @staticmethod
    def _signature(result: Dict[str, Any]) -> bytes:
        signature_str = result.get('data', {}).get('signature', '')

        # Transit returns "vault:v1:<base64>" format
        if ':' in signature_str:
            sig_b64 = signature_str.rsplit(':', 1)[-1]
        else:
            sig_b64 = signature_str

        return base64.b64decode(sig_b64)
