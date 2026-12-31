"""The PEM blocks of a text, read in one pass.

A lazy ``.*?`` between the markers reads to the end of the text for every BEGIN that nothing closes:
quadratic on a file anyone may send.
"""
import re
from typing import NamedTuple

# Bounded, and never across another armour line: each marker costs a constant
_LABEL = rb'((?:(?!-----)[ -~]){1,64})-----'
_BEGIN, _END = re.compile(rb'-----BEGIN ' + _LABEL), re.compile(rb'-----END ' + _LABEL)
CERTIFICATE = b'CERTIFICATE'


class PemBlock(NamedTuple):
    label: bytes
    body: bytes
    text: bytes  # from BEGIN to the next END, whatever its label
    closed: bool  # whether that END repeats the label


def is_certificate(label):
    return label == CERTIFICATE


def is_private_key(label):
    return label == b'PRIVATE KEY' or label.endswith(b' PRIVATE KEY')


def pem_blocks(data, wanted=lambda label: True):
    """Yield each PemBlock of *data* (bytes) whose label *wanted* accepts, up to the first one without an END."""
    begin = _BEGIN.search(data)
    while begin is not None:
        at = begin.end()
        if wanted(begin.group(1)):
            end = _END.search(data, at)
            if end is None:
                return
            yield PemBlock(begin.group(1), data[at:end.start()], data[begin.start():end.end()],
                           end.group(1) == begin.group(1))
            at = end.end()
        begin = _BEGIN.search(data, at)
