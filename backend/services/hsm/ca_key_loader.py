"""
CA Signing Key Loader.

Returns a usable signing key for a CA — either a real cryptography
``PrivateKey`` (loaded and decrypted from ``ca.prv``) or an HSM-backed
wrapper (when ``ca.hsm_key_id`` is set) that delegates to the HSM provider.

Use this everywhere you previously did::

    pem = load_pem_bytes(ca.prv, context=f"CA {ca.id}")
    private_key = serialization.load_pem_private_key(pem, password=None,
                                                     backend=default_backend())

so HSM-backed CAs work transparently.
"""

from __future__ import annotations

import logging

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization

from services.hsm.base_provider import HsmWrongKey
from services.hsm.hsm_private_key import (
    HsmECPrivateKey,
    HsmRSAPrivateKey,
    load_hsm_private_key,
    is_hsm_private_key,
)
from cryptography.hazmat.primitives.asymmetric import rsa

from utils.key_codec import load_pem_bytes, refuse_eddsa_key
from utils.signing_hash import PssBoundRSAKey
from utils.signature_watch import loading_key, watched
from services.cabf.gate import gate_ca_key
from services.compromised_keys import guard

logger = logging.getLogger(__name__)


def get_ca_signing_key(ca, *, allow_revoked: bool = False, prv=None):
    """Return a signing key usable with ``cryptography``'s builders.

    For HSM-backed CAs returns an :class:`HsmRSAPrivateKey` /
    :class:`HsmECPrivateKey` / ``HsmMLDSAPrivateKey`` wrapper.  Otherwise
    returns the real private key decoded from ``ca.prv``.

    Raises :class:`ValueError` if neither key source is available, or when
    the CA (or an ancestor) is revoked (#343): every issuance path loads the
    key here, so a revoked CA signs nothing new. Serving its existing CRL
    stays possible with ``allow_revoked=True``. *prv*, a key arriving for a CA that holds
    none, is loaded instead of ``ca.prv`` without being written to the record.
    The key certifies no key revoked as compromised (``services.compromised_keys``).
    An issuance rehearsed or checked for its approver gets a watched key (``utils.signature_watch``).
    """
    if ca is None:
        raise ValueError("CA is required")

    if not allow_revoked and getattr(ca, 'revoked_in_chain', False):
        # ACME reads 'can no longer sign' as a server fault
        from utils.signing_ca import chain_refusal
        revoked = f"CA '{getattr(ca, 'descr', ca)}' is revoked and can no longer sign"
        raise ValueError(chain_refusal(ca, revoked) or revoked)  # the chain may change between two reads

    scheme = getattr(ca, 'signature_scheme', None)
    if getattr(ca, 'hsm_key_id', None):
        # Refused on load as a software key is (HsmService.sign still refuses on its own): before
        # loading when a public key is cached, and by label when a module cannot load it
        _refuse_hsm_key_in_fips_mode(ca.hsm_key_id, cached_only=True)
        with loading_key():
            try:
                key = load_hsm_private_key(ca.hsm_key_id)
            except (ValueError, UnsupportedAlgorithm):
                # UnsupportedAlgorithm: a curve the module cannot build, not a ValueError
                _refuse_hsm_key_in_fips_mode(ca.hsm_key_id)
                raise
        _refuse_hsm_key_in_fips_mode(ca.hsm_key_id)
        _refuse_foreign_hsm_key(ca, key)
        return watched(guard(gate_ca_key(ca, bind_signature_scheme(key, scheme))))

    prv = prv or ca.prv
    if not prv:
        raise ValueError(
            f"CA {getattr(ca, 'refid', ca)} has no signing key "
            "(neither local nor HSM)"
        )

    with loading_key():
        pem = load_pem_bytes(prv, context=f"CA {getattr(ca, 'refid', ca.id)}")
        refuse_eddsa_key(pem, f"CA '{getattr(ca, 'descr', None) or getattr(ca, 'refid', ca.id)}'")
        key = serialization.load_pem_private_key(pem, password=None, backend=default_backend())
    return watched(guard(gate_ca_key(ca, bind_signature_scheme(key, scheme))))


def _refuse_foreign_hsm_key(ca, key) -> None:
    """HsmWrongKey when the record of the HSM key no longer holds the CA certificate's key: a sync can
    replace it by another that the token lists under the same name."""
    import base64
    from cryptography import x509
    from utils.cert_issuer import private_key_matches
    if not getattr(ca, 'crt', None):
        return  # pending: its certificate is still to be signed
    if not private_key_matches(key, x509.load_pem_x509_certificate(base64.b64decode(ca.crt))):
        from services.hsm.provider_guard import noted
        error = HsmWrongKey(f"The key in the module is not the key of this CA: CA '{ca.descr}' signs nothing")
        logger.error("%s", error)
        raise noted(error)


def _refuse_hsm_key_in_fips_mode(hsm_key_id, cached_only: bool = False) -> None:
    # Never asks the provider: the load fetches the public key, and a failed load has none
    from models import db
    from models.hsm import HsmKey
    from services.hsm import HsmService
    key = db.session.get(HsmKey, hsm_key_id)
    if key is None or (cached_only and not key.public_key_pem):
        return
    HsmService.refuse_signing_in_fips_mode(key, fetch=False)


def bind_signature_scheme(key, scheme):
    """*key*, bound to RSA-PSS when *scheme* is 'pss' and the key is RSA.

    Every signature it then makes must be PSS: the builders read the scheme
    through ``rsa_padding_for``, and a v1.5 request is refused.
    """
    if scheme != 'pss' or not isinstance(key, rsa.RSAPrivateKey) or isinstance(key, PssBoundRSAKey):
        return key
    if is_hsm_private_key(key):
        key.signature_scheme = 'pss'
        return key
    return PssBoundRSAKey(key)


__all__ = [
    'bind_signature_scheme',
    'get_ca_signing_key',
    'is_hsm_private_key',
    'load_hsm_private_key',
    'HsmRSAPrivateKey',
    'HsmECPrivateKey',
]
