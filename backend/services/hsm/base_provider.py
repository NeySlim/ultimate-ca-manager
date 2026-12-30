"""
Base HSM Provider - Abstract interface for all HSM providers
All provider implementations must inherit from this class.
"""

from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Any
from dataclasses import dataclass

from utils.encryption import SecretUnreadable


# Seconds a module may take to answer one call, unless the provider sets its own; making a key and
# listing them all get LONG_CALL times that
CALL_SECONDS = 15
CALL_SECONDS_MAX = 120
LONG_CALL = 4
# Calls made at once to a service reached over the network, which takes them side by side
REMOTE_CALLS = 64


def call_seconds(config) -> float:
    """The time limit *config* sets, or the default when it holds none that can be used."""
    try:
        seconds = float((config or {}).get('call_timeout') or CALL_SECONDS)
    except (TypeError, ValueError):
        return CALL_SECONDS
    return seconds if 1 <= seconds <= CALL_SECONDS_MAX else CALL_SECONDS


def call_seconds_error(config) -> Optional[str]:
    """Why the time limit in *config* is refused, or None; none at all, or blank, is the default."""
    value = (config or {}).get('call_timeout')
    if value in (None, ''):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 1 <= value <= CALL_SECONDS_MAX:
        return f'call_timeout must be a number of seconds from 1 to {CALL_SECONDS_MAX}'
    return None


@dataclass
class HsmKeyInfo:
    """Information about a key stored in HSM"""
    key_identifier: str
    label: str
    algorithm: str
    key_type: str  # asymmetric, symmetric
    purpose: str   # signing, encryption, wrapping, all
    public_key_pem: Optional[str] = None
    is_extractable: bool = False
    metadata: Optional[Dict[str, Any]] = None


class BaseHsmProvider(ABC):
    """
    Abstract base class for HSM providers.
    Implementations: PKCS11Provider, AzureKeyVaultProvider, GcpKmsProvider
    """

    # ECDSA output of sign(): DER for transit/KMS, fixed-width r||s for PKCS#11/JWA.
    ECDSA_SIGNATURE_FORMAT = 'der'

    # True when sign() honours padding='pss' (RSASSA-PSS, salt = digest length)
    SIGNS_PSS = False

    # True when the provider generates and signs with Brainpool curves (RFC 5639)
    SIGNS_BRAINPOOL = False

    # True when the provider generates and signs ML-DSA keys (FIPS 204)
    SIGNS_ML_DSA = False
    # Client library release that brings ML-DSA, for a type whose installed one lacks it
    ML_DSA_LIBRARY: Optional[str] = None

    # True when a call blocks its thread whatever gevent patched (a C library): it gets a native one
    NATIVE_CALLS = True
    call_seconds = CALL_SECONDS
    # Calls this provider takes at once
    PARALLEL_CALLS = 4
    # True when the module counts refused logins, and locks or erases itself after a few: its logins
    # then follow each other, across processes and nodes. Else only the first one of a process does
    COUNTS_REFUSALS = True
    # True when generate_key returns before the key can be used: finish_key then says when it can
    MAKES_KEYS_LATER = False
    # The identifiers UCM has a row for, given before list_keys to what cannot read every key in one call
    known_identifiers = frozenset()
    # True when hash_for_key asks the provider, over an open connection
    HASH_NEEDS_CONNECTION = False

    @property
    def lane_key(self):
        """What the calls that wait for each other share; None: this provider alone."""
        return None

    def refuse_unsupported_algorithm(self, algorithm: str) -> None:
        """Raise HsmOperationError for a Brainpool or ML-DSA label this provider cannot handle."""
        name = f"provider type '{getattr(type(self), 'PROVIDER_TYPE', None) or type(self).__name__}'"
        message = (brainpool_refusal(name, algorithm, self.SIGNS_BRAINPOOL)
                   or mldsa_refusal(name, algorithm, self.SIGNS_ML_DSA, self.ML_DSA_LIBRARY))
        if message:
            raise HsmOperationError(message)
    
    def __init__(self, config: Dict[str, Any]):
        """
        Initialize provider with configuration.
        
        Args:
            config: Provider-specific configuration dict
        """
        self.config = config
        self.call_seconds = call_seconds(config)
        self._connected = False
    
    @property
    def is_connected(self) -> bool:
        """Check if provider is connected"""
        return self._connected
    
    @abstractmethod
    def connect(self) -> bool:
        """
        Establish connection to HSM.
        
        Returns:
            True if connection successful
            
        Raises:
            HsmConnectionError: If connection fails
        """
        pass
    
    @abstractmethod
    def disconnect(self) -> None:
        """Close connection to HSM"""
        pass
    
    @abstractmethod
    def test_connection(self) -> Dict[str, Any]:
        """
        Test HSM connection and return status info.
        
        Returns:
            Dict with 'success', 'message', optional 'details' and, on failure, the 'cause'
            of the HsmError met
        """
        pass
    
    @abstractmethod
    def list_keys(self) -> List[HsmKeyInfo]:
        """
        List all keys in the HSM/token.
        
        Returns:
            List of HsmKeyInfo objects
        """
        pass
    
    @abstractmethod
    def generate_key(
        self,
        label: str,
        algorithm: str,
        purpose: str = 'signing',
        extractable: bool = False
    ) -> HsmKeyInfo:
        """
        Generate a new key in the HSM.
        
        Args:
            label: Human-readable key label
            algorithm: Key algorithm (RSA-2048, EC-P256, etc.)
            purpose: Key purpose (signing, encryption, wrapping, all)
            extractable: Whether key can be exported (default: False for security)
            
        Returns:
            HsmKeyInfo for the generated key
            
        Raises:
            HsmOperationError: If key generation fails
        """
        pass
    
    @abstractmethod
    def delete_key(self, key_identifier: str) -> bool:
        """
        Delete a key from the HSM.
        
        Args:
            key_identifier: HSM-internal key identifier
            
        Returns:
            True if deletion successful
            
        Raises:
            HsmOperationError: If deletion fails
        """
        pass
    
    @classmethod
    @abstractmethod
    def erases_too(cls, key_identifier: str, config: Dict[str, Any],
                   other_identifier: str, other_config: Dict[str, Any]) -> Optional[bool]:
        """
        Whether ``delete_key(key_identifier)`` destroys the key *other_identifier* names too, which a
        second provider of this type may hold: a service that deletes a name takes all its versions.
        None when the configurations do not tell. Of a CA's key, both stop the deletion.

        Args:
            config, other_config: ``HsmProvider.target()`` of each, secrets left out
        """
        pass

    @classmethod
    def names_several(cls, key_identifier: str) -> bool:
        """Whether *key_identifier* may stand for several keys, of which its row means one, which
        ``version_of`` finds."""
        return False

    def version_of(self, key_identifier: str, spki: Optional[bytes]) -> str:
        """The identifier of the one key a row means by *key_identifier*: the key whose public key is *spki*
        (DER), or when that is unknown the only one that can be used. HsmError when there is none, never another."""
        return key_identifier

    def version_among(self, key_identifier: str, spki: Optional[bytes], listed: List[HsmKeyInfo]):
        """As ``version_of``, the one of the keys just *listed*; None when it is not among them."""
        return None

    def finish_key(self, made: HsmKeyInfo) -> Optional[HsmKeyInfo]:
        """The key ``generate_key`` returned, once it can be used; None before that."""
        return made

    @abstractmethod
    def get_public_key(self, key_identifier: str) -> str:
        """
        Get public key in PEM format (for asymmetric keys).
        
        Args:
            key_identifier: HSM-internal key identifier
            
        Returns:
            Public key in PEM format
            
        Raises:
            HsmNoPublicKey: The module holds the key and gives no public half of it
            HsmKeyNotFoundError: It holds nothing under this identifier, no private key either
            HsmError: Anything else, which says nothing of the key
        """
        pass
    
    def hash_for_key(self, key_identifier: str, key_algorithm: Optional[str],
                     requested: str = 'sha256') -> str:
        """The digest this provider signs with for the key when *requested*
        is asked for. A provider that hashes with any digest returns the
        request; one that binds the digest to the key overrides this."""
        return requested

    @abstractmethod
    def sign(
        self,
        key_identifier: str,
        data: bytes,
        algorithm: Optional[str] = None,
        hash_algorithm: Optional[str] = None,
        padding: Optional[str] = None
    ) -> bytes:
        """
        Sign data using HSM key.
        
        Args:
            key_identifier: HSM-internal key identifier
            data: Data to sign (or hash of data)
            algorithm: Key algorithm (RSA-2048, EC-P384, ...)
            hash_algorithm: Digest to sign with ('sha256', 'sha384', 'sha512');
                it is what the signature's AlgorithmIdentifier will name, so
                a provider that can hash with it must
            padding: 'pss' for RSASSA-PSS with a salt as long as the digest
                (only passed to providers with SIGNS_PSS), else PKCS#1 v1.5
            
        Returns:
            Signature bytes
            
        Raises:
            HsmOperationError: If signing fails
        """
        pass
    
    def __enter__(self):
        """Context manager entry"""
        self.connect()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit"""
        self.disconnect()
        return False


class HsmError(Exception):
    """Base exception for HSM operations"""
    # What went wrong, as the API names it; the text is for people
    cause = 'operation_failed'


class HsmConnectionError(HsmError):
    """HSM connection failed"""
    cause = 'unreachable'


class HsmCredentialsRefused(HsmConnectionError):
    """The module refused the PIN, password or token: never tried again on UCM's own initiative"""
    cause = 'credentials_refused'


class HsmSuspended(HsmCredentialsRefused):
    """Not asked again after such a refusal"""
    cause = 'suspended'


class HsmTimeout(HsmConnectionError):
    """The module did not answer in the time a call may take"""
    cause = 'timeout'
    unread = False  # True: it was at work, not at the login, and may finish after all


class HsmKeyUnsettled(HsmTimeout):
    """No answer in time while the module was making a key: it may hold that key"""
    told_as = 'key_unsettled'


class HsmBusy(HsmConnectionError):
    """Another call holds the module; this one never reached it"""
    cause = 'busy'


class HsmOverQuota(HsmBusy):
    """The service takes no more requests for now"""
    told_as = 'over_quota'


BRAINPOOL_ALGORITHMS = ('EC-BP256', 'EC-BP384', 'EC-BP512')


def brainpool_refusal(provider: str, algorithm: Optional[str], supported: bool = False) -> Optional[str]:
    """Why *provider* cannot take the Brainpool *algorithm*, or None."""
    if supported or algorithm not in BRAINPOOL_ALGORITHMS:
        return None
    return (f"Brainpool key {algorithm} is not supported by {provider}: "
            f"only PKCS#11 HSMs of provider type 'pkcs11' generate and sign with Brainpool curves")


def mldsa_refusal(provider: str, algorithm: Optional[str], supported: bool = False,
                  library: Optional[str] = None) -> Optional[str]:
    """Why *provider* cannot take the ML-DSA *algorithm*, or None; *library* names the
    client release a type that holds ML-DSA needs when the installed one lacks it."""
    from utils.key_algorithms import post_quantum_info
    info = post_quantum_info(algorithm) if algorithm else None
    if supported or info is None or info.family != 'ML-DSA':
        return None
    if library:
        return f"ML-DSA keys are not available with {provider}: {algorithm} needs {library} or later"
    return (f"ML-DSA keys are not available with {provider}: {algorithm} needs a "
            f"PKCS#11 3.2 token, OpenBao Transit or Google Cloud KMS")


class HsmOperationError(HsmError):
    """HSM operation failed"""
    pass


class HsmKeyExistsError(HsmOperationError):
    """The name asked for a new key is already taken in the HSM"""
    pass


class HsmKeyNotFoundError(HsmError):
    """HSM key not found"""
    cause = 'key_missing'


class HsmKeyToBeDestroyed(HsmKeyNotFoundError):
    """No longer usable, and destroyed soon: the service can still restore it"""
    told_as = 'key_to_be_destroyed'


class HsmKeyNeverMade(HsmKeyNotFoundError):
    """The service failed to make or to import it"""
    told_as = 'key_never_made'


class HsmNoPublicKey(HsmOperationError):
    """The module holds the key and has no public half of it to give"""
    cause = 'public_key_missing'


class HsmSecretKey(HsmNoPublicKey):
    """The module answers that the key is symmetric: it has no public half, and is the key of no authority"""
    cause = 'symmetric_key'


class HsmKeyDisabled(HsmOperationError):
    """The service keeps the key, disabled: it does not even give its public half"""
    cause = 'key_disabled'


class HsmKeyNotReady(HsmOperationError):
    """The service is still making or importing the key"""
    cause = 'key_not_ready'


class HsmNewKeyLeft(HsmOperationError):
    """The service made the key asked for and UCM could not read it: it has no row, and its name is taken"""
    cause = 'key_unread'

    def __init__(self, message, why=''):
        super().__init__(message)
        self.why = why


class HsmNewKeyUnsure(HsmNewKeyLeft):
    """The service failed as it was asked for a key: it may have made it"""
    told_as = 'new_key_unsure'


class HsmNewKeyNotReady(HsmNewKeyLeft):
    """The service is still making it"""
    cause = 'key_not_ready'
    told_as = 'new_key_not_ready'


class HsmProviderGone(HsmOperationError):
    """The provider was deleted while it made a key: nothing of UCM leads to that key any more"""
    cause = 'provider_deleted'

    def __init__(self, message, label=''):
        super().__init__(message)
        self.label = label


class HsmKeyAmbiguous(HsmOperationError):
    """The name stands for several keys, and nothing tells which one is meant"""
    cause = 'key_ambiguous'


class HsmSignsOtherwise(HsmOperationError):
    """The key is bound to another digest or padding than the one asked for"""
    cause = 'signs_otherwise'

    def __init__(self, signs):
        super().__init__(f'The key signs only with {signs}')
        self.signs = signs


class HsmWrongKey(HsmOperationError):
    """What the module signed does not verify with the public key it signs for"""
    cause = 'wrong_key'


class HsmConfigError(HsmError):
    """HSM configuration invalid"""
    cause = 'configuration'


class HsmSecretUnreadable(HsmConfigError, SecretUnreadable):
    """A provider secret this node's database key does not open; the message names it."""
