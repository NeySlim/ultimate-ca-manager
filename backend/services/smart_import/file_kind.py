"""How the import reads a file, by the rule of the import form (frontend/src/lib/importFile.js):
contracts/import_file_kinds.json holds the cases both sides answer."""

import base64
import re
from typing import Optional

IMPORT_EXTENSIONS = ('.pem', '.crt', '.cer', '.key', '.csr', '.p7b', '.p7c', '.der', '.p12', '.pfx')

# Bytes an editor or a transfer may leave after the DER value: spaces, tabs, line ends, zeros
_PADDING = b'\x00\t\n\r '
# What a certificate, key, CSR, PKCS#7 or PKCS#12 opens its SEQUENCE with: a version, an OID, a SEQUENCE
_FIRST_TAGS = (0x02, 0x06, 0x30)
_BARE_BASE64 = re.compile(r'[A-Za-z0-9+/]+={0,2}')


def _header(data: bytes, pos: int):
    """(header length, value length or -1 when indefinite) of the element at *pos*, None when malformed."""
    if pos + 2 > len(data):
        return None
    first = data[pos + 1]
    if first == 0x80:
        return 2, -1
    if first < 0x80:
        return 2, first
    count = first & 0x7f
    if count > 4 or pos + 2 + count > len(data):
        return None
    return 2 + count, int.from_bytes(data[pos + 2:pos + 2 + count], 'big')


def der_end(data: bytes) -> int:
    """End of the DER (or BER, indefinite length) SEQUENCE that fills *data* but for trailing padding, else 0."""
    if data[:1] != b'\x30':
        return 0
    outer = _header(data, 0)
    if not outer:
        return 0
    start, length = outer
    opening = _header(data, start)
    if not opening or data[start] not in _FIRST_TAGS:
        return 0
    if length < 0:
        return len(data) if opening[1] < 0 or start + sum(opening) <= len(data) else 0
    end = start + length
    if end > len(data):
        return 0
    pos = start
    while pos < end:
        element = _header(data, pos)
        if not element or data[pos] == 0:
            return 0
        if element[1] < 0:  # BER: an indefinite element is not sized without its content
            break
        pos += sum(element)
        if pos > end:
            return 0
    return 0 if data[end:].strip(_PADDING) else end


def _decode_text(data: bytes) -> str:
    """UTF-16 when the byte order mark says so, else UTF-8, an invalid byte replaced."""
    encoding = {b'\xff\xfe': 'utf-16-le', b'\xfe\xff': 'utf-16-be'}.get(data[:2], 'utf-8')
    return data.decode(encoding, 'replace').removeprefix('\ufeff')


def import_text(extension: str, data: bytes) -> Optional[str]:
    """The `content` the import form would send for a file, None for one it refuses."""
    end = der_end(data)
    if end:
        label = 'PKCS12' if extension in ('.p12', '.pfx') else 'BINARY DATA'
        return f'-----BEGIN {label}-----\n{base64.b64encode(data[:end]).decode()}\n-----END {label}-----'
    text = _decode_text(data)
    if '-----BEGIN' in text:
        return text
    # DER saved as base64 without a header, which the parser decodes
    bare = re.sub(r'\s+', '', text)
    if len(bare) >= 20 and len(bare) % 4 == 0 and _BARE_BASE64.fullmatch(bare):
        return bare
    return None
