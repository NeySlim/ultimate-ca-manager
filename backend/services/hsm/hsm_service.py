"""
HSM Service - Main service layer for HSM operations
Factory pattern for provider instantiation and database operations.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Dict, List, Optional, Any, Type
from datetime import datetime
from pathlib import Path
import hashlib
import json
import logging
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding as asym_padding, rsa
from sqlalchemy import or_, update

import fips_mode
from config.settings import Config
from models import db
from models.hsm import HsmProvider, HsmKey
from services import compliance_signer
from services.hsm.ecdsa_signature import coordinate_bytes, ecdsa_to_der
from services.hsm import key_binding, provider_guard
from services.hsm.base_provider import (
    BaseHsmProvider, HsmKeyInfo, brainpool_refusal, call_seconds_error, mldsa_refusal,
    HsmBusy, HsmConfigError, HsmConnectionError, HsmCredentialsRefused, HsmError, HsmKeyNeverMade, HsmKeyUnsettled,
    HsmNewKeyLeft, HsmNewKeyNotReady, HsmNoPublicKey, HsmOperationError, HsmSecretKey, HsmSecretUnreadable, HsmSuspended,
    HsmProviderGone, HsmTimeout, HsmWrongKey, LONG_CALL
)
from utils import key_algorithms
from utils.datetime_utils import utc_now
from utils.db_transaction import release_connection
from utils.encryption import SecretUnreadable
from utils.ha import SOFTHSM_LOCAL, ha_enabled, refuse_softhsm_in_ha
from utils.process_lock import LockBusyError, process_lock
from utils import hsm_check, pkcs11_config

logger = logging.getLogger(__name__)

# Set while an authority's own key wrapper signs: any other caller is refused a key an authority holds
_AUTHORITY_SIGNING = ContextVar('hsm_authority_signing', default=False)


@contextmanager
def authority_signing():
    token = _AUTHORITY_SIGNING.set(True)
    try:
        yield
    finally:
        _AUTHORITY_SIGNING.reset(token)

# Seconds a key generation waits for another on the same provider (RSA-4096 on a device is slow)
GENERATE_LOCK_TIMEOUT = 60
# Seconds between two looks at a key its service is making
READY_POLL = 1



_DIGESTS = {'sha256': hashes.SHA256, 'sha384': hashes.SHA384, 'sha512': hashes.SHA512}


def _verifies(public, signature: bytes, data: bytes, digest: Optional[str], pss: bool) -> bool:
    """Whether *signature* over *data* is *public*'s; *digest* None: with any digest or RSA padding a
    provider chooses on its own, as the caller declared none."""
    if isinstance(public, (rsa.RSAPublicKey, ec.EllipticCurvePublicKey)):
        attempts = []
        for name in ([digest] if digest else _DIGESTS):
            algorithm = _DIGESTS[name]()
            if isinstance(public, ec.EllipticCurvePublicKey):
                attempts.append((ec.ECDSA(algorithm),))
            elif pss:  # the salt the certificate announces, as long as the digest
                attempts.append((asym_padding.PSS(asym_padding.MGF1(algorithm), algorithm.digest_size), algorithm))
            else:
                attempts.append((asym_padding.PKCS1v15(), algorithm))
                if not digest:
                    attempts.append((asym_padding.PSS(asym_padding.MGF1(algorithm), asym_padding.PSS.AUTO), algorithm))
    else:
        attempts = [()]  # ML-DSA signs the data itself
    for parameters in attempts:
        try:
            public.verify(signature, data, *parameters)
            return True
        except InvalidSignature:
            continue
    return False


def _spki_fingerprint(pem) -> Optional[bytes]:
    der = key_binding.spki_of_pem(pem)
    return hashlib.sha256(der).digest() if der else None


def _spki_from_pkcs1_pem(pem):
    """SubjectPublicKeyInfo PEM for a cached PKCS#11 RSA key that earlier
    versions stored as PKCS#1 under a "PUBLIC KEY" label; None if it loads."""
    import base64
    from cryptography.hazmat.primitives import serialization
    try:
        serialization.load_pem_public_key(pem.encode())
        return None
    except ValueError:
        pass
    try:
        body = ''.join(line for line in pem.strip().splitlines() if not line.startswith('-----'))
        public_key = serialization.load_der_public_key(base64.b64decode(body))
    except (ValueError, TypeError):
        return None
    return public_key.public_bytes(serialization.Encoding.PEM,
                                   serialization.PublicFormat.SubjectPublicKeyInfo).decode()

class HsmService:
    """
    HSM Service - manages providers and keys
    Uses factory pattern to instantiate appropriate provider based on type.
    """
    
    # Registry of provider implementations
    _provider_registry: Dict[str, Type[BaseHsmProvider]] = {}
    
    @classmethod
    def register_provider(cls, provider_type: str, provider_class: Type[BaseHsmProvider]) -> None:
        """
        Register a provider implementation.
        
        Args:
            provider_type: Provider type string (pkcs11, azure-keyvault, etc.)
            provider_class: Provider class implementing BaseHsmProvider
        """
        cls._provider_registry[provider_type] = provider_class
        provider_class.PROVIDER_TYPE = provider_type
        logger.info(f"Registered HSM provider: {provider_type}")
    
    @classmethod
    def signs_pss(cls, provider_type: str) -> bool:
        """Whether keys of this provider type can sign RSASSA-PSS."""
        provider_class = cls._provider_registry.get(provider_type)
        return bool(provider_class and provider_class.SIGNS_PSS)

    @classmethod
    def brainpool_refusal(cls, provider_type: str, algorithm: Optional[str]) -> Optional[str]:
        """Why this provider type cannot hold a Brainpool *algorithm* key, or None."""
        provider_class = cls._provider_registry.get(provider_type)
        supported = bool(provider_class and provider_class.SIGNS_BRAINPOOL)
        return brainpool_refusal(f"provider type '{provider_type}'", algorithm, supported)

    @classmethod
    def mldsa_refusal(cls, provider_type: str, algorithm: Optional[str]) -> Optional[str]:
        """Why this provider type cannot hold an ML-DSA *algorithm* key, or None."""
        provider_class = cls._provider_registry.get(provider_type)
        supported = bool(provider_class and provider_class.SIGNS_ML_DSA)
        library = getattr(provider_class, 'ML_DSA_LIBRARY', None)
        return mldsa_refusal(f"provider type '{provider_type}'", algorithm, supported, library)

    @staticmethod
    def refuse_in_fips_mode(algorithm: Optional[str]) -> None:
        """The HSM signs, not the loaded module: FIPS mode takes only what every module
        approves (RSA, NIST curves), whatever the loaded one approves on top."""
        registered = key_algorithms.get(algorithm) if algorithm else None
        if registered is not None and not registered.fips_static:
            fips_mode.refuse(f'{registered.display} keys')

    @staticmethod
    def eddsa_refusal(algorithm: Optional[str]) -> Optional[str]:
        """Why an EdDSA *algorithm* key is not used on any HSM, or None: no provider wrapper signs with one."""
        alg = key_algorithms.get(algorithm) if algorithm else None
        if alg is not None and alg.family in ('ED25519', 'ED448'):
            return f'{alg.display} keys are not supported on an HSM: an EdDSA CA key is a software key'
        return None

    @classmethod
    def algorithm_refusal(cls, provider_type: str, algorithm: Optional[str]) -> Optional[str]:
        """Why this provider type cannot hold an *algorithm* key (EdDSA, Brainpool, ML-DSA), or None."""
        return (cls.eddsa_refusal(algorithm) or cls.brainpool_refusal(provider_type, algorithm)
                or cls.mldsa_refusal(provider_type, algorithm))

    @classmethod
    def get_available_providers(cls) -> List[str]:
        """Get list of available (registered) provider types"""
        return list(cls._provider_registry.keys())
    
    @classmethod
    def _get_provider_instance(cls, provider: HsmProvider) -> BaseHsmProvider:
        """
        Get provider instance for a given HsmProvider model.
        
        Args:
            provider: HsmProvider model instance
            
        Returns:
            Configured provider instance
            
        Raises:
            HsmConfigError: If provider type not registered
        """
        if provider.type not in cls._provider_registry:
            available = ', '.join(cls._provider_registry.keys()) or 'none'
            raise HsmConfigError(
                f"Provider type '{provider.type}' not available. "
                f"Available types: {available}"
            )
        
        provider_class = cls._provider_registry[provider.type]
        try:
            config = provider.connection_config()
        except SecretUnreadable as e:
            raise HsmSecretUnreadable(str(e)) from e
        return provider_class(config)
    
    # =========================================================================
    # Provider CRUD
    # =========================================================================
    
    @staticmethod
    def list_providers() -> List[Dict]:
        """List all HSM providers"""
        providers = HsmProvider.query.order_by(HsmProvider.name).all()
        return [p.to_dict() for p in providers]
    
    @staticmethod
    def get_provider(provider_id: int) -> Optional[HsmProvider]:
        """Get provider by ID"""
        return db.session.get(HsmProvider, provider_id)
    
    @staticmethod
    def get_provider_by_name(name: str) -> Optional[HsmProvider]:
        """Get provider by name"""
        return HsmProvider.query.filter_by(name=name).first()
    
    @staticmethod
    def create_provider(
        name: str,
        provider_type: str,
        config: Dict[str, Any],
        created_by: Optional[int] = None,
        certification: Optional[str] = None
    ) -> HsmProvider:
        """
        Create a new HSM provider.
        
        Args:
            name: Unique provider name
            provider_type: Provider type (pkcs11, azure-keyvault, etc.)
            config: Provider configuration dict
            created_by: User ID who created the provider
            certification: Certification the operator declares (not verified)
            
        Returns:
            Created HsmProvider instance
            
        Raises:
            ValueError: If validation fails
        """
        # Validate type
        if provider_type not in HsmProvider.VALID_TYPES:
            raise ValueError(f"Invalid provider type: {provider_type}")
        if error := call_seconds_error(config):
            raise ValueError(error)
        
        certification, error = compliance_signer.normalize_certification(certification)
        if error:
            raise ValueError(error)
        if compliance_signer.softhsm_config(provider_type, config, name):
            fips_mode.refuse_softhsm()
            refuse_softhsm_in_ha()

        # Check name uniqueness
        if HsmProvider.query.filter_by(name=name).first():
            raise ValueError(f"Provider with name '{name}' already exists")
        
        # Create provider
        provider = HsmProvider(
            name=name,
            type=provider_type,
            config='{}',
            status='unknown',
            certification=certification,
            created_by=created_by
        )
        provider.set_config(config or {})
        
        db.session.add(provider)
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/hsm/hsm_service.py:133: {_commit_err}", exc_info=True)
            raise
        
        logger.info(f"Created HSM provider: {name} ({provider_type})")
        return provider
    
    @staticmethod
    def update_provider(
        provider_id: int,
        name: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
        certification: Optional[str] = None
    ) -> HsmProvider:
        """
        Update an existing provider. *certification*: None keeps it, blank clears it.
        
        Args:
            provider_id: Provider ID
            name: New name (optional)
            config: New configuration (optional)
            
        Returns:
            Updated HsmProvider instance
            
        Raises:
            ValueError: If provider not found or validation fails
        """
        provider = db.session.get(HsmProvider, provider_id)
        if not provider:
            raise ValueError(f"Provider not found: {provider_id}")

        certification_given = certification is not None
        if certification_given:
            certification, error = compliance_signer.normalize_certification(certification)
            if error:
                raise ValueError(error)
        # Turning a provider into SoftHSM is creating one; editing an existing one is not
        if not compliance_signer.softhsm_provider(provider) and compliance_signer.softhsm_config(
                provider.type, provider.get_config() if config is None else config, name or provider.name):
            fips_mode.refuse_softhsm()
            refuse_softhsm_in_ha()

        if name:
            # Check name uniqueness
            existing = HsmProvider.query.filter_by(name=name).first()
            if existing and existing.id != provider_id:
                raise ValueError(f"Provider with name '{name}' already exists")
            provider.name = name
        
        if config is not None:
            if error := call_seconds_error(config):
                raise ValueError(error)
            before = provider.credentials()
            # The form never carries the PIN kept when a new SoftHSM token took over.
            previous_pin = provider.editable_config().get('previous_user_pin')
            if previous_pin and 'previous_user_pin' not in config:
                config = {**config, 'previous_user_pin': previous_pin}
            # set_config encrypts sensitive fields and drops mask sentinels
            # ('***'/'********') so an operator updating non-secret fields
            # via the UI doesn't wipe stored credentials.
            provider.set_config(config)
            # Reset status when config changes; the module read last may not be this one
            provider.module_info = None
            # The same PIN for the same token was refused already: it stays suspended
            if not provider.suspended or provider.credentials() != before:
                provider.forget_failure()
        
        if certification_given:
            provider.certification = certification

        provider.updated_at = utc_now()
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/hsm/hsm_service.py:176: {_commit_err}", exc_info=True)
            raise
        
        logger.info(f"Updated HSM provider: {provider.name}")
        return provider
    
    @staticmethod
    def delete_provider(provider_id: int) -> bool:
        """
        Delete a provider and all its keys.
        
        Args:
            provider_id: Provider ID
            
        Returns:
            True if deleted
            
        Raises:
            ValueError: If provider not found
        """
        provider = db.session.get(HsmProvider, provider_id)
        if not provider:
            raise ValueError(f"Provider not found: {provider_id}")
        
        name = provider.name
        db.session.delete(provider)
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/hsm/hsm_service.py:201: {_commit_err}", exc_info=True)
            raise
        
        provider_guard.forget(provider_id)
        logger.info(f"Deleted HSM provider: {name}")
        return True
    
    @classmethod
    def test_provider(cls, provider_id: int, retry: bool = False) -> Dict[str, Any]:
        """
        Test connection to an HSM provider.
        
        Args:
            provider_id: Provider ID
            retry: Make one attempt on a suspended provider, which a plain test leaves alone
            
        Returns:
            Dict with 'success', 'message', 'details', and on failure the 'reason'
        """
        provider = db.session.get(HsmProvider, provider_id)
        if not provider:
            raise ValueError(f"Provider not found: {provider_id}")
        
        try:
            hsm = cls._get_provider_instance(provider)
            result = provider_guard.run(
                provider, hsm, lambda opened: opened.test_connection(), manual=True, own_login=True,
                retry_of=provider_guard.suspension(provider) if retry else None)
            
            # Update provider status
            provider.status = 'connected' if result.get('success') else 'error'
            provider.last_tested_at = utc_now()
            provider.error_message = None if result.get('success') else result.get('message')
            if result.get('success'):
                provider.module_info = json.dumps(result['module']) if result.get('module') else None
            db.session.commit()
            
            return result
            
        except HsmError as e:
            if not isinstance(e, (HsmSuspended, HsmBusy)):  # nothing was tested
                provider.status = 'error'
                provider.last_tested_at = utc_now()
                provider.error_message = str(e)
            db.session.commit()
            
            # The route names an unreadable secret as such; the message names which one
            unreadable = isinstance(e, SecretUnreadable)
            return {
                'success': False,
                'message': (provider_guard.sentence(e) if isinstance(e, HsmCredentialsRefused)
                            else str(e)),
                **({'reason': 'secret_unreadable'} if unreadable else
                   {'reason': e.cause} if isinstance(e, HsmConnectionError) else {}),
            }
        except Exception as e:
            provider.status = 'error'
            provider.last_tested_at = utc_now()
            provider.error_message = f"Unexpected error: {str(e)}"
            db.session.commit()
            
            logger.exception(f"HSM test failed for provider {provider.name}")
            return {
                'success': False,
                'message': f"Unexpected error: {str(e)}"
            }
    
    # =========================================================================
    # Key CRUD
    # =========================================================================
    
    @staticmethod
    def list_keys(provider_id: Optional[int] = None) -> List[Dict]:
        """
        List HSM keys, optionally filtered by provider.
        
        Args:
            provider_id: Filter by provider (optional)
            
        Returns:
            List of key dicts
        """
        query = HsmKey.query
        if provider_id:
            query = query.filter_by(provider_id=provider_id)
        
        keys = query.order_by(HsmKey.label).all()
        return [k.to_dict() for k in keys]
    
    @staticmethod
    def get_key(key_id: int) -> Optional[HsmKey]:
        """Get key by ID"""
        return db.session.get(HsmKey, key_id)
    
    @classmethod
    def generate_key(
        cls,
        provider_id: int,
        label: str,
        algorithm: str,
        purpose: str = 'signing',
        extractable: bool = False,
        keep_transaction: bool = False,
    ) -> HsmKey:
        """
        Generate a new key in the HSM. *keep_transaction*: its row is the caller's to commit, and the
        caller drops the key (``drop_unrecorded_key``) when it does not.
        
        Args:
            provider_id: Provider ID
            label: Human-readable key label
            algorithm: Key algorithm (RSA-2048, EC-P256, etc.)
            purpose: Key purpose
            extractable: Whether key can be exported
            
        Returns:
            Created HsmKey instance
        """
        provider = db.session.get(HsmProvider, provider_id)
        if not provider:
            raise ValueError(f"Provider not found: {provider_id}")
        if compliance_signer.softhsm_provider(provider):
            refuse_softhsm_in_ha()
        
        # Validate algorithm
        if algorithm not in HsmKey.VALID_ALGORITHMS:
            raise ValueError(f"Invalid algorithm: {algorithm}")
        refusal = cls.algorithm_refusal(provider.type, algorithm)
        if refusal:
            raise HsmOperationError(refusal)
        registered = key_algorithms.get(algorithm)
        if registered is None and key_algorithms.is_post_quantum(algorithm):
            raise ValueError(f'{algorithm} keys are not available on this build: '
                             'they need OpenSSL 3.5 or later')
        cls.refuse_in_fips_mode(algorithm)
        
        # Validate purpose
        if purpose not in HsmKey.VALID_PURPOSES:
            raise ValueError(f"Invalid purpose: {purpose}")
        
        later, name, born = cls.makes_keys_later(provider), provider.name, provider.created_at
        try:
            # A request queued behind another must not hold a database connection while it waits
            if not keep_transaction:
                db.session.commit()
            # Providers check a name, then create it: one generation at a time per provider,
            # or two requests both find the name free (one instance; Key Vault cannot do better)
            with process_lock(Path(Config.DATA_DIR) / f'.ucm_hsm_generate_{provider_id}.lock',
                              timeout=GENERATE_LOCK_TIMEOUT, purpose='generating an HSM key',
                              subject='HSM key generation'):
                key_info = cls._with_provider(provider, lambda hsm: hsm.generate_key(
                    label=label,
                    algorithm=algorithm,
                    purpose=purpose,
                    extractable=extractable
                ), long=True)
                if not later:
                    key = cls._record_new_key(provider, key_info, keep_transaction)
            if later:
                def still_there(lock=False):
                    return cls._still_there(provider_id, name, born, key_info, lock)
                key_info = cls._finished(still_there, key_info)
                key = cls._record_new_key(still_there(lock=True), key_info, keep_transaction)

            logger.info(f"Generated HSM key: {label} ({algorithm}) in {name}")
            return key

        except HsmTimeout as e:
            if e.unread:
                raise provider_guard.noted(HsmKeyUnsettled(str(e)), name) from e
            raise
        except (HsmError, LockBusyError):
            raise
        except Exception as e:
            logger.exception(f"Failed to generate HSM key: {label}")
            raise HsmOperationError(f"Failed to generate key: {str(e)}")
    
    @classmethod
    def makes_keys_later(cls, provider: HsmProvider) -> bool:
        """Whether a new key of *provider* is waited for: never under a lock, nor in a transaction that wrote."""
        return bool(getattr(cls._provider_registry.get(provider.type), 'MAKES_KEYS_LATER', False))

    @classmethod
    def _still_there(cls, provider_id, name, born, key_info, lock=False) -> HsmProvider:
        """The provider as it is now, when it is still the one that was asked for *key_info*, else HsmProviderGone.
        *lock*: it stays until the commit."""
        db.session.rollback()
        db.session.expire_all()  # a connection given back meanwhile expired nothing
        provider = cls._lock_provider(provider_id) if lock else db.session.get(HsmProvider, provider_id)
        if provider is not None and provider.created_at == born:
            return provider
        gone = HsmProviderGone(f'HSM provider {name} was deleted while it made {key_info.key_identifier}', key_info.label)
        cls.tell_of_a_key_left(key_info, gone)
        raise provider_guard.noted(gone, name)

    @staticmethod
    def tell_of_a_key_left(key, error, key_id=None) -> None:
        """In the audit log: *key*, new and not kept, is still in its module. Never raises."""
        try:
            from services.audit_service import AuditService
            db.session.rollback()
            AuditService.log_action(
                action='hsm_key_deleted', resource_type='hsm_key', resource_id=key_id, resource_name=key.label,
                details=f'The new HSM key {key.label} ({key.key_identifier}) was not kept and could not be deleted: '
                        f'{error}', success=False)
        except Exception:
            logger.exception("HSM key %s left in its module: not told in the audit log", key.key_identifier)

    @classmethod
    def _finished(cls, still_there, key_info) -> HsmKeyInfo:
        """*key_info* once its service has made the key. Between two looks no database connection, no lock and no
        place among the calls to the provider is kept. HsmNewKeyLeft when it cannot be told: the key is there."""
        provider = still_there()
        name, deadline = provider.name, time.monotonic() + provider.call_seconds * (LONG_CALL - 1)
        while True:
            try:
                made = cls._with_provider(provider, lambda hsm: hsm.finish_key(key_info))
                error = HsmNewKeyNotReady(f'{key_info.key_identifier} is still being made')
            except HsmKeyNeverMade:
                raise
            except HsmError as e:
                made, right = None, getattr(e, 'permission', None)
                error = HsmNewKeyLeft(f'{key_info.key_identifier} was made and not read: {e}',
                                      f': the account lacks the permission {right}' if right else '')
                if not isinstance(e, HsmBusy):
                    still_there()
                    raise provider_guard.noted(error, name) from e
            if made is not None:
                return made
            provider = still_there()
            if time.monotonic() >= deadline:
                raise provider_guard.noted(error, name)
            release_connection()
            time.sleep(READY_POLL)

    @classmethod
    def _record_new_key(cls, provider, key_info, keep_transaction=False) -> HsmKey:
        key = HsmKey(
            provider_id=provider.id,
            key_identifier=key_info.key_identifier,
            label=key_info.label,
            algorithm=key_info.algorithm,
            key_type=key_info.key_type,
            purpose=key_info.purpose,
            public_key_pem=key_info.public_key_pem,
            is_extractable=key_info.is_extractable,
            extra_data=json.dumps(key_info.metadata) if key_info.metadata else None
        )
        try:
            if key_info.public_key_pem:  # a key pair UCM generated (BR 6.1.1.3)
                from cryptography.hazmat.primitives.serialization import load_pem_public_key
                from models.generated_key import remember_generated_key
                remember_generated_key(load_pem_public_key(key_info.public_key_pem.encode()))
            db.session.add(key)
            db.session.flush() if keep_transaction else db.session.commit()
        except Exception:
            cls.drop_unrecorded_key(provider, key_info)
            raise
        return key

    @classmethod
    def drop_unrecorded_key(cls, provider, key_info) -> None:
        """A key whose row could not be stored leaves the HSM, unless a row of its provider holds its name or
        the deletion could take the key of an authority: a name stands for more than the key just made."""
        try:
            db.session.rollback()
            with key_binding.erasing():
                held = HsmKey.query.filter(
                    HsmKey.provider_id == provider.id,
                    or_(HsmKey.key_identifier == key_info.key_identifier, HsmKey.label == key_info.label),
                ).first()
                if (held or any(key_binding.erased_with(provider, key_info.key_identifier))
                        or key_binding.holder_of_public_key(key_binding.spki_of_pem(key_info.public_key_pem))):
                    logger.warning("HSM key %s has no row of its own, kept: another row holds its name",
                                   key_info.key_identifier)
                    return
                cls._with_provider(provider, lambda hsm: hsm.delete_key(key_info.key_identifier))
        except Exception as e:
            logger.warning("HSM key %s was not recorded and could not be deleted",
                           key_info.key_identifier, exc_info=True)
            cls.tell_of_a_key_left(key_info, e if provider is not None else 'its provider was deleted')

    @classmethod
    def delete_key(cls, key_id: int) -> bool:
        """
        Delete a key from the HSM and database. The key of an authority is never deleted, whichever row
        names it (HsmKeyBound), nor is one taken by an authority meanwhile.
        
        Args:
            key_id: Key ID
            
        Returns:
            True if deleted
        """
        db.session.commit()  # neither a connection nor a write is held while it waits
        with key_binding.erasing():
            return cls._erase_key(key_id)

    @classmethod
    def _erase_key(cls, key_id: int) -> bool:
        key = db.session.get(HsmKey, key_id)
        if not key:
            raise ValueError(f"Key not found: {key_id}")
        
        provider = key.provider
        label = key.label
        
        try:
            # Delete from HSM
            identifier = cls._identified(key)
            if key_binding.refuse_erasure(key):
                cls._with_provider(provider, lambda hsm: hsm.delete_key(identifier(hsm)))
            
            # Delete from database
            db.session.delete(key)
            db.session.commit()
            cls.forget_signing_hash(key_id)
            
            logger.info(f"Deleted HSM key: {label} from {provider.name}")
            return True
            
        except (HsmError, key_binding.HsmKeyBound):
            raise
        except Exception as e:
            logger.exception(f"Failed to delete HSM key: {label}")
            raise HsmOperationError(f"Failed to delete key: {str(e)}")
    
    @classmethod
    def get_public_key(cls, key_id: int) -> str:
        """
        Get public key in PEM format.
        
        Args:
            key_id: Key ID
            
        Returns:
            Public key PEM string
        """
        key = db.session.get(HsmKey, key_id)
        if not key:
            raise ValueError(f"Key not found: {key_id}")
        
        # Return cached public key if available
        if key.public_key_pem:
            repaired = _spki_from_pkcs1_pem(key.public_key_pem)
            if repaired:
                key.public_key_pem = repaired
                db.session.flush()
            return key.public_key_pem
        
        # Fetch from HSM
        provider = key.provider
        try:
            identifier = cls._identified(key)
            pem = cls._with_provider(provider, lambda hsm: hsm.get_public_key(identifier(hsm)))
            
            # Cache it. Flushed, not committed: the lookup runs inside the
            # caller's transaction (issuance, import) and a commit here would
            # persist that caller's half-done work (self-review of #347)
            key.public_key_pem = pem
            db.session.flush()
            
            return pem
            
        except HsmError:
            raise
        except Exception as e:
            logger.exception(f"Failed to get public key: {key.label}")
            raise HsmOperationError(f"Failed to get public key: {str(e)}")
    
    @classmethod
    def read_public_key(cls, key: HsmKey) -> Optional[str]:
        """The PEM the module gives for *key* now, None when it holds the key and answers that it has no
        public half to give. HsmSecretKey when it is symmetric; anything else is the usual HsmError; nothing is
        stored."""
        identifier = cls._identified(key)
        try:
            return cls._with_provider(key.provider, lambda hsm: hsm.get_public_key(identifier(hsm)))
        except HsmSecretKey:
            raise
        except HsmNoPublicKey as e:
            logger.info("HSM key %s: the module gives no public key: %s", key.id, e)
            return None
        except HsmError:
            raise
        except Exception as e:
            logger.exception(f"Failed to get public key: {key.label}")
            raise HsmOperationError(f"Failed to get public key: {str(e)}")

    _signing_hash_cache: dict = {}

    @classmethod
    def forget_signing_hash(cls, key_id: int) -> None:
        """Drop the cached digest of a deleted key: SQLite may reuse its id."""
        for cache_key in [k for k in cls._signing_hash_cache if k[0] == key_id]:
            del cls._signing_hash_cache[cache_key]

    @classmethod
    def signing_hash(cls, key_id: int, key_algorithm: Optional[str], requested: str = 'sha256') -> str:
        """The digest the key's provider signs with when *requested* is asked
        for. Providers that hash with any digest return the request; those
        that bind the digest to the key (curve-matched ECDSA, a KMS key
        version) return that one. Cached per key material and request."""
        key = db.session.get(HsmKey, key_id)
        if not key:
            raise ValueError(f"Key not found: {key_id}")
        # Read the shared row even if this session still holds an older ORM instance.
        row = db.session.execute(db.select(HsmKey.public_key_pem).where(HsmKey.id == key_id)).one_or_none()
        if row is None:
            raise ValueError(f"Key not found: {key_id}")
        fingerprint = _spki_fingerprint(row.public_key_pem)
        cache_key = (key_id, fingerprint, requested)
        # No SPKI, no cache: the row has no version to bind to; wrappers load the SPKI first, so one round trip.
        if fingerprint and cache_key in cls._signing_hash_cache:
            return cls._signing_hash_cache[cache_key]
        told_by_service = False
        try:
            hsm = cls._get_provider_instance(key.provider)
            arguments = key_algorithm or key.algorithm, requested
            if getattr(hsm, 'HASH_NEEDS_CONNECTION', False):
                identifier, told_by_service = cls._identified(key), True
                name = provider_guard.run(key.provider, hsm, lambda opened: opened.hash_for_key(
                    identifier(opened), *arguments))
            else:
                name = hsm.hash_for_key(key.key_identifier, *arguments)
            name = name or requested
        except Exception as e:
            if told_by_service and isinstance(e, HsmError):
                raise  # a guess may be another digest than the one the key is bound to
            # An unreachable or unavailable provider cannot bind anything:
            # the request stands, and signing itself will say what is wrong
            logger.debug(f"Signing digest for HSM key {key_id} left as requested: {e}")
            return requested
        if fingerprint:
            cls._signing_hash_cache[cache_key] = name
        return name

    @classmethod
    def _with_provider(cls, provider: HsmProvider, work, long: bool = False):
        """``work(hsm)`` on the open provider: the one door to a module (services/hsm/provider_guard.py)."""
        return provider_guard.run(provider, cls._get_provider_instance(provider), work, long=long)

    @classmethod
    def _names_several(cls, provider: HsmProvider, identifier: str) -> bool:
        kind = cls._provider_registry.get(provider.type)
        return kind is not None and kind.names_several(identifier)

    @classmethod
    def _identified(cls, key: HsmKey):
        """What gives, on the open provider, the identifier of the one key *key* means. The database is read here,
        not there: the provider works on a thread of its own."""
        identifier = key.key_identifier
        if not cls._names_several(key.provider, identifier):
            return lambda hsm: identifier
        spki = key_binding.expected_spki(key)
        return lambda hsm: hsm.version_of(identifier, spki)

    @staticmethod
    def _cached_public_key(key: HsmKey):
        try:
            return serialization.load_der_public_key(key_binding.spki_of_pem(key.public_key_pem))
        except Exception:
            return None

    @classmethod
    def _registered_algorithm(cls, key: HsmKey):
        """Registry entry of *key*, read off its public key before its stored label."""
        public = cls._cached_public_key(key)
        label = key_algorithms.label_for_public_key(public) if public is not None else None
        return key_algorithms.get(label) or key_algorithms.get(key.algorithm)

    @classmethod
    def fips_signing_refusal(cls, key: HsmKey) -> Optional[str]:
        """What FIPS mode refuses to sign with *key* ('RSA 1024 keys'), or None: only RSA keys
        ``fips_rsa_bits_approved`` admits and the registered algorithms every module approves sign.
        Cached public key, then label."""
        public = cls._cached_public_key(key)
        if isinstance(public, rsa.RSAPublicKey):
            approved = key_algorithms.fips_rsa_bits_approved(public.key_size)
            return None if approved else f'RSA {public.key_size} keys'
        if public is None and key_algorithms.rsa_bits_of_label(key.algorithm) is not None:
            approved = key_algorithms.fips_rsa_bits_approved(key_algorithms.rsa_bits_of_label(key.algorithm))
            return None if approved else f'{key.algorithm} keys'
        # A public key that can be read decides alone: its label may say anything
        label = key.algorithm if public is None else key_algorithms.label_for_public_key(public)
        registered = key_algorithms.get(label)
        if registered is not None:
            return None if registered.fips_static else f'{registered.display} keys'
        if isinstance(public, ec.EllipticCurvePublicKey):
            return f'EC {public.curve.name} keys'
        return f'{key.algorithm or "UNKNOWN"} keys'

    @classmethod
    def refuse_signing_in_fips_mode(cls, key: HsmKey, fetch: bool = True) -> None:
        """FipsRestricted unless *key* signs in FIPS mode; with *fetch*, a public key missing
        from the cache is asked of the provider first, and its label decides if none comes."""
        if not fips_mode.enabled():
            return
        if fetch and not key.public_key_pem:
            try:
                cls.get_public_key(key.id)
            except Exception as e:
                logger.debug(f"Public key of HSM key {key.id} unavailable, judged on its label: {e}")
        refusal = cls.fips_signing_refusal(key)
        if refusal:
            fips_mode.refuse(refusal)

    @classmethod
    def sign(cls, key_id: int, data: bytes, algorithm: Optional[str] = None,
             hash_algorithm: Optional[str] = None, padding: Optional[str] = None) -> bytes:
        """
        Sign data using HSM key.
        
        Args:
            key_id: Key ID
            data: Data to sign
            algorithm: Key algorithm (optional, uses default for key type)
            hash_algorithm: Digest to sign with ('sha256', 'sha384', 'sha512'),
                the one the signature's AlgorithmIdentifier names
            padding: 'pss' for RSASSA-PSS, refused by a provider that cannot

        A key an authority holds signs inside authority_signing() only (HsmKeyBound otherwise).
            
        Returns:
            Signature bytes
        """
        key = db.session.get(HsmKey, key_id)
        if not key:
            raise ValueError(f"Key not found: {key_id}")
        
        if key.purpose not in ('signing', 'all'):
            raise ValueError(f"Key {key.label} is not for signing")
        if not _AUTHORITY_SIGNING.get():
            key_binding.refuse_signing(key)
        # The HSM signs, not the module: a key bound before the switch or restored after it
        # signs in FIPS mode only if every module approves its algorithm
        cls.refuse_signing_in_fips_mode(key)
        registered = cls._registered_algorithm(key)
        pure = registered is not None and not registered.needs_digest
        if pure and (hash_algorithm or padding):
            raise ValueError(f"{registered.label} signs the data itself: no digest or padding applies")
        
        provider = key.provider
        try:
            hsm = cls._get_provider_instance(provider)
            extra = {}
            if padding == 'pss':
                if not getattr(hsm, 'SIGNS_PSS', False):
                    raise HsmOperationError(f"HSM provider type '{provider.type}' does not sign RSA-PSS")
                extra['padding'] = 'pss'
            identifier = cls._identified(key)
            signature = provider_guard.run(provider, hsm, lambda opened: opened.sign(
                identifier(opened), data, algorithm, hash_algorithm=hash_algorithm, **extra))

            # PKCS#11 and Azure return ECDSA as raw r || s; X.509 needs DER (#366).
            if not pure:
                signature = ecdsa_to_der(
                    signature, coordinate_bytes(key.algorithm, key.public_key_pem),
                    signature_format=getattr(hsm, 'ECDSA_SIGNATURE_FORMAT', 'der'))

            cls._refuse_foreign_signature(key, signature, data, hash_algorithm, padding)
            logger.debug(f"Signed data with HSM key: {key.label}")
            return signature
            
        except HsmError:
            raise
        except Exception as e:
            logger.exception(f"Failed to sign with HSM key: {key.label}")
            raise HsmOperationError(f"Failed to sign: {str(e)}")
    
    @classmethod
    def _refuse_foreign_signature(cls, key: HsmKey, signature, data, hash_algorithm, padding) -> None:
        """HsmWrongKey unless the public key UCM holds for *key* verifies what the module signed: a module
        can hold another key under the same name, or hash with another digest than the one announced.
        Nothing to verify with is a refusal too, for an authority."""
        public = cls._cached_public_key(key)
        authority = _AUTHORITY_SIGNING.get()
        if public is None and not authority:
            return
        if public is None or not _verifies(public, signature, data, hash_algorithm, padding == 'pss'):
            holder = 'this CA' if authority else f"HSM key '{key.label}'"
            error = HsmWrongKey(f"The key in the module is not the key of {holder}: "
                                f"the signature HSM key '{key.label}' gave does not verify")
            error.holder = holder
            logger.error("%s", error)
            raise provider_guard.noted(error, key.provider.name)

    # =========================================================================
    # Sync keys from HSM
    # =========================================================================
    
    @staticmethod
    def _list_keys(hsm, unsettled):
        """(the keys of the module, {identifier: the listed one it means}) for the *unsettled* identifiers, given with
        the public key each means; those that cannot be told now are left out."""
        listed, versions = hsm.list_keys(), {}
        for identifier, spki in unsettled.items():
            try:
                info = hsm.version_among(identifier, spki, listed)
            except HsmError as e:
                logger.info("HSM key %s: its version cannot be told: %s", identifier, e)
                continue
            if info is not None:
                versions[identifier] = info
        return listed, versions

    @classmethod
    def _refresh_reading(cls, known: HsmKey, key_info: HsmKeyInfo) -> bool:
        """Refresh readable material; return whether a previously known key changed."""
        previous = _spki_fingerprint(known.public_key_pem)
        current = _spki_fingerprint(key_info.public_key_pem)
        algorithm_changed = (key_info.algorithm in HsmKey.VALID_ALGORITHMS
                             and key_info.algorithm != known.algorithm)
        if algorithm_changed:
            known.algorithm = key_info.algorithm
        if known.key_type != key_info.key_type:
            known.key_type, known.purpose = key_info.key_type, key_info.purpose
        if current:
            known.public_key_pem = key_info.public_key_pem
        elif algorithm_changed or key_info.key_type == 'symmetric':
            known.public_key_pem = None
        # A corrected label over the same readable SPKI is not new key material.
        same_material = bool(current) and current == previous
        changed = not same_material and (algorithm_changed or bool(previous and current))
        if changed:
            cls.forget_signing_hash(known.id)
        return changed

    @classmethod
    def sync_keys(cls, provider_id: int) -> Dict[str, Any]:
        """
        Sync keys from HSM to database.
        Adds new keys found in HSM and removes missing ones, except keys another
        row references (kept, counted in 'missing_kept') and except when the
        listing reported errors ('listing_errors' > 0: nothing is removed).

        Args:
            provider_id: Provider ID

        Returns:
            Dict with 'added', 'removed', 'unchanged', 'missing_kept' and
            'listing_errors' counts, plus 'changed_referenced_key_ids' for authorities
            whose token material changed
        """
        provider = db.session.get(HsmProvider, provider_id)
        if not provider:
            raise ValueError(f"Provider not found: {provider_id}")
        # Rows synced from a SoftHSM token would only be valid on the node that answered
        if compliance_signer.softhsm_provider(provider):
            refuse_softhsm_in_ha()
        
        try:
            hsm = cls._get_provider_instance(provider)
            # Rows without a version; of one nothing uses, the listing says enough
            rows = HsmKey.query.filter_by(provider_id=provider_id).all()
            hsm.known_identifiers = frozenset(k.key_identifier for k in rows)
            several = [k for k in rows if cls._names_several(provider, k.key_identifier)]
            used = cls._referenced_hsm_key_ids() if several else ()
            unsettled = {k.key_identifier: key_binding.expected_spki(k) for k in several if k.id in used}
            hsm_keys, versions = provider_guard.run(
                provider, hsm, lambda opened: cls._list_keys(opened, unsettled), long=True)
            listing_errors = len(getattr(hsm, 'list_errors', None) or [])

            # Rows read under the provider lock: a concurrent sync commits first, then this one
            # finds its rows, as a sync run after it would (the token is read outside the lock)
            cls._lock_provider(provider_id)
            db_keys = {k.key_identifier: k for k in HsmKey.query.filter_by(provider_id=provider_id)}
            # A row that named its key without the version is that version's from now on, under its own id. A row
            # the version has already gives way when an authority is on the first and nothing on the second
            used = cls._referenced_hsm_key_ids() if versions else ()
            for identifier, info in versions.items():
                row, twin = db_keys.get(identifier), db_keys.get(info.key_identifier)
                if row is None or twin is not None and (twin.id in used or row.id not in used):
                    continue
                if twin is not None:
                    db.session.delete(twin)
                    db.session.flush()  # the identifier is free before the other row takes it
                db_keys[info.key_identifier] = db_keys.pop(identifier)
                row.key_identifier, row.label, row.public_key_pem = info.key_identifier, info.label, info.public_key_pem
            # One key per identifier: a pair before the secret key it shares its identifier with, whatever
            # their order, and the first pair, which signs
            listed = {}
            for key_info in hsm_keys:
                other = listed.setdefault(key_info.key_identifier, key_info)
                if other.key_type == 'symmetric' and key_info.key_type != 'symmetric':
                    listed[key_info.key_identifier] = key_info
            # A pair of which the secret key alone is listed is missing, not turned into it, when it is in use
            # or some key was not read; any other row is corrected in place: an earlier version took the
            # secret keys of a cloud for pairs
            alone = [identifier for identifier, key in db_keys.items() if key.key_type != 'symmetric'
                     and identifier in listed and listed[identifier].key_type == 'symmetric']
            used = cls._referenced_hsm_key_ids() if alone else ()
            for identifier in alone:
                if listing_errors or db_keys[identifier].id in used:
                    del listed[identifier]
            
            added = 0
            removed = 0
            unchanged = 0
            changed_ids = set()
            
            # Add new keys from HSM
            for key_info in listed.values():
                if key_info.key_identifier not in db_keys:
                    key = HsmKey(
                        provider_id=provider_id,
                        key_identifier=key_info.key_identifier,
                        label=key_info.label,
                        algorithm=key_info.algorithm,
                        key_type=key_info.key_type,
                        purpose=key_info.purpose,
                        public_key_pem=key_info.public_key_pem,
                        is_extractable=key_info.is_extractable,
                        extra_data=json.dumps(key_info.metadata) if key_info.metadata else None
                    )
                    db.session.add(key)
                    added += 1
                else:
                    known = db_keys[key_info.key_identifier]
                    level = (key_info.metadata or {}).get('protection_level')
                    if level:
                        known.set_metadata({**known.get_metadata(), 'protection_level': level})
                    if cls._refresh_reading(known, key_info):
                        changed_ids.add(known.id)
                    unchanged += 1
            
            # A partial listing proves nothing missing; a referenced key is never dropped
            # (deleting it would null the CA's hsm_key_id).
            referenced = cls._referenced_hsm_key_ids()
            changed_referenced = sorted(changed_ids & referenced)
            missing_kept = 0
            for key_id, key in db_keys.items():
                if key_id in listed:
                    continue
                if listing_errors or key.id in referenced:
                    missing_kept += 1
                    continue
                db.session.delete(key)
                removed += 1

            db.session.commit()

            if listing_errors or missing_kept:
                logger.warning(
                    f"HSM sync for {provider.name}: {listing_errors} unreadable key(s), "
                    f"{missing_kept} missing key(s) kept")
            logger.info(f"Synced HSM keys for {provider.name}: +{added} -{removed} ={unchanged}")
            return {'added': added, 'removed': removed, 'unchanged': unchanged,
                    'missing_kept': missing_kept, 'listing_errors': listing_errors,
                    'changed_referenced_key_ids': changed_referenced}

        except HsmError:
            db.session.rollback()
            raise
        except Exception as e:
            db.session.rollback()
            logger.exception(f"Failed to sync HSM keys for {provider.name}")
            raise HsmOperationError(f"Failed to sync keys: {str(e)}")

    @staticmethod
    def _lock_provider(provider_id):
        """Lock the provider row until the transaction ends: FOR UPDATE on PostgreSQL, the
        database write lock (no-op UPDATE) on SQLite, as key_binding.lock_key does for a key."""
        if db.session.get_bind().dialect.name == 'sqlite':
            table = HsmProvider.__table__
            # updated_at is named so its onupdate does not date a sync as an edit
            db.session.execute(update(table).where(table.c.id == provider_id)
                               .values(id=table.c.id, updated_at=table.c.updated_at))
        return HsmProvider.query.filter_by(id=provider_id).with_for_update().one_or_none()

    @staticmethod
    def _referenced_hsm_key_ids() -> set:
        """Ids of hsm_keys rows that any foreign key in the schema points to."""
        ids = set()
        for table in db.metadata.tables.values():
            if table.name == 'hsm_keys':
                continue
            for fk in table.foreign_keys:
                if fk.target_fullname == 'hsm_keys.id':
                    column = fk.parent
                    ids.update(row[0] for row in db.session.execute(
                        db.select(column).where(column.isnot(None))))
        return ids

    @staticmethod
    def repair_pkcs11_provider_config(provider: HsmProvider) -> bool:
        """Rewrite legacy PKCS#11 config keys (library_path/pin) in-place."""
        if provider.type != 'pkcs11':
            return False
        raw = provider.editable_config()
        if not pkcs11_config.pkcs11_config_needs_normalization(raw):
            return False
        provider.set_config(pkcs11_config.normalize_pkcs11_config(raw))
        return True

    @staticmethod
    def warn_local_softhsm():
        """HA node start: say once that SoftHSM providers only work where their token is."""
        if not ha_enabled():
            return []
        names = []
        for provider in HsmProvider.query.all():
            try:
                if compliance_signer.softhsm_provider(provider):
                    names.append(provider.name)
            except Exception as exc:
                # One unreadable configuration must not hide the others
                logger.warning("HA: HSM provider %s could not be read: %s", provider.name, type(exc).__name__)
        if names:
            logger.warning("HA: SoftHSM provider(s) %s keep their token on this node only; "
                           "CAs on those keys cannot sign elsewhere", ", ".join(names))
        return names

    @staticmethod
    def auto_register_softhsm():
        """
        Auto-register SoftHSM provider from Docker entrypoint env vars.
        Called at app startup — creates an HsmProvider record if:
          - HSM_DEFAULT_PIN env var is set (entrypoint initialized a token)
          - No provider named 'SoftHSM-Default' already exists
          - SoftHSM library is available on disk

        Also repairs legacy config keys on an existing SoftHSM-Default row
        (library_path/pin → module_path/user_pin). When the entrypoint has just
        created UCM-Default (HSM_TOKEN_CREATED), a row aimed at it takes the new PIN
        and keeps the old one; when it has carried tokens over from the old path
        (HSM_TOKENS_MOVED), the row opens them with that old PIN again.
        """
        import os

        pin = os.environ.get('HSM_DEFAULT_PIN')
        existing = HsmProvider.query.filter_by(name='SoftHSM-Default').first()
        if existing:
            config = existing.editable_config()
            aimed_at_default = config.get('token_label', 'UCM-Default') == 'UCM-Default'
            takeover = bool(pin and os.environ.get('HSM_TOKEN_CREATED') == '1' and aimed_at_default)
            restore = bool(
                not takeover and os.environ.get('HSM_TOKENS_MOVED') == '1'
                and aimed_at_default and config.get('previous_user_pin')
            )
            if takeover:
                # The oldest PIN is kept: it opens the token a moved volume would bring back.
                if config.get('user_pin') and config['user_pin'] != pin:
                    config.setdefault('previous_user_pin', config['user_pin'])
                config['user_pin'] = pin
                config['token_label'] = 'UCM-Default'
            elif restore:
                config['user_pin'] = config.pop('previous_user_pin')
            if takeover or restore:
                existing.set_config(config)
                existing.forget_failure()
            repaired = HsmService.repair_pkcs11_provider_config(existing)
            if repaired or takeover or restore:
                try:
                    db.session.commit()
                except Exception as e:
                    db.session.rollback()
                    logger.warning("Failed to update the SoftHSM-Default provider: %s", e)
                    return
                if takeover:
                    HsmService._drop_kept_softhsm_pin()
                if repaired:
                    logger.info("Repaired PKCS#11 config keys for SoftHSM-Default provider")
                if takeover:
                    logger.warning(
                        "SoftHSM token 'UCM-Default' was created anew: SoftHSM-Default now opens it, "
                        "keys of the previous token are gone; its PIN is kept in case that token is restored"
                    )
                if restore:
                    logger.warning(
                        "SoftHSM tokens were carried over from /var/lib/softhsm/tokens: "
                        "SoftHSM-Default opens them with the PIN it had before"
                    )
            if not aimed_at_default:
                # The kept PIN is UCM-Default's: a row aimed at another token never takes it
                HsmService._drop_kept_softhsm_pin()
            return

        if not pin:
            return

        lib_path = hsm_check._find_softhsm()
        if not lib_path:
            logger.debug("HSM_DEFAULT_PIN set but SoftHSM library not found, skipping auto-register")
            return
        try:
            fips_mode.refuse_softhsm()
        except fips_mode.FipsRestricted as e:
            logger.warning("SoftHSM-Default not registered: %s", e)
            return
        if ha_enabled():
            logger.warning("SoftHSM-Default not registered: %s", SOFTHSM_LOCAL)
            return

        try:
            provider = HsmProvider(
                name='SoftHSM-Default',
                type='pkcs11',
                config='{}',
                status='connected',
            )
            provider.set_config({
                'module_path': lib_path,
                'token_label': 'UCM-Default',
                'user_pin': pin,
            })
            db.session.add(provider)
            db.session.commit()
            logger.info("Auto-registered SoftHSM provider 'SoftHSM-Default'")
        except Exception as e:
            db.session.rollback()
            logger.warning(f"Failed to auto-register SoftHSM provider: {e}")
            return
        HsmService._drop_kept_softhsm_pin()

    @staticmethod
    def _drop_kept_softhsm_pin():
        """The image entrypoint keeps the new token's PIN on disk until a committed row holds it."""
        try:
            (Path(Config.DATA_DIR) / 'softhsm' / '.default-pin').unlink(missing_ok=True)
        except OSError as e:
            logger.warning("SoftHSM-Default registered, but its kept PIN file could not be removed: %s", e)
