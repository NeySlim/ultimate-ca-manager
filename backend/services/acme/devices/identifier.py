"""The ``permanent-identifier`` ACME identifier: its syntax, its SAN form, how it is logged."""
import json
import re
from typing import Any, Optional, Tuple

from asn1crypto import core
from cryptography import x509

TYPE = 'permanent-identifier'
PERMANENT_IDENTIFIER_OID = x509.ObjectIdentifier('1.3.6.1.5.5.7.8.3')  # id-on-permanentIdentifier (RFC 4043)
MAX_BYTES = 255

# assigner-value, draft-ietf-acme-device-attest §3.1
_COMPONENT = r'(?:0|[1-9][0-9]*)'
_ASSIGNER = re.compile(rf'(?:[01]\.[1-3]?[0-9]|2\.{_COMPONENT})(?:\.{_COMPONENT})*')


class _PermanentIdentifier(core.Sequence):
    _fields = [('identifier_value', core.UTF8String, {'optional': True}),
               ('assigner', core.ObjectIdentifier, {'optional': True})]


def order_problem(identifiers: Any) -> Optional[Tuple[str, str]]:
    """``(ACME error type, detail)`` of the identifiers of a device account's newOrder; None when
    they are one permanent-identifier UCM can attest (syntax only: the list is judged later)."""
    if not isinstance(identifiers, list) or len(identifiers) != 1:
        return 'malformed', 'A device order names exactly one permanent-identifier'
    identifier = identifiers[0]
    if not isinstance(identifier, dict) or 'type' not in identifier or 'value' not in identifier:
        return 'malformed', 'Valid identifier required'
    if identifier['type'] != TYPE:
        return 'unsupportedIdentifier', 'A device account orders a permanent-identifier only'
    value = identifier['value']
    try:
        size = len(value.encode('utf-8')) if isinstance(value, str) else 0
    except UnicodeEncodeError:
        size = 0  # a lone surrogate is not UTF-8
    if not size:
        return 'malformed', 'A permanent-identifier value is a UTF-8 string of one character or more'
    device, slash, assigner = value.partition('/')
    if not device or (slash and not _ASSIGNER.fullmatch(assigner)):
        return 'malformed', 'Malformed permanent-identifier value (draft-ietf-acme-device-attest section 3.1)'
    if slash:
        return 'rejectedIdentifier', 'A permanent-identifier with an assigner is not supported'
    if size > MAX_BYTES:
        return 'rejectedIdentifier', f'A permanent-identifier is at most {MAX_BYTES} bytes'
    return None


def loggable(value: Any, limit: int = 64) -> str:
    """A client's value for the logs and the audit: ASCII, escaped, quoted, truncated."""
    text = value if isinstance(value, str) else repr(value)
    return json.dumps(text[:limit]) + ('...' if len(text) > limit else '')


def permanent_identifier_name(identifier: str) -> x509.OtherName:
    """The SAN entry of *identifier*: PermanentIdentifier with identifierValue alone (RFC 4043)."""
    return x509.OtherName(PERMANENT_IDENTIFIER_OID,
                          _PermanentIdentifier({'identifier_value': identifier}).dump())


def identifier_of(name: x509.GeneralName) -> Optional[str]:
    """The identifier a SAN entry holds when it is a PermanentIdentifier without an assigner."""
    if not isinstance(name, x509.OtherName) or name.type_id != PERMANENT_IDENTIFIER_OID:
        return None
    try:
        held = _PermanentIdentifier.load(name.value, strict=True)
        return held['identifier_value'].native if held['assigner'].native is None else None
    except (ValueError, TypeError):
        return None
