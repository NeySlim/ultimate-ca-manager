"""What a CA key is about to sign, read before it is signed.

``get_ca_signing_key`` hands out a watched key inside one of these blocks, so what an approver reads
comes from the issuance itself: ``rehearsal`` runs it up to its signature and signs nothing,
``expecting`` lets it sign only the certificates that were read.
"""
import contextvars
import logging
from contextlib import contextmanager

from asn1crypto import core, x509 as asn1_x509
from cryptography import x509
from sqlalchemy import event
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
_WATCH = contextvars.ContextVar('signature_watch', default=None)
_REHEARSAL = object()
_NOTHING_READ = object()


class Rehearsed(BaseException):
    """The issuance reached its signature. A BaseException: no ``except Exception`` on the way goes on."""

    def __init__(self, certificate):
        super().__init__('Rehearsed')
        self.certificate = certificate


class NotAsRead(BaseException):
    """The certificate about to be signed is not one that was read; nothing was signed."""

    def __init__(self, certificate):
        super().__init__('The certificate is not the one that was read')
        self.certificate = certificate


class RehearsalWrote(BaseException):
    """An issuance commits before it signs: it cannot be rehearsed."""


def rehearsing() -> bool:
    return _WATCH.get() is _REHEARSAL


@contextmanager
def rehearsal():
    """Inside the block an issuance raises :class:`Rehearsed` where it would sign; nothing is committed."""
    token = _WATCH.set(_REHEARSAL)
    try:
        yield
    finally:
        _WATCH.reset(token)


@contextmanager
def expecting(as_read):
    """Inside the block a CA key signs a certificate only when *as_read* (a certificate -> bool) says so,
    none at all when it is None: nothing could be read."""
    token = _WATCH.set(as_read or _NOTHING_READ)
    try:
        yield
    finally:
        _WATCH.reset(token)


@event.listens_for(Session, 'before_commit')
def _nothing_committed(session):
    if rehearsing() and not session.in_nested_transaction():
        raise RehearsalWrote('An issuance rehearsed for its approver tried to commit')


@event.listens_for(Session, 'do_orm_execute')
def _no_row_locked(state):
    """A reading waits for no other transaction, and makes none wait."""
    if rehearsing() and state.is_select and state.statement._for_update_arg is not None:
        unlocked = state.statement._generate()
        unlocked._for_update_arg = None
        state.statement = unlocked


class SigningKeyUnavailable(Exception):
    """The key of a CA did not load while an approver read or decided: the library's words are for the logs."""

    def __init__(self):
        super().__init__('The signing key of the CA cannot be loaded')


@contextmanager
def loading_key():
    """Around the load of a CA key: inside a watch, what a library says of it stays in the logs."""
    from fips_mode import FipsRestricted
    try:
        yield
    except FipsRestricted:
        raise
    except Exception as e:
        if _WATCH.get() is None:
            raise
        logger.error('The signing key of a CA cannot be loaded: %s', e, exc_info=True)
        raise SigningKeyUnavailable() from None


def watched(key):
    """*key*, watched inside ``rehearsal`` and ``expecting``; itself elsewhere."""
    return key if _WATCH.get() is None else _WatchedKey(key)


def refuse_unread():
    """NotAsRead when nothing could be read: whatever is prepared from here on would never be signed."""
    if _WATCH.get() is _NOTHING_READ:
        raise NotAsRead(None)


class _WatchedKey:
    """Stands for the key it holds, its type included, and looks at what it signs."""

    def __init__(self, key):
        self._watched_key = key

    @property
    def __class__(self):
        return self._watched_key.__class__  # of the key itself, however many layers it has

    def __getattr__(self, name):
        if name == '_watched_key':
            raise AttributeError(name)
        return getattr(self._watched_key, name)

    def sign(self, data, *args, **kwargs):
        watch = _WATCH.get()
        if watch is not None:
            certificate = _certificate_of(data)
            if watch is _REHEARSAL:
                if certificate is None:
                    raise RehearsalWrote('An issuance rehearsed for its approver tried to sign something else')
                self._inspected(data, *args, **kwargs)  # what the CA/Browser Forum mode refuses is read too
                raise Rehearsed(certificate)
            if certificate is not None and watch is _NOTHING_READ:
                self._inspected(data, *args, **kwargs)  # its refusal may be why: told with its violations
                raise NotAsRead(certificate)
            if certificate is not None and not watch(certificate):
                raise NotAsRead(certificate)
        return self._watched_key.sign(data, *args, **kwargs)

    def _inspected(self, data, *args, **kwargs):
        inspect = getattr(self._watched_key, 'cabf_inspect', None)
        if inspect is not None:
            inspect(data, *args, **kwargs)

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self


def _certificate_of(data):
    """The certificate whose TBSCertificate *data* is, unsigned; None for a CRL or an OCSP response."""
    data = bytes(data)
    outer = core.Sequence.load(data) if data[:1] == b'\x30' else None
    if outer is None or outer.contents[:1] != b'\xa0':  # [0] version: a v3 TBSCertificate alone starts so
        return None
    algorithm = asn1_x509.TbsCertificate.load(data)['signature'].dump()
    content = data + algorithm + b'\x03\x02\x00\x00'  # a BIT STRING of one zero byte
    size = len(content)
    length = size.to_bytes((size.bit_length() + 7) // 8, 'big')
    head = bytes([0x30, size]) if size < 0x80 else bytes([0x30, 0x80 | len(length)]) + length
    return x509.load_der_x509_certificate(head + content)
