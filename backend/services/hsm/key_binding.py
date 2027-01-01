"""The key of the HSM that backs a CA signs through that CA only, and is not deleted.

Several ``hsm_keys`` rows may name one key of the token (two providers on one token): they are told
by their public key, and count as one.
"""
import base64

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization

from models import CA, db
from models.hsm import HsmKey, HsmProvider, _json_or_none
from utils.foreign_algorithms import spki_der


class HsmKeyBound(ValueError):
    """The key backs a CA, or cannot be told from one that does (409)."""


def _of_key(pem):
    try:
        return serialization.load_pem_public_key(pem.encode()).public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    except (AttributeError, ValueError, UnsupportedAlgorithm):
        return None


def _of_ca(crt, csr=None):
    """Of its certificate, or of its request while it has none."""
    try:
        return spki_der(x509.load_pem_x509_certificate(base64.b64decode(crt)) if crt
                        else x509.load_pem_x509_csr(base64.b64decode(csr or '')))
    except ValueError:
        return None


def _bound():
    """(CA, its key row, that row's provider) for every CA on an HSM key."""
    return (db.session.query(CA, HsmKey, HsmProvider).join(HsmKey, CA.hsm_key_id == HsmKey.id)
            .join(HsmProvider, HsmKey.provider_id == HsmProvider.id).order_by(CA.id).all())


def _same_key(spki, ca, row):
    return spki is not None and spki in (_of_key(row.public_key_pem), _of_ca(ca.crt, ca.csr))


def _name(ca):
    return f"X.509 CA '{ca.descr or ''}'"


def token_key_holders(key):
    """Names of the CAs on *key*, or on another row that names the same key of the token.

    A row whose public key was never read is read now, and an HsmError goes up: what cannot be told
    from the key of a CA is not used."""
    from services.hsm import HsmService
    bound = _bound()
    held = [ca for ca, row, _provider in bound if row.id == key.id]
    if not held and bound and key.key_type == 'asymmetric':
        spki = _of_key(HsmService.get_public_key(key.id))
        held = [ca for ca, row, _provider in bound if _same_key(spki, ca, row)]
    return [_name(ca) for ca in held]


def _on_the_same_service(provider):
    """(CA, its key row, its provider, provider class) for the CAs whose key *provider* could reach: two types
    name their keys in ways that do not compare, unless one is the other."""
    from services.hsm import HsmService
    kind = HsmService._provider_registry.get(provider.type)
    for ca, row, other in _bound():
        other_kind = HsmService._provider_registry.get(other.type)
        if kind and other_kind and (issubclass(kind, other_kind) or issubclass(other_kind, kind)):
            yield ca, row, other, kind


def refuse_erasure_of_name(provider, key_identifier):
    """HsmKeyBound when deleting *key_identifier* through *provider* takes, or may take, the key of a CA."""
    config = _json_or_none(provider.config) or {}
    for ca, row, other, kind in _on_the_same_service(provider):
        goes = kind.erases_too(key_identifier, config, row.key_identifier, _json_or_none(other.config) or {})
        if goes:
            raise HsmKeyBound(f"Cannot delete key: the module would delete the key of the {_name(ca)} with it")
        if goes is None:
            raise HsmKeyBound(f"Cannot delete key: UCM cannot tell it from the key of the {_name(ca)}, which has the "
                              "same name. If it is another key, delete it with the tools of the module, then sync the keys")


def refuse_erasure(key, just_made=False):
    """HsmKeyBound unless the module can delete *key* without the key of a CA. The module says which key it is
    by now, except for one the caller has *just_made*. Returns what reads the CAs again, to call right before
    the deletion: the module may take seconds to answer."""
    from services.hsm import HsmService
    from services.hsm.base_provider import HsmConnectionError, HsmError
    refuse_erasure_of_name(key.provider, key.key_identifier)
    if just_made or key.key_type != 'asymmetric' or not list(_on_the_same_service(key.provider)):
        return lambda: _refuse_bound(key, None, just_made)
    try:
        with HsmService._get_provider_instance(key.provider) as hsm:
            spki = _of_key(hsm.get_public_key(key.key_identifier))
    except HsmConnectionError:
        raise
    except HsmError:
        spki = None
    if spki is None:
        raise HsmKeyBound("Cannot delete key: the module gives no public key for it, and UCM cannot tell it from the key "
                          "of a CA. Sync the keys if it is gone, else delete it with the tools of the module")
    return lambda: _refuse_bound(key, spki)


def _refuse_bound(key, spki, just_made=False):
    """HsmKeyBound when, by the CAs stored now, *key* (public key *spki*, None when the module was not asked)
    is the key of one or goes with it."""
    refuse_erasure_of_name(key.provider, key.key_identifier)
    others = [] if just_made else list(_on_the_same_service(key.provider))
    if others and spki is None and key.key_type == 'asymmetric':
        raise HsmKeyBound("Cannot delete key: a CA was created on this HSM meanwhile. Try again")
    held = [_name(ca) for ca, row, _provider, _kind in others if row.id == key.id or _same_key(spki, ca, row)]
    if held:
        raise HsmKeyBound(f"Cannot delete key: in the module, it is the key of the {summary(held)}")


def summary(names, limit=5):
    """'A, B (+2 more)' for a refusal message."""
    more = '' if len(names) <= limit else f' (+{len(names) - limit} more)'
    return ', '.join(names[:limit]) + more
