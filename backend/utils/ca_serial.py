"""Certificates whose serial is zero or negative (RFC 5280 §4.1.2.2).

"Non-conforming CAs may issue certificates with serial numbers that are negative or zero.
Certificate users SHOULD be prepared to gracefully handle such certificates." The serial is read
from the DER here, without cryptography, so the answer survives a release that refuses to load them.
"""
import base64
import binascii
import logging
import threading
import warnings
from typing import Optional

logger = logging.getLogger(__name__)

RFC_REFERENCE = 'RFC 5280 §4.1.2.2'
_WARNING_TEXT = r"Parsed a serial number which wasn't positive"

_noted = set()
_noted_lock = threading.Lock()


def quiet_serial_warnings():
    """Silence cryptography's warning on these serials for the whole process, whatever the certificate
    (catch_warnings is not thread-safe, so it cannot be scoped to the CA readers); note_ca logs
    at most one line per CA and process, when the CA is read."""
    try:
        from cryptography.utils import CryptographyDeprecationWarning
    except ImportError:  # pragma: no cover - cryptography is a hard dependency
        return
    warnings.filterwarnings('ignore', message=_WARNING_TEXT, category=CryptographyDeprecationWarning)


quiet_serial_warnings()


def _header(der: bytes, at: int):
    """(tag, start of content, end of content) of the TLV at *at*; ValueError when truncated."""
    tag, first = der[at], der[at + 1]
    at += 2
    if first & 0x80:
        count = first & 0x7F
        if not 0 < count <= 4:
            raise ValueError('unsupported length')
        length, at = int.from_bytes(der[at:at + count], 'big'), at + count
    else:
        length = first
    if at + length > len(der):
        raise ValueError('truncated')
    return tag, at, at + length


def serial_of_der(der: bytes) -> Optional[int]:
    """The serial of a DER certificate (two's complement, so it may be negative), None when unreadable."""
    try:
        tag, cert_start, _ = _header(der, 0)
        if tag != 0x30:
            return None
        tag, tbs_start, _ = _header(der, cert_start)
        if tag != 0x30:
            return None
        tag, start, end = _header(der, tbs_start)
        if tag == 0xA0:  # [0] EXPLICIT version
            tag, start, end = _header(der, end)
        if tag != 0x02 or end == start:
            return None
        return int.from_bytes(der[start:end], 'big', signed=True)
    except (IndexError, ValueError):
        return None


def der_of_stored(value) -> Optional[bytes]:
    """DER of a certificate column (base64 of PEM, PEM or DER), None when it holds none."""
    if not value:
        return None
    data = value.encode() if isinstance(value, str) else bytes(value)
    if b'-----BEGIN' not in data:
        try:
            decoded = base64.b64decode(data, validate=False)
        except (binascii.Error, ValueError):
            return None
        if b'-----BEGIN' not in decoded:
            return decoded
        data = decoded
    lines = data.strip().splitlines()
    try:
        begin = next(i for i, line in enumerate(lines) if line.startswith(b'-----BEGIN'))
        end = next(i for i, line in enumerate(lines) if i > begin and line.startswith(b'-----END'))
        return base64.b64decode(b''.join(lines[begin + 1:end]))
    except (StopIteration, binascii.Error, ValueError):
        return None


def stored_serial(value) -> Optional[int]:
    der = der_of_stored(value)
    return serial_of_der(der) if der else None


def is_non_positive(value) -> bool:
    """Whether the stored certificate's serial is zero or negative."""
    serial = stored_serial(value)
    return serial is not None and serial <= 0


def note_ca(ca, serial: int):
    """One journal line per CA and per process, however often the CA is read."""
    key = (ca.id, serial)
    with _noted_lock:
        if key in _noted:
            return
        _noted.add(key)
    logger.warning("CA %s (#%s) has a certificate serial of %s, which %s forbids: "
                   "reissue it with a positive serial", ca.descr, ca.id, serial, RFC_REFERENCE)
