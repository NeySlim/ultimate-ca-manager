"""What a gated key cannot read in the bytes it signs, set by the issuing path (#483)."""
from __future__ import annotations

import contextvars
from contextlib import contextmanager

from cryptography.hazmat.primitives import serialization

_GENERATED = contextvars.ContextVar('cabf_ucm_generated_keys', default=frozenset())
_NOTICES = contextvars.ContextVar('cabf_notices', default=None)


def spki_der(public_key) -> bytes:
    return public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


@contextmanager
def ucm_generated_keys(*public_keys):
    """Inside the block, a certificate for one of these keys is one for a key UCM generated; each is
    kept in generated_keys, so a later request for it is refused too (BR 6.1.1.3): with the certificate
    (``generated_keys_here``, read by next_ca_serial), else at the end of the block."""
    keys = [k for k in public_keys if k is not None]
    token = _GENERATED.set(_GENERATED.get() | {spki_der(k) for k in keys})
    try:
        yield
    finally:
        _GENERATED.reset(token)
    _remember(keys)


def _remember(public_keys) -> None:
    """At the end of the block, so after the signatures and the CT logs called inside it, which may take
    long: a write before them would hold the database (SQLite) or a connection meanwhile."""
    try:
        from flask import has_app_context
    except Exception:  # noqa: BLE001
        return
    from utils.signature_watch import rehearsing
    if not has_app_context() or rehearsing():
        return
    from models.generated_key import key_generated_by_ucm, remember_generated_key
    for key in public_keys:
        if not key_generated_by_ucm(key):
            remember_generated_key(key)


def generated_keys_here() -> frozenset:
    return _GENERATED.get()


def is_ucm_generated(spki: bytes) -> bool:
    return spki in _GENERATED.get()


@contextmanager
def collect_notices(into=None):
    """Notices (SHOULD-level findings) of the signatures made inside the block, appended to *into*."""
    sink = into if into is not None else []
    token = _NOTICES.set(sink)
    try:
        yield sink
    finally:
        _NOTICES.reset(token)


def record_notices(notices) -> None:
    sink = _NOTICES.get()
    if sink is not None:
        for notice in notices:
            text = str(notice)
            if text not in sink:
                sink.append(text)


_CAA_CHECKED = contextvars.ContextVar('cabf_caa_checked', default=frozenset())


@contextmanager
def caa_checked(*names):
    """Inside the block, CAA was already checked strictly for these DNS names (ACME, with its
    accounturi and validationmethods, RFC 8657): the gate does not check them again."""
    token = _CAA_CHECKED.set(_CAA_CHECKED.get() | {n.lower().rstrip('.') for n in names if n})
    try:
        yield
    finally:
        _CAA_CHECKED.reset(token)


def is_caa_checked(name: str) -> bool:
    return name.lower().rstrip('.') in _CAA_CHECKED.get()


_EXPLICIT_VALIDITY = contextvars.ContextVar('cabf_explicit_validity', default=False)


@contextmanager
def requested_validity(explicit: bool = True):
    """Inside the block, the duration was asked by the requester (form, API): a CA in the mode
    refuses it beyond the maximum instead of capping it (BR 6.3.2)."""
    token = _EXPLICIT_VALIDITY.set(bool(explicit))
    try:
        yield
    finally:
        _EXPLICIT_VALIDITY.reset(token)


def validity_is_explicit() -> bool:
    return _EXPLICIT_VALIDITY.get()
