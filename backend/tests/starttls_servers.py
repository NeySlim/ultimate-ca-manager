"""Local fake servers that speak the cleartext part of SMTP, IMAP, POP3, LDAP and FTP, then
TLS with a test certificate (#496). Each records what it received and fails on any
authentication command: a probe must never send credentials."""
import socket
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

FORBIDDEN = {b'AUTH', b'AUTHENTICATE', b'LOGIN', b'USER', b'PASS', b'APOP'}
LDAP_STARTTLS = (b'\x30\x1d\x02\x01\x01\x77\x18\x80\x16' b'1.3.6.1.4.1.1466.20037')


def make_certificate(cn='starttls.test'):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=90))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(cn)]), critical=False)
            .sign(key, hashes.SHA256()))
    return cert, key


def ldap_extended_response(code, message_id=1, long_lengths=False):
    # long_lengths: constructed lengths as 0x84 + 4 bytes, the form Active Directory sends
    def length(n):
        return b'\x84' + n.to_bytes(4, 'big') if long_lengths else bytes([n])
    body = b'\x0a\x01' + bytes([code]) + b'\x04\x00\x04\x00'
    inner = b'\x02\x01' + bytes([message_id]) + b'\x78' + length(len(body)) + body
    return b'\x30' + length(len(inner)) + inner


class FakeServer:
    """Accepts connections on 127.0.0.1; ``dialog(server, conn)`` runs the cleartext part and
    returns True to go on with TLS. ``received`` holds each command line (or LDAP message)."""

    def __init__(self, tmp_path, dialog, cert_and_key=None):
        cert, key = cert_and_key or make_certificate()
        self.cert = cert
        certfile, keyfile = tmp_path / f'srv-{id(self)}.pem', tmp_path / f'srv-{id(self)}.key'
        certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        keyfile.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()))
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(str(certfile), str(keyfile))
        self.dialog = dialog
        self.received = []
        self.violations = []
        self.handshakes = 0
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen(5)
        self.listener.settimeout(0.2)
        self.port = self.listener.getsockname()[1]
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        while not self.stopped.is_set():
            try:
                conn, _ = self.listener.accept()
            except (socket.timeout, OSError):
                continue
            conn.settimeout(5)
            try:
                if self.dialog(self, conn):
                    with self.context.wrap_socket(conn, server_side=True) as tls:
                        self.handshakes += 1
                        tls.recv(1)
            except (OSError, ssl.SSLError):
                pass
            finally:
                conn.close()

    def readline(self, conn):
        line = b''
        while not line.endswith(b'\n'):
            byte = conn.recv(1)
            if not byte:
                raise ConnectionError('client closed')
            line += byte
        line = line.rstrip(b'\r\n')
        self.received.append(line)
        words = {w.upper() for w in line.split()}
        if words & FORBIDDEN and line.upper() != b'AUTH TLS':
            self.violations.append(line)
        return line

    def read_ldap(self, conn):
        data = b''
        while len(data) < len(LDAP_STARTTLS):
            chunk = conn.recv(len(LDAP_STARTTLS) - len(data))
            if not chunk:
                raise ConnectionError('client closed')
            data += chunk
        self.received.append(data)
        if data[5:6] == b'\x60':  # BindRequest [APPLICATION 0]
            self.violations.append(data)
        return data

    def close(self):
        self.stopped.set()
        self.thread.join(timeout=5)
        self.listener.close()


# -- dialogs: each a function (server, conn) -> bool --------------------------------------

def smtp(ehlo_lines=(b'250-mail.test greets you', b'250-PIPELINING', b'250-SIZE 10240000',
                     b'250-STARTTLS', b'250 8BITMIME'), greeting=b'220 mail.test ESMTP',
         go_ahead=b'220 2.0.0 Ready to start TLS', after=b''):
    def dialog(server, conn):
        conn.sendall(greeting + b'\r\n')
        if not greeting.startswith(b'220'):
            server.readline(conn)
            return False
        server.readline(conn)  # EHLO
        conn.sendall(b''.join(line + b'\r\n' for line in ehlo_lines))
        if not any(b'STARTTLS' in line for line in ehlo_lines):
            server.readline(conn)  # whatever comes next (QUIT or nothing) is recorded
            return False
        server.readline(conn)  # STARTTLS
        conn.sendall(go_ahead + b'\r\n' + after)
        return go_ahead.startswith(b'220')
    return dialog


def imap(capability=b'* CAPABILITY IMAP4rev1 STARTTLS LOGINDISABLED', answer=b'OK Begin TLS negotiation now',
         greeting=b'* OK IMAP4rev1 ready'):
    def dialog(server, conn):
        conn.sendall(greeting + b'\r\n')
        tag = server.readline(conn).split(b' ', 1)[0]
        conn.sendall(capability + b'\r\n' + tag + b' OK CAPABILITY completed\r\n')
        if b'STARTTLS' not in capability:
            server.readline(conn)
            return False
        tag = server.readline(conn).split(b' ', 1)[0]
        conn.sendall(tag + b' ' + answer + b'\r\n')
        return answer.startswith(b'OK')
    return dialog


def pop3(capa=(b'+OK Capability list follows', b'USER', b'STLS', b'.'), answer=b'+OK Begin TLS'):
    def dialog(server, conn):
        conn.sendall(b'+OK POP3 ready\r\n')
        server.readline(conn)  # CAPA
        conn.sendall(b''.join(line + b'\r\n' for line in capa))
        if capa[0].startswith(b'+OK') and b'STLS' not in capa:
            server.readline(conn)
            return False
        server.readline(conn)  # STLS
        conn.sendall(answer + b'\r\n')
        return answer.startswith(b'+OK')
    return dialog


def ldap(code=0, message_id=1, long_lengths=False):
    def dialog(server, conn):
        server.read_ldap(conn)
        conn.sendall(ldap_extended_response(code, message_id, long_lengths))
        return code == 0 and message_id == 1
    return dialog


def ftp(answer=b'234 AUTH TLS successful', greeting=(b'220-Welcome', b'  to the test server', b'220 ready')):
    def dialog(server, conn):
        conn.sendall(b''.join(line + b'\r\n' for line in greeting))
        server.readline(conn)  # AUTH TLS
        conn.sendall(answer + b'\r\n')
        return answer.startswith(b'234')
    return dialog


def tls_direct():
    return lambda server, conn: True


def silent(hold=5):
    def dialog(server, conn):
        time.sleep(hold)
        return False
    return dialog


def endless_line():
    def dialog(server, conn):
        conn.sendall(b'220 ' + b'a' * 100000)
        time.sleep(1)
        return False
    return dialog


def endless_lines():
    def dialog(server, conn):
        conn.sendall(b'220 mail.test\r\n')
        server.readline(conn)
        conn.sendall(b'250-x\r\n' * 1000)
        time.sleep(1)
        return False
    return dialog


def dribble(interval=0.05, seconds=5):
    def dialog(server, conn):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            conn.sendall(b'2')
            time.sleep(interval)
        return False
    return dialog
