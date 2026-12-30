"""
CA creation and import operations
"""
from contextlib import contextmanager, nullcontext
import base64
import logging
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Dict, List, Optional, Tuple

from cryptography import x509
from cryptography.x509.oid import ExtensionOID
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.backends import default_backend

import compliance_profiles
from fips_mode import FipsRestricted
from models import CA, db
from models.ca_parent_lock import ParentGone
from utils.ca_serial_counter import next_ca_serial
from models.hsm import HsmKey, HsmProvider
from services.audit_service import AuditService
from services.trust_store import TrustStoreService
from utils import signature_watch
from utils.cert_issuer import authority_key_identifier_hex, cas_by_ski, is_self_signed, self_signed_first
from utils.key_type import weak_ca_key_refusal
from utils.datetime_utils import to_naive_utc, utc_isoformat, utc_now
from utils.serial_format import serial_to_int
from .helpers import drop_partial_certificate, save_ca_files, save_ca_key_file

logger = logging.getLogger(__name__)


def _enable_cdp(ca) -> bool:
    """First activation: the CDP enabled as create_internal_ca enables it; whether it was set."""
    from utils.protocol_url import get_protocol_base_url
    base_url = get_protocol_base_url()
    if not base_url:
        return False
    ca.cdp_enabled = True
    ca.set_cdp_urls([f"{base_url}/cdp/{ca.url_ref}.crl"])
    return True


def _key_default_digest(private_key) -> Optional[str]:
    """The digest 'auto' picks for this key (#366): see ``issuance_defaults.digest_for_key``."""
    from utils.issuance_defaults import digest_for_key
    return digest_for_key(private_key)


def _ca_policies(parent_refid, dn, key_type, hsm_key_id, hsm_key_algorithm,
                 compliance_profile=None):
    """``(policies, key label)`` binding a new CA (#397): those of the parent
    for an intermediate, the global ones for a root. Read before any key exists."""
    from services.policy_service import PolicyEvaluationService
    from services.template_service import _normalize_key_type_label
    parent = CA.query.filter_by(refid=parent_refid).first() if parent_refid else None
    if hsm_key_id:
        hsm_key = db.session.get(HsmKey, hsm_key_id)
        label = hsm_key.algorithm if hsm_key else None
        if hsm_key is not None:
            # Bound only if it signs: the signing rule and its message, ahead of the policies
            from services.hsm import HsmService
            HsmService.refuse_signing_in_fips_mode(hsm_key)
    else:
        label = hsm_key_algorithm or key_type
    policies = PolicyEvaluationService.applicable_policies(
        parent.id if parent else None, None, (dn or {}).get('CN'))
    if compliance_profile:
        own = compliance_profiles.profile_policy(compliance_profile)
        if not any(p.name == own.name for p in policies):
            policies = policies + [own]
    return policies, _normalize_key_type_label(label) or label


def _planned_signer(key_label, signature_scheme, hsm_key_id, hsm_provider_id):
    """``(scheme, storage)`` a CA about to be created will sign with, from its
    key label and HSM choice (before any key exists)."""
    from services import compliance_signer
    label = str(key_label or '').upper()
    if label.startswith('RSA'):
        scheme = 'rsa_pss' if signature_scheme == 'pss' else 'rsa_pkcs1v15'
    elif label.startswith('EC'):
        scheme = 'ecdsa'
    else:
        scheme = 'eddsa' if label.startswith('ED') else None
    if hsm_key_id:
        hsm_key = db.session.get(HsmKey, hsm_key_id)
        return scheme, compliance_signer.storage_for_hsm_key(hsm_key)
    if hsm_provider_id:
        from models.hsm import HsmProvider
        return scheme, compliance_signer.storage_for_new_key(db.session.get(HsmProvider, hsm_provider_id))
    return scheme, 'software'


def _planned_certification(hsm_key_id, hsm_provider_id):
    """Certification declared for the HSM a CA about to be created will sign with."""
    from services import compliance_signer
    from models.hsm import HsmProvider
    if hsm_key_id:
        return compliance_signer.certification_for_hsm_key(db.session.get(HsmKey, hsm_key_id))
    if hsm_provider_id:
        return compliance_signer.certification_for_provider(db.session.get(HsmProvider, hsm_provider_id))
    return None


def _discard_generated_hsm_key(key_id, named):
    from services.hsm import HsmService
    try:
        db.session.rollback()
        row = db.session.get(HsmKey, key_id)
        # Made in the CA's own transaction, now undone; or the row is another key's by now
        if row is None or row.key_identifier != named.key_identifier:
            HsmService.drop_unrecorded_key(db.session.get(HsmProvider, named.provider_id), named)
            return
        # Its CA's commit may have gone through unseen, or another request may have bound it
        if CA.query.filter_by(hsm_key_id=key_id).first():
            logger.warning("HSM key %s is held by a CA: kept", key_id)
            return
        HsmService.delete_key(key_id)
    except Exception as e:
        logger.warning("HSM key %s generated for a failed CA could not be deleted",
                       key_id, exc_info=True)
        HsmService.tell_of_a_key_left(named, e, key_id)


# A service keeps the name of a key it deleted, and UCM takes no key by its name alone
NAME_TAKEN = ("The name '{name}' is taken in the HSM and this request cannot use it: sync the keys, then reject this request "
              "and have it made again with that key, or under another key name if the sync does not list it.")


class NewKeyNeeded(BaseException):
    """The caller holds a lock and the CA needs a new key its service takes time to make: nothing was done, make the
    key first (``NewKey``). A BaseException: no ``except Exception`` on the way takes it for a failure."""

    def __init__(self, *asked):
        super().__init__('A new HSM key is needed first')
        self.asked = asked


class NewKey:
    """The key *asked* for (provider id, label, algorithm), made with nothing locked, or the error met. The CA
    ``take``s it under the lock; one no CA took is deleted by ``drop``."""

    def __init__(self, asked):
        from services.hsm import HsmService
        self.asked, self.error, self._named, self._taken = asked, None, None, False
        self.of_the_request = True  # False once the request asks for another key
        provider_id, label, algorithm = asked
        try:
            key = HsmService.generate_key(provider_id=provider_id, label=label, algorithm=algorithm, purpose='signing')
            self._named = SimpleNamespace(id=key.id, provider_id=provider_id, key_identifier=key.key_identifier,
                                          label=key.label, public_key_pem=key.public_key_pem)
        except Exception as e:  # noqa: BLE001 - raised where the key is taken, for the one answer there is
            db.session.rollback()
            self.error = e

    def take(self, *asked) -> HsmKey:
        if asked != self.asked:
            self.of_the_request = False
            raise ValueError('The request changed while its key was being made: read it again')
        if self.error is not None:
            raise self.error
        key = db.session.get(HsmKey, self._named.id)
        if key is None or key.key_identifier != self._named.key_identifier:
            raise ValueError('The key made for this request was deleted meanwhile')
        self._taken = True  # from here on the creation deletes it if it fails
        return key

    @property
    def advice(self) -> str:
        """What to do with a request left pending once its key was made: its name is taken, whatever became of it."""
        from services.hsm.base_provider import HsmKeyUnsettled, HsmNewKeyLeft, HsmProviderGone
        from services.hsm.provider_guard import sentence
        if isinstance(self.error, HsmProviderGone):
            return sentence(self.error)
        if not self.of_the_request or not (self._named or isinstance(self.error, (HsmNewKeyLeft, HsmKeyUnsettled))):
            return ''
        return NAME_TAKEN.format(name=self.asked[1])

    def drop(self):
        if self._named is not None and not self._taken:
            _discard_generated_hsm_key(self._named.id, self._named)


@contextmanager
def _discarding_new_hsm_key(hsm_provider_id, hsm_key):
    """A key generated for a CA does not outlive that CA's failed creation; the id is read
    up front, since a failed flush leaves the row unreadable. Only for a key made here."""
    key_id = hsm_key.id if hsm_provider_id and hsm_key is not None else None
    named = SimpleNamespace(provider_id=hsm_provider_id, key_identifier=hsm_key.key_identifier,
                            label=hsm_key.label, public_key_pem=hsm_key.public_key_pem) if key_id is not None else None
    try:
        yield
    except BaseException:  # NotAsRead included: refused at its signature
        if key_id is not None:
            _discard_generated_hsm_key(key_id, named)
        raise


def _keeping(hsm_key, writing=False):
    """No erasure of an HSM key while a CA is made on one: inside ``_discarding_new_hsm_key``, whose own
    erasure comes after."""
    from services.hsm import key_binding
    # A reading for an approver takes no key, and commits nothing
    return nullcontext() if hsm_key is None or signature_watch.rehearsing() else key_binding.no_erasure(writing)


def _refuse_on_violations(violations):
    from services.policy_service import PolicyViolation
    if violations:
        raise PolicyViolation('Policy violation: ' + '; '.join(violations))


def _default_ca_digest(caref, key_type, hsm_key_id=None, hsm_key_algorithm=None):
    """Hash of a CA certificate nobody chose: for an intermediate, the stronger of the parent
    key's and the new key's (the parent's alone when only it takes one), else the new key's.
    The new key's algorithm is the HSM key's when there is one, else *key_type*."""
    from utils import key_algorithms
    from utils.ca_profile import resolve_digest
    from utils.issuance_defaults import digest_for_key, stronger_digest
    if hsm_key_id:
        hsm_key = db.session.get(HsmKey, hsm_key_id)
        hsm_key_algorithm = hsm_key.algorithm if hsm_key else None
    alg = key_algorithms.get(hsm_key_algorithm) if hsm_key_algorithm else None
    own = resolve_digest(None, alg.trust_store_id if alg is not None and alg.trust_store_id else key_type)[0]
    parent = CA.query.filter_by(refid=caref).first() if caref else None
    if parent is not None and parent.crt:
        from services.ca.helpers import get_ca_cert_pem
        parent_digest = digest_for_key(x509.load_pem_x509_certificate(get_ca_cert_pem(parent)).public_key())
        return stronger_digest(parent_digest, own) if parent_digest else None
    return own


def _stored_certificate(record):
    try:
        return x509.load_pem_x509_certificate(base64.b64decode(record.crt)) if record.crt else None
    except Exception:
        return None


def _bears_name(record, name):
    """Whether the certificate *record* holds has *name* as its subject."""
    from utils.dn_match import same_name
    stored = _stored_certificate(record)
    return stored is not None and same_name(stored.subject, name)


def _orphaned_by_subject_change(ca, cert):
    """The warning's tail when CAs linked under *ca* name its former subject as their issuer: the
    chain repair drops them once *cert* holds another (RFC 5280 6.1.3 (a)(4)), revoked ones and
    those confirmed by hand excepted."""
    from utils.dn_match import same_name
    for child in CA.query.filter(CA.caref == ca.refid, CA.id != ca.id).all():
        if child.parent_confirmed_at is not None or child.is_revoked:
            continue
        stored = _stored_certificate(child)
        if stored is not None and not same_name(stored.issuer, cert.subject):
            return ': the CAs issued under the former subject lose this CA as their parent at the next chain repair'
    return ''


class CACreationMixin:
    """CA creation and import operations"""

    @staticmethod
    def _resolve_signing_key(
        key_type: str,
        hsm_provider_id: Optional[int],
        hsm_key_id: Optional[int],
        hsm_key_label: Optional[str],
        hsm_key_algorithm: Optional[str],
        keep_transaction: bool = False,
        new_key: Optional[NewKey] = None,
    ):
        """Resolve the CA signing key: local generation, existing HSM key, or
        new HSM key.

        Returns (private_key, key_pem_bytes_or_None, hsm_key_or_None).
        key_pem is None for HSM-backed keys (no on-disk PEM).
        """
        from services.hsm import HsmService, key_binding
        from services.hsm.hsm_private_key import load_hsm_private_key

        if hsm_key_id and (hsm_provider_id or hsm_key_label or hsm_key_algorithm):
            raise ValueError(
                "Provide either hsm_key_id (existing key) OR "
                "hsm_provider_id+hsm_key_label+hsm_key_algorithm (generate new)"
            )

        use_hsm = bool(hsm_key_id) or bool(hsm_provider_id)
        if not use_hsm:
            private_key = TrustStoreService.generate_private_key(key_type)
            key_pem = private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption()
            )
            return private_key, key_pem, None

        if hsm_key_id:
            # Checked again under the lock of the key row once the module has signed (key_binding.take_key)
            hsm_key = db.session.get(HsmKey, hsm_key_id)
            if not hsm_key:
                raise ValueError(f"HSM key {hsm_key_id} not found")
            # A new CA never binds a token only one node reaches in HA, nor a key an X.509 or SSH CA holds
            key_binding.refuse_node_local_in_ha(hsm_key.provider)
            key_binding.refuse_bound_key(hsm_key)
            HsmService.refuse_signing_in_fips_mode(hsm_key)
        else:
            if not (hsm_provider_id and hsm_key_label and hsm_key_algorithm):
                raise ValueError(
                    "hsm_provider_id, hsm_key_label and hsm_key_algorithm "
                    "are all required to generate a new HSM key"
                )
            provider = db.session.get(HsmProvider, hsm_provider_id)
            key_binding.refuse_node_local_in_ha(provider)
            if signature_watch.rehearsing():
                # A reading makes no key on the device: one of the same kind, forgotten at once, stands for it
                from utils import key_algorithms
                alg = key_algorithms.get(hsm_key_algorithm)
                return TrustStoreService.generate_private_key(
                    (alg.trust_store_id if alg is not None else None) or hsm_key_algorithm), None, None
            asked = hsm_provider_id, hsm_key_label, hsm_key_algorithm
            if new_key is not None:
                hsm_key = new_key.take(*asked)
            elif keep_transaction and provider is not None and HsmService.makes_keys_later(provider):
                signature_watch.refuse_unread()
                raise NewKeyNeeded(*asked)
            else:
                hsm_key = HsmService.generate_key(
                    provider_id=hsm_provider_id,
                    label=hsm_key_label,
                    algorithm=hsm_key_algorithm,
                    purpose='signing',
                    **({'keep_transaction': True} if keep_transaction else {}),
                )

        with _discarding_new_hsm_key(hsm_provider_id, hsm_key):
            wrapper = load_hsm_private_key(hsm_key.id)
            if hsm_key_id:
                key_binding.refuse_same_token_key(hsm_key, wrapper.public_key())
            return wrapper, None, hsm_key

    @staticmethod
    def _encode_private_key(key_pem: Optional[bytes]) -> Optional[str]:
        """Base64-encode a PEM key and encrypt it at rest when enabled."""
        if key_pem is None:
            return None
        from security.encryption import key_encryption

        prv_encoded = base64.b64encode(key_pem).decode('utf-8')
        if key_encryption.is_enabled:
            prv_encoded = key_encryption.encrypt(prv_encoded)
        return prv_encoded

    @staticmethod
    def _unique_url_slug(descr):
        """Unique, immutable slug for named protocol URLs (#207).

        '-delta' suffixes are reserved by the delta CRL route — pad them so
        /cdp/<slug>-delta.crl stays unambiguous.
        """
        from utils.sanitize import ca_url_slug
        base = ca_url_slug(descr)
        if not base:
            return None
        if base.endswith('-delta'):
            base += '-ca'
        slug = base
        i = 2
        from models import SystemConfig
        while (CA.query.filter_by(url_slug=slug).first() is not None
               or SystemConfig.query.filter_by(key=f'ca_url_alias_{slug}').first() is not None):
            slug = f"{base}-{i}"
            i += 1
        return slug

    @staticmethod
    def create_internal_ca(
        descr: str,
        dn: Dict[str, str],
        key_type: Optional[str] = None,
        validity_days: int = 825,
        digest: Optional[str] = None,
        caref: Optional[str] = None,
        ocsp_uri: Optional[str] = None,
        username: str = 'system',
        path_length: Optional[int] = None,
        name_constraints_permitted: Optional[List[dict]] = None,
        name_constraints_excluded: Optional[List[dict]] = None,
        policy_constraints_require: Optional[int] = None,
        policy_constraints_inhibit: Optional[int] = None,
        inhibit_any_policy: Optional[int] = None,
        sia_urls: Optional[List[str]] = None,
        hsm_provider_id: Optional[int] = None,
        hsm_key_id: Optional[int] = None,
        hsm_key_label: Optional[str] = None,
        hsm_key_algorithm: Optional[str] = None,
        key_usage: Optional[List[str]] = None,
        extended_key_usage: Optional[List[str]] = None,
        named_urls: bool = False,
        digest_explicit: bool = True,
        signature_scheme: str = 'pkcs1v15',
        compliance_profile: Optional[str] = None,
        cabf_mode: Optional[bool] = None,
        cabf_validation_type: Optional[str] = None,
        no_expiry: bool = False,
        tag: Optional[str] = None,
        keep_transaction: bool = False,
        new_key: Optional[NewKey] = None,
    ) -> CA:
        """
        Create an internal Certificate Authority.

        Args:
            descr: Description
            dn: Distinguished Name components (CN, O, OU, C, ST, L, email)
            key_type: Key type (used only for local-key CAs)
            validity_days: Validity in days
            digest: Hash algorithm
            caref: Parent CA refid (for intermediate CA)
            ocsp_uri: Optional OCSP URI
            username: User creating the CA
            hsm_key_id: Bind CA to an existing HSM key
            hsm_provider_id: Generate a new HSM key on this provider
            hsm_key_label: Label for the new HSM key
            hsm_key_algorithm: Algorithm for the new HSM key
            digest_explicit: False when *digest* was not chosen ('auto'): it
                then yields to the digests the issuance policies allow
            signature_scheme: 'pkcs1v15' or 'pss' for what this CA signs; a
                root's own certificate already follows it
            cabf_mode: CA/Browser Forum mode (#483); a root in it has its own certificate
                checked, a TLS subordinate of a CA in it is in it (services.cabf.activation)
            cabf_validation_type: dv, ov, iv or ev, DV when the mode is on and none is given
            keep_transaction: the caller holds a lock (an approval request): nothing is committed
                before the CA itself, and NewKeyNeeded is raised for a key that takes time to make
            new_key: that key, made before the lock

        Returns:
            CA model instance
        """
        from services.hsm.ca_key_loader import bind_signature_scheme, get_ca_signing_key
        from services.policy_service import (
            PolicyEvaluationService, key_label_for_public_key)
        from utils.issuance_defaults import default_issue_key_id

        parent = CA.query.filter_by(refid=caref).first() if caref else None
        from services.cabf import activation as cabf_activation
        cabf_root = cabf_activation.requested_for_new_ca(parent, cabf_mode, extended_key_usage) and not caref
        if no_expiry:
            # notAfter 99991231235959Z (#497): never in CA/Browser Forum mode, never under a parent
            # that ends; the policies see the longest finite duration and a cap refuses it
            from utils import no_expiry as no_expiry_mod
            if cabf_activation.enters_mode(parent, cabf_mode, extended_key_usage) or cabf_root:
                raise ValueError(no_expiry_mod.cabf_ca_refusal(root=parent is None))
            if parent is not None:
                refusal = no_expiry_mod.issuer_refusal(parent.valid_to, parent, 'parent CA')
                if refusal:
                    raise ValueError(refusal[0].upper() + refusal[1:])
            validity_days = no_expiry_mod.policy_probe_seconds() // 86400
        cabf_base_url = None
        if cabf_activation.enters_mode(parent, cabf_mode, extended_key_usage):
            from utils.protocol_url import get_protocol_base_url
            cabf_base_url = get_protocol_base_url()
            cabf_activation.refuse_unpublished(cabf_base_url)
        key_type = key_type or default_issue_key_id(parent.id if parent else None, compliance_profile)
        if digest is None:  # nobody chose: the signer key's own, yielding to the policies
            digest, digest_explicit = _default_ca_digest(
                caref, key_type, hsm_key_id, hsm_key_algorithm), False

        # Issuance policies, checked before a key is generated (an HSM key is
        # created on the device), then again on the real key and signer below
        policies, key_label = _ca_policies(caref, dn, key_type, hsm_key_id, hsm_key_algorithm,
                                           compliance_profile)
        if not digest_explicit:
            digest = PolicyEvaluationService.choose_digest(policies, digest)
        rule_context = {'operation': 'ca_creation', 'subject': (dn or {}).get('CN')}
        parent_row = CA.query.filter_by(refid=caref).first() if caref else None
        planned_scheme, planned_storage = _planned_signer(
            key_label, signature_scheme, hsm_key_id, hsm_provider_id)
        planned_certification = _planned_certification(hsm_key_id, hsm_provider_id)
        # The signer is the parent for an intermediate, the new key for a root
        violations, _granted, capped_by = PolicyEvaluationService.enforce_rules(
            policies, key_type=key_label, digest=digest, context=rule_context,
            validity_days=validity_days, signer=parent_row,
            signer_scheme=None if parent_row else planned_scheme,
            signer_storage=None if parent_row else planned_storage,
            signer_certification=None if parent_row else planned_certification)
        _refuse_on_violations(violations)
        if no_expiry and capped_by:
            from utils.no_expiry import policy_refusal
            raise ValueError(policy_refusal(capped_by))
        if compliance_profile:
            _refuse_on_violations(PolicyEvaluationService.enforce_rules(
                [compliance_profiles.profile_policy(compliance_profile)], key_type=key_label,
                context=rule_context, validity_days=validity_days,
                signer_scheme=planned_scheme, signer_storage=planned_storage,
                signer_certification=planned_certification)[0])

        # Get parent CA if intermediate
        issuer = None
        issuer_private_key = None
        parent_cert = None
        parent_cdp_urls = None
        parent_ocsp_urls = None
        parent_aia_urls = None
        parent_cps_uri = None
        parent_cps_oid = None
        parent_not_after = None

        if caref:
            parent_ca = CA.query.filter_by(refid=caref).first()
            if not parent_ca:
                raise ValueError(f"Parent CA not found: {caref}")
            if not parent_ca.crt:
                raise ValueError("Parent CA is awaiting its certificate")

            parent_id = parent_ca.id
            # Load parent CA certificate
            parent_cert_pem = base64.b64decode(parent_ca.crt)
            parent_cert = x509.load_pem_x509_certificate(
                parent_cert_pem, default_backend()
            )
            issuer = parent_cert.subject
            # The parent can only vouch inside its own validity window
            from utils.ca_signing_window import check_issuer_window
            check_issuer_window(parent_cert)
            parent_not_after = to_naive_utc(parent_cert.not_valid_after_utc)

            # Clamp the requested pathLenConstraint to what the parent permits
            # (RFC 5280 §4.2.1.9) before the certificate is built AND before
            # the CA row is stored, so the two can never disagree. A pathLen-0
            # parent refuses outright — the same rule (and error string) the
            # sign-CSR sub-CA path enforces; without this, POST /api/v2/cas
            # minted a child asserting any pathLen under any parent.
            from services.trust_store.csr_operations_mixin import capped_path_length
            path_length = capped_path_length(path_length, parent_cert)

            # Load parent CA signing key
            if not parent_ca.has_private_key:
                raise ValueError("Parent CA has no private key")
            issuer_private_key = get_ca_signing_key(parent_ca)

            # Resolve parent CDP/OCSP/AIA URLs
            if parent_ca.cdp_enabled:
                parent_cdp_urls = [url.replace('{ca_refid}', parent_ca.url_ref)
                                  for url in parent_ca.get_cdp_urls()]
            if parent_ca.ocsp_enabled:
                parent_ocsp_urls = parent_ca.get_ocsp_urls()
            if parent_ca.aia_ca_issuers_enabled:
                parent_aia_urls = [
                    url.replace('{ca_refid}', parent_ca.url_ref)
                    for url in parent_ca.get_aia_urls()
                ]
            if parent_ca.cps_enabled and parent_ca.cps_uri:
                parent_cps_uri = parent_ca.cps_uri
                parent_cps_oid = parent_ca.cps_oid

        # The parent's real signing hash (HSM-bound) is known before any key exists
        if issuer_private_key is not None:
            _refuse_on_violations(PolicyEvaluationService.checked_signing_hash(
                policies, issuer_private_key, digest, key_type=key_label,
                context=rule_context)[1])

        # Resolve signing key - local generation, existing HSM key, or new HSM key
        private_key, key_pem, hsm_key = CACreationMixin._resolve_signing_key(
            key_type, hsm_provider_id, hsm_key_id, hsm_key_label, hsm_key_algorithm, keep_transaction, new_key
        )
        with _discarding_new_hsm_key(hsm_provider_id, hsm_key), _keeping(hsm_key, keep_transaction):
            use_hsm = hsm_key is not None
            # The wait has committed: the parent is read again, whole, or was deleted meanwhile
            if caref and use_hsm and not keep_transaction and db.session.get(CA, parent_id, populate_existing=True) is None:
                raise ParentGone(f'The parent CA {caref} was deleted meanwhile')
            if use_hsm:  # an existing key: a root would sign its own certificate with it
                from services.compromised_keys import refuse_compromised_key
                refuse_compromised_key(private_key.public_key())
            if not caref:
                private_key = bind_signature_scheme(private_key, signature_scheme)
            if cabf_root:
                # Its self-signed certificate passes the check its leaves will
                from services.cabf import gate_root_key
                private_key = gate_root_key(private_key, descr)
            subject = TrustStoreService.build_subject(dn)
            # A root's new HSM key may sign with a provider-bound hash
            _refuse_on_violations(PolicyEvaluationService.checked_signing_hash(
                policies, issuer_private_key or private_key, digest,
                key_type=key_label_for_public_key(private_key.public_key()),
                context=rule_context)[1])

            # BR 7.1.2.10.5, 7.1.2.6: under a CA in CA/Browser Forum mode, a subordinate gets the TLS
            # profile unless asked otherwise: serverAuth, anyPolicy (the same organisation, an Affiliate)
            cabf_parent = parent is not None and parent.cabf_mode
            if cabf_parent and extended_key_usage is None:
                extended_key_usage = ['serverAuth']

            # Create CA certificate
            cert_pem, generated_key_pem = TrustStoreService.create_ca_certificate(
                subject=subject,
                private_key=private_key,
                issuer=issuer,
                issuer_private_key=issuer_private_key,
                issuer_cert=parent_cert,
                validity_days=validity_days,
                digest=digest,
                ocsp_uris=parent_ocsp_urls,
                cdp_urls=parent_cdp_urls,
                aia_ca_issuers_urls=parent_aia_urls,
                cps_uri=parent_cps_uri,
                cps_oid=parent_cps_oid,
                path_length=path_length,
                name_constraints_permitted=name_constraints_permitted,
                name_constraints_excluded=name_constraints_excluded,
                policy_constraints_require=policy_constraints_require,
                policy_constraints_inhibit=policy_constraints_inhibit,
                inhibit_any_policy=inhibit_any_policy,
                sia_urls=sia_urls,
                key_usage=key_usage,
                extended_key_usage=extended_key_usage,
                not_valid_after_max=parent_not_after,
                policy_oids=['2.5.29.32.0'] if cabf_parent else None,
                no_expiry=no_expiry,
            )

            # If using local key, use the generated key PEM
            if not use_hsm and generated_key_pem:
                key_pem = generated_key_pem

            # Parse certificate for details
            cert = x509.load_pem_x509_certificate(cert_pem, default_backend())
            if use_hsm:
                from services.hsm import key_binding
                if issuer_private_key is not None:  # its parent signed, not itself
                    key_binding.prove_held(bind_signature_scheme(private_key, signature_scheme))
                key_binding.take_key(hsm_key.id, cert.public_key())
            if caref:  # counted in the commit that stores the CA
                next_ca_serial(parent_ca)
            cabf_on = cabf_activation.mode_of_new_ca(parent, cabf_mode, cert)

            # Encrypt private key if encryption is enabled (local keys only)
            prv_encoded = CACreationMixin._encode_private_key(key_pem)

            # Extract SKI from generated cert
            ca_ski = None
            try:
                ext = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_KEY_IDENTIFIER)
                ca_ski = ext.value.key_identifier.hex(':').upper()
            except Exception:
                pass

            # Create CA record
            ca = CA(
                refid=str(uuid.uuid4()),
                url_slug=CACreationMixin._unique_url_slug(descr) if named_urls else None,
                descr=descr,
                tag=tag,
                crt=base64.b64encode(cert_pem).decode('utf-8'),
                prv=prv_encoded,
                serial=0,
                serial_number=str(cert.serial_number),
                caref=caref,
                subject=cert.subject.rfc4514_string(),
                issuer=cert.issuer.rfc4514_string(),
                ski=ca_ski,
                valid_from=cert.not_valid_before_utc,
                valid_to=cert.not_valid_after_utc,
                imported_from='generated',
                created_by=username,
                path_length=path_length,
                policy_constraints_require=policy_constraints_require,
                policy_constraints_inhibit=policy_constraints_inhibit,
                inhibit_any_policy=inhibit_any_policy,
                hsm_key_id=hsm_key.id if hsm_key else None,
                signature_scheme=signature_scheme,
                compliance_profile=compliance_profile,
                cabf_mode=cabf_on,
                cabf_validation_type=(cabf_activation.default_validation_type(cabf_validation_type)
                                      if cabf_on else cabf_validation_type),
                cabf_enabled_at=utc_now() if cabf_on else None,
            )

            # Store JSON-serialized constraints
            if name_constraints_permitted:
                ca.set_name_constraints_permitted(name_constraints_permitted)
            if name_constraints_excluded:
                ca.set_name_constraints_excluded(name_constraints_excluded)
            if sia_urls:
                ca.sia_enabled = True
                ca.set_sia_urls(sia_urls)

            from models.generated_key import remember_generated_key, remember_held_hsm_key
            if hsm_key_id:  # an existing HSM key: recorded where UCM generated it, else presumed if older
                remember_held_hsm_key(hsm_key, cert.public_key())
            else:
                remember_generated_key(cert.public_key())
            db.session.add(ca)
            if cabf_on:
                # BR 4.9.7: in the mode from its creation, it publishes its CRL past the preflight's blockers
                try:
                    cabf_activation.enter_published(ca, cabf_base_url)
                except Exception:
                    db.session.rollback()
                    raise
            try:
                db.session.commit()
            except Exception as e:
                db.session.rollback()
                logger.error(f"Failed to persist CA: {e}")
                raise

        # Auto-enable CDP if protocol base URL is configured
        try:
            from utils.protocol_url import get_protocol_base_url
            base_url = get_protocol_base_url()
            if base_url:
                ca.cdp_enabled = True
                ca.set_cdp_urls([f"{base_url}/cdp/{ca.url_ref}.crl"])
                db.session.commit()
        except Exception:
            # Rolled back, not merely ignored. The authority itself is
            # already committed above; what is staged here is the CDP flag
            # and its URL. Swallowing the failure left them pending, and the
            # next call to commit the session was the audit entry a few lines
            # down, which committed a change whose own commit had just
            # failed. On a backend that poisons a transaction after an error,
            # it could not commit them and rolled the entry back instead, so
            # the authority was created and nothing recorded it.
            logger.warning(
                "CA %s created; its CRL distribution point could not be set",
                ca.id, exc_info=True)
            db.session.rollback()

        # Audit log
        hsm_note = f' (HSM key: {hsm_key.label})' if hsm_key else ''
        signed_by = f'CA: {parent.id} ({parent.descr})' if parent is not None else 'self-signed'
        AuditService.log_ca('ca_created', ca, f'Created CA: {descr}{hsm_note}, {signed_by}, serial: {ca.serial_number}')

        # Mirrors of the row, already committed: the CA exists, the reconciliation writes them again
        try:
            save_ca_files(ca, cert_pem, key_pem)
        except Exception as e:
            logger.warning("CA %s created, its files not written: the next reconciliation writes them: %s", ca.id, e)
            drop_partial_certificate(ca)

        return ca

    @staticmethod
    def import_ca(
        descr: str,
        cert_pem: str,
        key_pem: Optional[str] = None,
        username: str = 'system'
    ) -> CA:
        """
        Import an existing CA certificate.

        Args:
            descr: Description
            cert_pem: Certificate in PEM format
            key_pem: Optional private key in PEM format
            username: User importing

        Returns:
            CA model instance
        """
        # Parse certificate
        cert = x509.load_pem_x509_certificate(
            cert_pem.encode() if isinstance(cert_pem, str) else cert_pem,
            default_backend()
        )

        # Validate it's a CA certificate (RFC 5280 §4.2.1.9 + §4.2.1.3) —
        # shared with the external-CSR completion so both enforce the same rules.
        from utils.ca_profile import validate_ca_certificate
        ca_warning = validate_ca_certificate(cert)
        if ca_warning:
            logger.warning(f"Imported CA {descr}: {ca_warning}")

        # Extract SKI for AKI fallback in CRL/cert signing
        ca_ski = None
        try:
            ski_ext = cert.extensions.get_extension_for_oid(
                x509.oid.ExtensionOID.SUBJECT_KEY_IDENTIFIER
            )
            ca_ski = ski_ext.value.key_identifier.hex(':').upper()
        except x509.ExtensionNotFound:
            pass

        if key_pem:
            weak = weak_ca_key_refusal(key_pem)
            if weak:
                raise ValueError(weak)

        # Encrypt imported private key at rest, mirroring create_internal_ca
        # (otherwise imported CA keys sit base64-only in the DB).
        prv_encoded = CACreationMixin._encode_private_key(
            key_pem.encode() if isinstance(key_pem, str) else key_pem
        ) if key_pem else None

        # Create CA record
        ca = CA(
            refid=str(uuid.uuid4()),
            descr=descr,
            crt=base64.b64encode(cert_pem.encode() if isinstance(cert_pem, str) else cert_pem).decode('utf-8'),
            prv=prv_encoded,
            serial=0,
            serial_number=str(cert.serial_number),
            subject=cert.subject.rfc4514_string(),
            issuer=cert.issuer.rfc4514_string(),
            ski=ca_ski,
            valid_from=cert.not_valid_before_utc,
            valid_to=cert.not_valid_after_utc,
            imported_from='manual',
            created_by=username
        )

        db.session.add(ca)
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/ca/ca_creation.py:314: {_commit_err}", exc_info=True)
            raise

        # Audit log
        AuditService.log_ca('ca_imported', ca, f'Imported CA: {descr}')

        # Save files
        cert_path_bytes = cert_pem.encode() if isinstance(cert_pem, str) else cert_pem
        key_path_bytes = key_pem.encode() if key_pem else None
        save_ca_files(ca, cert_path_bytes, key_path_bytes)

        return ca

    # ------------------------------------------------------------------
    # External-CSR mode (#298): key pair lives in UCM, certificate is
    # signed by an external (typically offline root) CA.
    # ------------------------------------------------------------------

    @staticmethod
    def create_external_ca(
        descr: str,
        dn: Dict[str, str],
        key_type: Optional[str] = None,
        digest: Optional[str] = None,
        username: str = 'system',
        path_length: Optional[int] = None,
        key_usage: Optional[List[str]] = None,
        hsm_provider_id: Optional[int] = None,
        hsm_key_id: Optional[int] = None,
        hsm_key_label: Optional[str] = None,
        hsm_key_algorithm: Optional[str] = None,
        named_urls: bool = False,
        signature_scheme: str = 'pkcs1v15',
        compliance_profile: Optional[str] = None,
        tag: Optional[str] = None,
    ) -> CA:
        """Create a pending CA: key pair + CA CSR, no certificate yet.

        The row uses the crt='' sentinel until complete_external_ca installs
        the externally signed certificate. The private key (or HSM binding)
        is created immediately so the CSR's public key is final. The issuance
        policies bind its key type; the certificate's hash is the signer's.
        *digest* signs the CSR; None picks the key's own (none for ML-DSA).
        """
        from services.policy_service import PolicyEvaluationService, key_label_for_public_key
        from utils.issuance_defaults import default_issue_key_id
        key_type = key_type or default_issue_key_id(None, compliance_profile)
        policies, key_label = _ca_policies(None, dn, key_type, hsm_key_id, hsm_key_algorithm,
                                           compliance_profile)
        rule_context = {'operation': 'ca_creation', 'subject': (dn or {}).get('CN')}
        planned_scheme, planned_storage = _planned_signer(
            key_label, signature_scheme, hsm_key_id, hsm_provider_id)
        planned_certification = _planned_certification(hsm_key_id, hsm_provider_id)
        _refuse_on_violations(PolicyEvaluationService.enforce_rules(
            policies, key_type=key_label, context=rule_context,
            signer_scheme=planned_scheme, signer_storage=planned_storage,
            signer_certification=planned_certification)[0])
        private_key, key_pem, hsm_key = CACreationMixin._resolve_signing_key(
            key_type, hsm_provider_id, hsm_key_id, hsm_key_label, hsm_key_algorithm
        )
        with _discarding_new_hsm_key(hsm_provider_id, hsm_key), _keeping(hsm_key):
            from services.compromised_keys import refuse_compromised_key
            refuse_compromised_key(private_key.public_key())
            _refuse_on_violations(PolicyEvaluationService.enforce_rules(
                policies, key_type=key_label_for_public_key(private_key.public_key()),
                context=rule_context)[0])

            from services.hsm.ca_key_loader import bind_signature_scheme
            subject = TrustStoreService.build_subject(dn)
            csr_pem = TrustStoreService.generate_ca_csr(
                subject, bind_signature_scheme(private_key, signature_scheme),
                digest=digest or _key_default_digest(private_key),
                path_length=path_length, key_usage=key_usage,
            )
            if hsm_key is not None:
                from services.hsm import key_binding
                key_binding.take_key(hsm_key.id, private_key.public_key())

            ca = CA(
                refid=str(uuid.uuid4()),
                url_slug=CACreationMixin._unique_url_slug(descr) if named_urls else None,
                descr=descr,
                tag=tag,
                crt='',  # pending sentinel — awaiting the external certificate
                csr=base64.b64encode(csr_pem).decode('utf-8'),
                prv=CACreationMixin._encode_private_key(key_pem),
                serial=0,
                caref=None,
                subject=subject.rfc4514_string(),
                imported_from='external_csr',
                created_by=username,
                path_length=path_length,
                hsm_key_id=hsm_key.id if hsm_key else None,
                signature_scheme=signature_scheme,
                compliance_profile=compliance_profile,
            )

            from models.generated_key import remember_generated_key, remember_held_hsm_key
            if hsm_key_id:  # an existing HSM key: recorded where UCM generated it, else presumed if older
                remember_held_hsm_key(hsm_key, private_key.public_key())
            else:
                remember_generated_key(private_key.public_key())
            db.session.add(ca)
            try:
                db.session.commit()
            except Exception as e:
                db.session.rollback()
                logger.error(f"Failed to persist pending external CA: {e}")
                raise

        hsm_note = f' (HSM key: {hsm_key.label})' if hsm_key else ''
        AuditService.log_ca(
            'ca_created', ca,
            f'Created external-CSR CA: {descr}{hsm_note} (awaiting certificate)'
        )

        # Only the key goes on disk at this stage; the certificate file is
        # written by complete_external_ca. No CDP/OCSP until activation.
        if key_pem is not None:
            save_ca_key_file(ca, key_pem)

        return ca

    @staticmethod
    def complete_external_ca(
        ca: CA,
        cert_pem: bytes,
        username: str = 'system',
        replace_cross: bool = False,
        had_key: bool = True,
        deferred=None,
        refuse_earlier: bool = False,
        arriving_prv: Optional[str] = None,
        before_install=None,
    ) -> Tuple[CA, List[str]]:
        """Install the externally signed certificate on an external-CSR CA.

        Serves both the first activation of a pending CA and a renewal on an
        already-active one — the invariant is identical: the certificate's
        public key MUST match the stored private key. Raises ValueError with
        a user-safe message on every rejection.

        ParentGone when the parent it is linked to was deleted meanwhile.

        Returns (ca, warnings, superseded) — superseded is None on first
        activation, else {'serial', 'valid_to'} for the replaced certificate,
        which stays valid until its notAfter unless revoked at the external
        root (UCM cannot publish that revocation: the issuer's key is not
        held here, see #298).

        With *deferred* (a services.ca.deferred.Deferred) nothing is committed:
        the audit entry and the work after the commit are left to the caller.
        With *refuse_earlier*, LaterCertificateHeld when the CA holds another certificate of
        this key issued no earlier (holds_later_certificate, #504).

        Every decision is read again under the CA row lock (#504): CAKeyChanged when its key
        changed since the key check, CAOffline when it is offline, CertificateAlreadyHeld when it
        holds this very certificate. *arriving_prv*, the key that came with the certificate for a
        keyless CA, is checked here and written only under the lock, as is *before_install(ca)*.
        """
        from services.hsm.ca_key_loader import get_ca_signing_key
        # Imported here: import_service imports smart_import, which imports this module
        from services.import_service import (
            CADeletedDuringImport, CAKeyChanged, CAOffline, CertificateAlreadyHeld, CrossCertificateImport,
            LaterCertificateHeld, holds_certificate, holds_later_certificate, later_certificate_held_message,
            leave_former_revocation, lock_ca_row, refuse_compromised_ca_key, refused_as_cross_certificate,
            stored_certificate, wants_another_key)
        from utils.ca_profile import validate_ca_certificate
        from utils.key_match import certificate_matches_private_key

        warnings: List[str] = []
        # The key state the key check is made on, compared again under the CA row lock
        decided_on = (ca.prv, ca.hsm_key_id)

        cert = x509.load_pem_x509_certificate(cert_pem, default_backend())

        # 1. The uploaded certificate must belong to this CA's key — checked
        #    before anything else so a certificate for the wrong CA can never
        #    be attached, whatever else it looks like.
        try:
            # The key proves possession, it issues nothing: a CA under a revoked
            # ancestor must still be able to install a certificate from a healthy
            # issuer, the one way out of a revoked chain (review of #343)
            private_key = get_ca_signing_key(ca, allow_revoked=True, prv=arriving_prv)
        except FipsRestricted:
            raise
        except Exception as e:
            logger.error(f"Cannot load signing key for CA {ca.id}: {e}", exc_info=True)
            raise ValueError("CA private key is not available")
        if not certificate_matches_private_key(cert, private_key):
            raise ValueError("Certificate public key does not match this CA's private key")
        # Every decision below is made on the row locked until the caller's commit (#504)
        if lock_ca_row(ca.id) is None:
            raise CADeletedDuringImport('CA was deleted during the operation')
        # Installed meanwhile by another request: answered as the sequential case, nothing written;
        # held before offline, the order of the routes
        if holds_certificate(ca, cert) and (ca.has_private_key or not arriving_prv):
            raise CertificateAlreadyHeld()
        if ca.offline:
            raise CAOffline()
        if (ca.prv, ca.hsm_key_id) != decided_on:
            raise CAKeyChanged()
        # The key that comes along proves nothing about a CA whose own key is not here
        if arriving_prv and wants_another_key(ca, cert):
            raise ValueError("Certificate public key does not match this CA's certificate")
        was_pending = ca.is_pending
        if deferred is not None:
            deferred.was_pending = was_pending
        # A certificate from another issuer than the stored one, while that one is
        # still valid, is a cross-certificate (#400); replace_cross lets an intermediate
        # be overwritten, never a self-signed root. Under a revoked ancestor the stored one is
        # not worth keeping: a healthy issuer is the way out.
        if not was_pending and ca.crt and not is_self_signed(cert):
            stored = x509.load_pem_x509_certificate(base64.b64decode(ca.crt), default_backend())
            if refused_as_cross_certificate(ca, stored, cert, replace_cross):
                raise CrossCertificateImport(
                    "This certificate is a cross-certificate of this CA; installing it "
                    "would replace the CA's own certificate, so it is refused", record=ca)
        # Never rolled back to an earlier certificate of its key, as the smart import never awaits one
        if refuse_earlier and holds_later_certificate(ca, cert, replace_cross=replace_cross):
            raise LaterCertificateHeld(later_certificate_held_message(ca))
        refuse_compromised_ca_key(cert)

        # 2. CA constraints (same rules as CA import)
        ca_warning = validate_ca_certificate(cert)
        if ca_warning:
            warnings.append(ca_warning)

        # 3. Validity window
        now = utc_now()
        if to_naive_utc(cert.not_valid_after_utc) <= now:
            raise ValueError("Certificate has already expired")
        if to_naive_utc(cert.not_valid_before_utc) > now + timedelta(hours=24):
            warnings.append("Certificate is not valid yet (notBefore is in the future)")

        # 4. The signer is authoritative on the subject
        cert_subject = cert.subject.rfc4514_string()
        if ca.subject and cert_subject != ca.subject:
            warnings.append("Certificate subject differs from the CSR subject"
                            + _orphaned_by_subject_change(ca, cert))

        # 5. SKI (uppercase — CA convention) and effective pathLen from the cert
        new_ski = None
        try:
            ski_ext = cert.extensions.get_extension_for_oid(
                ExtensionOID.SUBJECT_KEY_IDENTIFIER
            )
            new_ski = ski_ext.value.key_identifier.hex(':').upper()
        except x509.ExtensionNotFound:
            pass
        new_path_length = None
        try:
            bc = cert.extensions.get_extension_for_oid(ExtensionOID.BASIC_CONSTRAINTS)
            new_path_length = bc.value.path_length
        except x509.ExtensionNotFound:
            pass

        # 6. Chain to the issuing CA when it is known to UCM (AKI→SKI, then
        #    issuer DN). Absence is non-blocking — the offline root may be
        #    imported later, and chain-repair re-links orphans.
        # The parent follows the rule of every certificate change (parent_confirmation.settle_parent);
        # the candidates, records of the issuer name (RFC 5280 6.1.3 (a)(4)), only word the warnings
        candidates = []
        aki_hex = authority_key_identifier_hex(cert)
        if aki_hex:
            candidates = [c for c in cas_by_ski(aki_hex, exclude_id=ca.id) if _bears_name(c, cert.issuer)]
        if not candidates:
            candidates = self_signed_first(CA.query.filter(
                CA.subject == cert.issuer.rfc4514_string(), CA.id != ca.id
            ).order_by(CA.id).all())
        from services.ca import parent_confirmation
        kept_confirmed = parent_confirmation.settle_parent(ca, cert)
        caref = None if kept_confirmed else ca.caref
        proposed = None if caref or kept_confirmed else parent_confirmation.proposal_for(cert, ca.id)
        if proposed is not None:
            # Unverifiable is not invalid: the operator may confirm this parent by hand
            warnings.append(parent_confirmation.proposal_warning(proposed))
        elif caref is None and not kept_confirmed and any(parent.crt for parent in candidates):
            warnings.append(parent_confirmation.SIGNATURE_FAILED)
        elif not candidates and not kept_confirmed:
            warnings.append(parent_confirmation.PARENT_NOT_FOUND)

        # 7. Install — on renewal, remember the certificate being replaced so
        #    the operator can revoke it at the external root
        superseded = None
        if not was_pending and ca.serial_number \
                and ca.serial_number != str(cert.serial_number):
            old_serial_int = serial_to_int(ca.serial_number)
            superseded = {
                'serial': format(old_serial_int, 'x')
                          if old_serial_int is not None else ca.serial_number,
                'valid_to': utc_isoformat(ca.valid_to),
            }
        from auth.certificate_sessions import blocked_before, close_if_now_blocked
        was_blocked = blocked_before(ca)
        # Past every refusal: the arriving key and the caller's writes join the certificate
        if arriving_prv:
            ca.prv = arriving_prv
        if before_install is not None:
            before_install(ca)
        from services.ca import previous_certs
        previous_certs.keep(ca, cert, previous_certs.CSR_RENEWAL if ca.csr else previous_certs.REINSTALLED, username)
        former = stored_certificate(ca)
        ca.crt = base64.b64encode(cert_pem).decode('utf-8')
        ca.subject = cert_subject
        ca.issuer = cert.issuer.rfc4514_string()
        ca.serial_number = str(cert.serial_number)
        ca.ski = new_ski
        # Naive UTC as the column holds it: a deferred caller reads the row before any reload
        ca.valid_from = to_naive_utc(cert.not_valid_before_utc)
        ca.valid_to = to_naive_utc(cert.not_valid_after_utc)
        ca.path_length = new_path_length
        ca.csr = None  # the outstanding CSR is fulfilled
        from services.cabf import activation as cabf_activation
        if was_pending:
            # BR 1.1: a first certificate from a CA in the mode puts it in the mode, published
            cabf_activation.flow_down_linked([ca])
        else:  # a key that came with the certificate (had_key False) publishes as one imported alone
            cabf_activation.key_arrived(ca, had_key)
        # A certificate its issuer already revoked, by its register or its served external CRL (#494), arrives revoked
        from services.ca.ca_operations import CAOperationsMixin
        leave_former_revocation(ca, cert, former)
        recorded = ca.persisted_revocation() is not None
        arrives_revoked = CAOperationsMixin.apply_persisted_revocation(ca)
        revoked_by = 'already revoked by its issuer' if recorded else "revoked by the issuer's external CRL"

        chained_here, issuer_name, revoke_reason = bool(ca.caref), cert.issuer.rfc4514_string(), ca.revoke_reason

        def installed_text(chained_later=False):
            return (
                f'External certificate installed (issuer: {issuer_name}, '
                f'chained: {chained_here or chained_later}, renewal: {not was_pending}'
                + (f", superseded serial: {superseded['serial']}" if superseded else '')
                + (f", {revoked_by}: {revoke_reason}" if arrives_revoked else '')
                + ')'
            )
        installed = installed_text()
        blocked_why = (f"their CA {ca.descr} was revoked or put on hold by its "
                       "issuer when its certificate was installed")
        if deferred is not None:
            # The caller's transaction: its commit carries the certificate and the audit entry
            db.session.flush()
            if was_pending:
                try:
                    _enable_cdp(ca)
                except Exception as e:  # noqa: BLE001 - the certificate stands without its CDP, as below
                    logger.warning(f"CDP not enabled on CA {ca.id}: {e}")
            # Chained by the caller after the install (a parent later in its batch): the entry says so
            deferred.note_audit('ca_certificate_installed', 'ca', ca.id, ca.descr, installed_text)
            deferred.after_commit(parent_confirmation.audit_dropped, ca)
            deferred.after_commit(close_if_now_blocked, ca, was_blocked, blocked_why, username=username)
            deferred.after_commit(save_ca_files, ca, cert_pem, None)
            return ca, warnings, superseded

        try:
            db.session.commit()
        except ParentGone:
            db.session.rollback()
            raise  # the parent was deleted meanwhile: the route answers 409
        except Exception as e:
            db.session.rollback()
            from utils.db_transaction import is_deadlock
            if is_deadlock(e):
                raise  # the route answers 409, try again
            logger.error(f"Failed to install certificate on CA {ca.id}: {e}", exc_info=True)
            raise ValueError("Failed to install CA certificate")

        # First activation: auto-enable CDP like create_internal_ca does
        if was_pending:
            try:
                if _enable_cdp(ca):
                    db.session.commit()
            except Exception:
                # The certificate is installed: a CDP that could not be set is not left for the audit to commit
                db.session.rollback()

        AuditService.log_ca('ca_certificate_installed', ca, installed)
        parent_confirmation.audit_dropped(ca)
        # An active CA renewed into a serial its issuer revoked or holds: the sessions under it end
        close_if_now_blocked(ca, was_blocked, blocked_why, username=username)

        save_ca_files(ca, cert_pem, None)

        return ca, warnings, superseded

    @staticmethod
    def regenerate_ca_csr(
        ca: CA,
        digest: Optional[str] = None,
        username: str = 'system',
        refuse_revoked: bool = False,
    ) -> bytes:
        """Re-issue a CA CSR from the CA's existing key (renewal, #298).

        Same-key by construction: the CSR is signed with the stored (or
        HSM-backed) private key, so the SKI stays stable across renewals.
        Subject/KeyUsage/pathLen mirror the current certificate when one is
        installed, else the outstanding CSR.

        Signed without the CA row lock (an HSM would sign under SQLite's write lock), then stored
        under it: CAChangedMeanwhile when the key or certificate it was signed from changed, CAOffline
        when the CA went offline, CADeletedDuringImport when it is gone (#504).
        """
        from services.hsm.ca_key_loader import get_ca_signing_key
        from services.import_service import (
            CADeletedDuringImport, CAChangedMeanwhile, CAOffline, ImportConflict, lock_ca_row)
        from utils.ca_profile import KU_NAME_TO_ATTR

        decided_on = (ca.prv, ca.hsm_key_id, ca.crt)
        private_key = get_ca_signing_key(ca, allow_revoked=True)  # a CSR issues nothing
        from services.compromised_keys import COMPROMISED_CA, refuse_compromised_key
        refuse_compromised_key(private_key.public_key(), COMPROMISED_CA)

        subject = None
        key_usage = None
        path_length = ca.path_length
        if ca.crt:
            cert = x509.load_pem_x509_certificate(
                base64.b64decode(ca.crt), default_backend()
            )
            subject = cert.subject
            try:
                ku = cert.extensions.get_extension_for_oid(ExtensionOID.KEY_USAGE).value
                key_usage = []
                for name, attr in KU_NAME_TO_ATTR.items():
                    if name == 'nonRepudiation':
                        continue  # alias of contentCommitment
                    try:
                        # encipher_only/decipher_only raise unless
                        # key_agreement is set — treat as absent.
                        if getattr(ku, attr):
                            key_usage.append(name)
                    except ValueError:
                        pass
            except x509.ExtensionNotFound:
                pass
            try:
                bc = cert.extensions.get_extension_for_oid(ExtensionOID.BASIC_CONSTRAINTS)
                path_length = bc.value.path_length
            except x509.ExtensionNotFound:
                pass
        elif ca.csr:
            subject = x509.load_pem_x509_csr(
                base64.b64decode(ca.csr), default_backend()
            ).subject
        if subject is None:
            raise ValueError("CA has neither a certificate nor a CSR to derive the subject from")
        from utils.request_names import refuse_copied_subject
        refuse_copied_subject(subject, 'The CA subject')

        csr_pem = TrustStoreService.generate_ca_csr(
            subject, private_key, digest=digest or _key_default_digest(private_key),
            path_length=path_length, key_usage=key_usage,
        )
        if lock_ca_row(ca.id) is None:
            raise CADeletedDuringImport('CA was deleted during the operation')
        if ca.offline:
            raise CAOffline('CA is offline; restore it before renewing')
        if refuse_revoked and ca.revoked:
            raise ImportConflict('CA is revoked; a revoked CA is not renewed')
        if (ca.prv, ca.hsm_key_id, ca.crt) != decided_on:
            raise CAChangedMeanwhile('The key or certificate of this CA changed while its request was '
                                     'being signed; try again')
        ca.csr = base64.b64encode(csr_pem).decode('utf-8')

        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            from utils.db_transaction import is_deadlock
            if is_deadlock(e):
                raise
            logger.error(f"Failed to store renewed CSR for CA {ca.id}: {e}", exc_info=True)
            raise ValueError("Failed to store renewed CSR")

        AuditService.log_ca('ca_csr_renewed', ca, f'CA CSR re-issued from existing key: {ca.descr}')
        return csr_pem
