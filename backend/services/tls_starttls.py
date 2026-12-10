"""STARTTLS negotiation shared by the discovery probe and the SSL checker (#496).

On a connected TCP socket, ``negotiate`` runs the cleartext exchange that asks the server to
start TLS (SMTP, IMAP, POP3, LDAP, FTP), then hands the socket back for the TLS handshake.
Nothing is sent beyond the capability query and the STARTTLS command: no credentials, ever.
"""
import re
import socket
import time

PROTOCOLS = ('auto', 'tls', 'smtp', 'imap', 'pop3', 'ldap', 'ftp')
STARTTLS_PROTOCOLS = ('smtp', 'imap', 'pop3', 'ldap', 'ftp')
# The ports `auto` reads as a STARTTLS service; any other port is direct TLS, as before #496
AUTO_PORTS = {25: 'smtp', 587: 'smtp', 143: 'imap', 110: 'pop3', 389: 'ldap', 21: 'ftp'}
LABELS = {'smtp': 'SMTP', 'imap': 'IMAP', 'pop3': 'POP3', 'ldap': 'LDAP', 'ftp': 'FTP'}

# Bounds on what a server may send before TLS: one line, all lines, all bytes
MAX_LINE = 2048
MAX_LINES = 64
MAX_BYTES = 16384
LDAP_MAX_MESSAGE = 4096

_EHLO_NAME = re.compile(r'^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+$')
_NEUTRAL_EHLO = 'ucm.invalid'


class StartTLSError(Exception):
    """The server did not let TLS start: not offered, refused, or an answer out of protocol.
    The message names the protocol and at most a reply code, never the server's own text."""

    def __init__(self, protocol, reason, message):
        super().__init__(message)
        self.protocol = protocol
        self.reason = reason  # not_offered | refused | malformed | closed | too_long


def normalize_protocol(value):
    """'auto' for None or empty, the lower-cased name when known; ValueError otherwise."""
    if value is None or value == '':
        return 'auto'
    if not isinstance(value, str) or value.strip().lower() not in PROTOCOLS:
        raise ValueError(f"protocol must be one of: {', '.join(PROTOCOLS)}")
    return value.strip().lower()


def resolve_protocol(protocol, port):
    """The protocol a connection to ``port`` uses: the manual choice, or for `auto` the
    STARTTLS service of a known port, else 'tls' (direct)."""
    protocol = normalize_protocol(protocol)
    if protocol == 'auto':
        return AUTO_PORTS.get(int(port), 'tls')
    return protocol


def _ehlo_name():
    try:
        from config.settings import Config
        name = str(getattr(Config, 'FQDN', '') or '')
    except Exception:
        name = ''
    return name if _EHLO_NAME.match(name) else _NEUTRAL_EHLO


class _Reader:
    """Reads the cleartext replies under the absolute deadline and the byte bounds."""

    def __init__(self, sock, protocol, deadline, clock):
        self.sock, self.protocol, self.deadline, self.clock = sock, protocol, deadline, clock
        self.buf = b''
        self.total = 0
        self.lines = 0

    def _fail(self, reason, what):
        raise StartTLSError(self.protocol, reason, f'{LABELS[self.protocol]} STARTTLS: {what}')

    def _fill(self):
        remaining = self.deadline - self.clock()
        if remaining <= 0:
            raise socket.timeout(f'{LABELS[self.protocol]} STARTTLS negotiation timed out')
        self.sock.settimeout(remaining)
        chunk = self.sock.recv(min(4096, MAX_BYTES - self.total + 1))
        if not chunk:
            self._fail('closed', 'the server closed the connection')
        self.total += len(chunk)
        if self.total > MAX_BYTES:
            self._fail('too_long', 'the server sent too much data before TLS')
        self.buf += chunk

    def line(self):
        while b'\n' not in self.buf:
            if len(self.buf) > MAX_LINE:
                self._fail('too_long', 'a reply line is too long')
            self._fill()
        line, _, self.buf = self.buf.partition(b'\n')
        if len(line) > MAX_LINE:
            self._fail('too_long', 'a reply line is too long')
        self.lines += 1
        if self.lines > MAX_LINES:
            self._fail('too_long', 'the server sent too many reply lines')
        return line.rstrip(b'\r')

    def exactly(self, count):
        while len(self.buf) < count:
            self._fill()
        data, self.buf = self.buf[:count], self.buf[count:]
        return data

    def nothing_left(self):
        # Bytes after the go-ahead would be read as TLS: a server, or someone on the path,
        # injecting cleartext there is refused (the STARTTLS injection of CVE-2011-0411)
        if self.buf:
            self._fail('malformed', 'unexpected data after the STARTTLS reply')


def _send(sock, data):
    sock.sendall(data)


def _not_offered(protocol):
    return StartTLSError(protocol, 'not_offered', f'the server does not offer STARTTLS on {LABELS[protocol]}')


def _refused(protocol, code):
    return StartTLSError(protocol, 'refused', f'the server refused STARTTLS on {LABELS[protocol]} ({code})')


def _malformed(protocol, what='unexpected reply'):
    return StartTLSError(protocol, 'malformed', f'{LABELS[protocol]} STARTTLS: {what}')


def _code_reply(reader, protocol):
    """A reply of three-digit lines, ``ddd-`` continuing and ``ddd `` ending (RFC 5321 4.2.1,
    RFC 959 4.2: the lines between may be free text in FTP). Returns (code, texts)."""
    first = reader.line()
    code = first[:3]
    if len(code) != 3 or not code.isdigit() or first[3:4] not in (b'', b' ', b'-'):
        raise _malformed(protocol)
    texts = [first[4:]]
    if first[3:4] == b'-':
        while True:
            line = reader.line()
            if line[:3] == code and line[3:4] in (b' ', b''):
                texts.append(line[4:])
                break
            if protocol == 'smtp' and (line[:3] != code or line[3:4] != b'-'):
                raise _malformed(protocol)
            texts.append(line[4:] if line[:3] == code else line)
    return code.decode('ascii'), texts


def _smtp(sock, reader):
    code, _ = _code_reply(reader, 'smtp')
    if code != '220':
        raise _refused('smtp', code)
    _send(sock, f'EHLO {_ehlo_name()}\r\n'.encode('ascii'))
    code, texts = _code_reply(reader, 'smtp')
    if code != '250':
        raise _refused('smtp', code)
    # The first line greets; each following line is a keyword and its parameters (RFC 5321 4.1.1.1)
    if not any(t.split()[:1] and t.split()[0].upper() == b'STARTTLS' for t in texts[1:]):
        raise _not_offered('smtp')
    _send(sock, b'STARTTLS\r\n')
    code, _ = _code_reply(reader, 'smtp')
    if code != '220':
        raise _refused('smtp', code)


_IMAP_WORDS = ('OK', 'NO', 'BAD', 'BYE', 'PREAUTH')


def _imap_word(word):
    """A status word of the server, echoed only when it is one of the protocol's own."""
    word = word.decode('ascii', 'replace').upper()
    return word if word in _IMAP_WORDS else 'unexpected reply'


def _imap_tagged(reader, tag, capabilities=None):
    """Lines up to the tagged completion of ``tag``; untagged CAPABILITY words collected."""
    while True:
        line = reader.line()
        if line.startswith(tag + b' '):
            return _imap_word(line[len(tag) + 1:].split(b' ', 1)[0])
        if line.startswith(b'* '):
            words = line[2:].split()
            if capabilities is not None and words and words[0].upper() == b'CAPABILITY':
                capabilities.update(w.upper() for w in words[1:])
            continue
        raise _malformed('imap')


def _imap(sock, reader):
    greeting = reader.line()
    kind = _imap_word(greeting[2:].split(b' ', 1)[0]) if greeting.startswith(b'* ') else 'no greeting'
    if kind == 'PREAUTH':
        # STARTTLS is a command of the not-authenticated state only (RFC 3501 6.2.1)
        raise _not_offered('imap')
    if kind != 'OK':
        raise _refused('imap', kind)
    capabilities = set()
    _send(sock, b'a1 CAPABILITY\r\n')
    status = _imap_tagged(reader, b'a1', capabilities)
    if status != 'OK':
        raise _refused('imap', status)
    if b'STARTTLS' not in capabilities:
        raise _not_offered('imap')
    _send(sock, b'a2 STARTTLS\r\n')
    status = _imap_tagged(reader, b'a2')
    if status != 'OK':
        raise _refused('imap', status)


def _pop3(sock, reader):
    if not reader.line().startswith(b'+OK'):
        raise _refused('pop3', '-ERR')
    _send(sock, b'CAPA\r\n')
    answer = reader.line()
    if answer.startswith(b'+OK'):
        capabilities = set()
        while True:
            line = reader.line()
            if line == b'.':
                break
            words = line.split()
            if words:
                capabilities.add(words[0].upper())
        if b'STLS' not in capabilities:
            raise _not_offered('pop3')
    elif not answer.startswith(b'-ERR'):
        raise _malformed('pop3')
    # A server without CAPA (RFC 2449) may still know STLS: it is tried
    _send(sock, b'STLS\r\n')
    answer = reader.line()
    if answer.startswith(b'-ERR'):
        raise _refused('pop3', '-ERR')
    if not answer.startswith(b'+OK'):
        raise _malformed('pop3')


def _ftp(sock, reader):
    code, _ = _code_reply(reader, 'ftp')
    if code == '120':  # service ready in a moment (RFC 959 5.4)
        code, _ = _code_reply(reader, 'ftp')
    if code != '220':
        raise _refused('ftp', code)
    _send(sock, b'AUTH TLS\r\n')
    code, _ = _code_reply(reader, 'ftp')
    if code in ('500', '502', '504'):
        raise _not_offered('ftp')
    if code != '234':
        raise _refused('ftp', code)


# LDAPMessage { messageID 1, extendedReq [APPLICATION 23] { requestName [0] StartTLS OID } }
# (RFC 4511 4.12, 4.14.1), BER-encoded by hand: no LDAP library holds a socket it did not open
_LDAP_STARTTLS_OID = b'1.3.6.1.4.1.1466.20037'
_LDAP_STARTTLS_REQUEST = (
    b'\x30' + bytes([5 + 2 + len(_LDAP_STARTTLS_OID)])
    + b'\x02\x01\x01'
    + b'\x77' + bytes([2 + len(_LDAP_STARTTLS_OID)])
    + b'\x80' + bytes([len(_LDAP_STARTTLS_OID)]) + _LDAP_STARTTLS_OID
)


def _ber_length(data, offset, protocol='ldap'):
    """(length, offset after it) of the definite-length BER length at ``offset``.
    Up to 4 length bytes: Active Directory sends 0x84 + 4 bytes on every constructed element."""
    if offset >= len(data):
        raise _malformed(protocol, 'truncated reply')
    first = data[offset]
    if first < 0x80:
        return first, offset + 1
    count = first & 0x7F
    if count == 0 or count > 4 or offset + 1 + count > len(data):
        raise _malformed(protocol, 'unexpected reply length')
    return int.from_bytes(data[offset + 1:offset + 1 + count], 'big'), offset + 1 + count


def _ber_element(data, offset):
    """(tag, value, offset after the element) of the element at ``offset`` inside ``data``."""
    if offset >= len(data):
        raise _malformed('ldap', 'truncated reply')
    tag = data[offset]
    length, start = _ber_length(data, offset + 1)
    if start + length > len(data):
        raise _malformed('ldap', 'truncated reply')
    return tag, data[start:start + length], start + length


def _read_ldap_message(reader):
    head = reader.exactly(2)
    if head[0] != 0x30:
        raise _malformed('ldap')
    if head[1] & 0x80:
        count = head[1] & 0x7F
        if count == 0 or count > 4:
            raise _malformed('ldap', 'unexpected reply length')
        extra = reader.exactly(count)
        length = int.from_bytes(extra, 'big')
    else:
        length = head[1]
    if length > LDAP_MAX_MESSAGE:
        raise StartTLSError('ldap', 'too_long', 'LDAP STARTTLS: the reply is too long')
    return reader.exactly(length)


def _ldap(sock, reader):
    _send(sock, _LDAP_STARTTLS_REQUEST)
    body = _read_ldap_message(reader)
    tag, message_id, offset = _ber_element(body, 0)
    if tag != 0x02:
        raise _malformed('ldap')
    tag, response, _ = _ber_element(body, offset)
    if tag != 0x78:  # extendedResp [APPLICATION 24]
        raise _malformed('ldap')
    if message_id != b'\x01':
        # messageID 0 is the unsolicited Notice of Disconnection (RFC 4511 4.4.1)
        raise _refused('ldap', 'disconnected')
    tag, result_code, _ = _ber_element(response, 0)
    if tag != 0x0A or not 1 <= len(result_code) <= 4:
        raise _malformed('ldap')
    code = int.from_bytes(result_code, 'big', signed=True)
    if code == 2:  # protocolError: the extended operation is unknown to the server
        raise _not_offered('ldap')
    if code != 0:
        raise _refused('ldap', f'resultCode {code}')


_HANDLERS = {'smtp': _smtp, 'imap': _imap, 'pop3': _pop3, 'ldap': _ldap, 'ftp': _ftp}


def negotiate(sock, protocol, deadline, clock=time.monotonic):
    """Run the STARTTLS exchange of ``protocol`` on ``sock`` before ``deadline`` (a value of
    ``clock``). A no-op for 'tls'. Raises StartTLSError, or socket.timeout past the deadline.
    The socket's timeout is left at what remains of the deadline, for the handshake."""
    if protocol == 'tls':
        return
    if protocol not in _HANDLERS:
        raise ValueError(f'not a STARTTLS protocol: {protocol}')
    reader = _Reader(sock, protocol, deadline, clock)
    if deadline - clock() <= 0:
        raise socket.timeout(f'{LABELS[protocol]} STARTTLS negotiation timed out')
    sock.settimeout(deadline - clock())
    try:
        _HANDLERS[protocol](sock, reader)
    except UnicodeError:
        raise _malformed(protocol) from None
    reader.nothing_left()
    sock.settimeout(max(deadline - clock(), 0.1))
