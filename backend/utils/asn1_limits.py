"""Bounds on what asn1crypto reads, installed with the ``utils`` package, so before any message is parsed.

asn1crypto accumulates a long tag number and each arc of an OBJECT IDENTIFIER in an integer without a bound:
the square of their length, minutes for one megabyte. It also walks an indefinite-length value element by element
at every level. Each is refused with ValueError, as any DER it cannot read."""
import threading

from asn1crypto import core, parser

MAX_TAG_OCTETS = 5  # a tag number below 2^35; X.509, CMS and OCSP stop at 30, in the first octet
MAX_OID_OCTETS = 1024
# Chunks of the indefinite-length values an exporter writes: 1000 bytes each or more, so 5 MB fit several times
MAX_INDEFINITE_ELEMENTS = 20_000

_parse, _dotted = parser._parse, core.ObjectIdentifier.dotted.fget
_scan = threading.local()


def _bounded_parse(encoded_data, data_len, pointer=0, lengths_only=False, depth=0):
    head = encoded_data[pointer:pointer + 1 + MAX_TAG_OCTETS]
    if len(head) > MAX_TAG_OCTETS and head[0] & 0x1f == 0x1f and min(head[1:]) & 0x80:
        raise ValueError('ASN.1 tag number too large')
    if not depth:
        _scan.left = MAX_INDEFINITE_ELEMENTS
    else:
        _scan.left -= 1
        if _scan.left < 0:
            raise ValueError('Too many elements in an indefinite-length ASN.1 value')
    return _parse(encoded_data, data_len, pointer, lengths_only, depth)


def _bounded_dotted(self):
    if self._dotted is None and len(self.contents or b'') > MAX_OID_OCTETS:
        raise ValueError('ASN.1 object identifier too long')
    return _dotted(self)


def install():
    parser._parse = core._parse = _bounded_parse
    core.ObjectIdentifier.dotted = property(_bounded_dotted, doc=core.ObjectIdentifier.dotted.__doc__)


install()
