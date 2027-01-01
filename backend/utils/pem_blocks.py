"""PEM blocks found by plain searches, each part of the text read once.

A lazy ``.*?`` between the markers reads to the end of the text for every BEGIN that nothing closes:
quadratic or worse on a file anyone may send. What is found is what those expressions found.
"""
import re
from bisect import bisect_left

_CERTIFICATE = '-----BEGIN CERTIFICATE-----', '-----END CERTIFICATE-----'
# Looked ahead: the dashes that end a label may open the next marker
_BEGIN, _END = (re.compile(rb'-----' + word + rb' ([A-Z0-9 ]+)(?=-----)') for word in (b'BEGIN', b'END'))


def certificate_blocks(data):
    """Yield the CERTIFICATE blocks of *data* (str or bytes), markers included."""
    begin, end = _CERTIFICATE if isinstance(data, str) else (m.encode() for m in _CERTIFICATE)
    start = data.find(begin)
    while start != -1:
        # A block holds something: its END is at least one character away
        stop = data.find(end, start + len(begin) + 1)
        if stop == -1:
            return
        stop += len(end)
        yield data[start:stop]
        start = data.find(begin, stop)


def private_key_span(data):
    """From the first BEGIN of *data* (bytes) to the end of its first private key, what stands before
    the key included; None without one."""
    label = b'PRIVATE KEY-----'
    start = data.find(b'-----BEGIN')
    opened = data.find(label, start + len(b'-----BEGIN'))
    end = data.find(b'-----END', opened + len(label) + 1)
    closed = data.find(label, end + len(b'-----END'))
    return None if -1 in (start, opened, end, closed) else data[start:closed + len(label)]


def labelled_blocks(data):
    """``[(label, body)]`` of the blocks of *data* (bytes) whose END repeats the label of the BEGIN."""
    ends = {}
    for match in _END.finditer(data):
        ends.setdefault(match.group(1), []).append(match.start())
    blocks, after = [], 0
    for match in _BEGIN.finditer(data):
        body = match.end() + 5
        closing = ends.get(match.group(1), ())
        at = bisect_left(closing, body)
        if match.start() < after or at == len(closing):
            continue
        blocks.append((match.group(1), data[body:closing[at]]))
        after = closing[at] + len(b'-----END ') + len(match.group(1)) + 5
    return blocks
