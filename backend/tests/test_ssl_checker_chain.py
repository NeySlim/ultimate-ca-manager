"""The SSL checker hands back the chain the server presented, read on the connection of the
check: each certificate with its PEM, put in issuance order from the leaf (RFC 8446 §4.4.2)
whatever order the server sent them in."""
import json
import socket
import ssl
import threading
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from tests.api_contract import assert_contract

URL = '/api/v2/tools/check-ssl'


def _name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _issue(cn, issuer=None, ca=False):
    """(certificate, key): self-signed without an issuer, else signed by issuer=(cert, key)."""
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    builder = (
        x509.CertificateBuilder()
        .subject_name(_name(cn))
        .issuer_name(issuer[0].subject if issuer else _name(cn))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=90))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
    )
    if not ca:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName('tls.test')]), critical=False)
    cert = builder.sign(issuer[1] if issuer else key, hashes.SHA256())
    return cert, key


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


@pytest.fixture(scope='module')
def pki():
    root = _issue('Chain Test Root', ca=True)
    inter = _issue('Chain Test Intermediate', issuer=root, ca=True)
    leaf = _issue('tls.test', issuer=inter)
    other = _issue('Unrelated Test CA', ca=True)
    return {'root': root, 'inter': inter, 'leaf': leaf, 'other': other}


class _TlsServer:
    """A local TLS server presenting `certs` in that order; counts the connections it accepts."""

    def __init__(self, tmp_path, key, certs):
        chain = tmp_path / 'chain.pem'
        chain.write_text(''.join(_pem(c) for c in certs))
        keyfile = tmp_path / 'key.pem'
        keyfile.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()))
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(str(chain), str(keyfile))
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen(5)
        self.listener.settimeout(0.2)
        self.port = self.listener.getsockname()[1]
        self.accepted = 0
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        while not self.stopped.is_set():
            try:
                conn, _ = self.listener.accept()
            except (socket.timeout, OSError):
                continue
            self.accepted += 1
            conn.settimeout(5)
            try:
                with self.context.wrap_socket(conn, server_side=True) as tls:
                    tls.recv(1)  # until the checker closes its side
            except (OSError, ssl.SSLError):
                pass

    def close(self):
        self.stopped.set()
        self.thread.join(timeout=5)
        self.listener.close()


@pytest.fixture
def serve(tmp_path, monkeypatch):
    """Start a server presenting the given certificates; the loopback address is allowed as
    the SSRF guard allows a host named in SSRF_ALLOWED_DOMAINS."""
    monkeypatch.setenv('SSRF_ALLOWED_DOMAINS', '127.0.0.1')
    servers = []

    def _start(key, certs):
        server = _TlsServer(tmp_path, key, certs)
        servers.append(server)
        return server
    yield _start
    for server in servers:
        server.close()


def _check(client, port):
    r = client.post(URL, data=json.dumps({'hostname': '127.0.0.1', 'port': port}), content_type='application/json')
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def test_the_presented_chain_comes_back_with_each_pem(auth_client, serve, pki):
    leaf, inter, root = pki['leaf'][0], pki['inter'][0], pki['root'][0]
    server = serve(pki['leaf'][1], [leaf, inter, root])
    data = _check(auth_client, server.port)
    assert data['pem'] == _pem(leaf)
    chain = data['chain']
    assert [c['pem'] for c in chain] == [_pem(leaf), _pem(inter), _pem(root)]
    assert [c['subject']['commonName'] for c in chain] == ['tls.test', 'Chain Test Intermediate', 'Chain Test Root']
    assert [c['issuer']['commonName'] for c in chain] == ['Chain Test Intermediate', 'Chain Test Root', 'Chain Test Root']
    assert [c['is_ca'] for c in chain] == [False, True, True]
    assert [c['self_signed'] for c in chain] == [False, False, True]
    assert [c['presented_index'] for c in chain] == [0, 1, 2]
    assert [c['on_path'] for c in chain] == [True, True, True]
    assert all(c['not_valid_before'] and c['not_valid_after'] for c in chain)
    assert_contract('tools_check_ssl', data)


def test_reading_the_chain_opens_no_other_connection(auth_client, serve, pki):
    server = serve(pki['leaf'][1], [pki['leaf'][0], pki['inter'][0], pki['root'][0]])
    _check(auth_client, server.port)
    assert server.accepted == 1


def test_a_chain_sent_out_of_order_comes_back_in_issuance_order(auth_client, serve, pki):
    """The server's order is not trusted: each certificate follows the one it certifies, and
    a presented certificate that certifies none of them comes last, in the order it was sent."""
    leaf, inter, root, other = pki['leaf'][0], pki['inter'][0], pki['root'][0], pki['other'][0]
    server = serve(pki['leaf'][1], [leaf, other, root, inter])
    chain = _check(auth_client, server.port)['chain']
    assert [c['pem'] for c in chain] == [_pem(leaf), _pem(inter), _pem(root), _pem(other)]
    assert [c['presented_index'] for c in chain] == [0, 3, 2, 1]
    # The issuance path, matched on whole names, is flagged: the client never matches names again
    assert [c['on_path'] for c in chain] == [True, True, True, False]


def test_a_server_sending_its_certificate_alone(auth_client, serve, pki):
    leaf = pki['leaf'][0]
    server = serve(pki['leaf'][1], [leaf])
    data = _check(auth_client, server.port)
    assert [c['pem'] for c in data['chain']] == [_pem(leaf)]
    assert data['subject']['commonName'] == 'tls.test'


def test_a_self_signed_server_certificate_is_its_own_chain(auth_client, serve):
    cert, key = _issue('self.tls.test')
    server = serve(key, [cert, cert])
    chain = _check(auth_client, server.port)['chain']
    assert [c['pem'] for c in chain] == [_pem(cert)]
    assert chain[0]['self_signed'] is True


def test_the_chain_is_read_without_the_public_method_of_python_3_13(auth_client, serve, pki, monkeypatch):
    """Python 3.12 (Debian, EL9, Ubuntu 24.04) has no SSLSocket.get_unverified_chain: the
    checker still answers, with the chain read from the private SSL object."""
    monkeypatch.delattr(ssl.SSLSocket, 'get_unverified_chain', raising=False)
    leaf, inter, root = pki['leaf'][0], pki['inter'][0], pki['root'][0]
    server = serve(pki['leaf'][1], [leaf, inter, root])
    chain = _check(auth_client, server.port)['chain']
    assert [c['pem'] for c in chain] == [_pem(leaf), _pem(inter), _pem(root)]


class _Bare:
    """A TLS socket exposing neither chain reader: only the leaf can be read."""
    _sslobj = object()


def test_without_any_chain_reader_the_leaf_alone_is_returned(pki):
    from api.v2.tools.presented import presented_chain as _presented_chain
    from utils.tls_peer import sent_certificates as _unverified_chain_ders
    assert _unverified_chain_ders(_Bare()) == []
    leaf = pki['leaf'][0]
    assert [c['pem'] for c in _presented_chain(leaf, _unverified_chain_ders(_Bare()))] == [_pem(leaf)]


def test_a_non_ca_bearing_the_issuers_name_does_not_take_its_place(pki):
    from api.v2.tools.presented import presented_chain as _presented_chain
    leaf, inter, root = pki['leaf'][0], pki['inter'][0], pki['root'][0]
    impostor = _issue('Chain Test Intermediate', issuer=pki['other'])[0]
    ders = [c.public_bytes(serialization.Encoding.DER) for c in (leaf, impostor, inter, root)]
    path = [c['pem'] for c in _presented_chain(leaf, ders) if c['on_path']]
    assert path == [_pem(leaf), _pem(inter), _pem(root)]


def test_a_ca_certificate_served_says_whether_it_completes_a_waiting_request(app, auth_client, serve):
    """The saved leaf is announced as the decoder announces it: with the waiting request's key, or not (#480)."""
    import uuid
    from models import Certificate, db
    from tests.test_import_review import _csr_b64, _enc
    root = _issue('Served Pending Root', ca=True)
    inter, key = _issue('Served Pending Intermediate', issuer=root, ca=True)
    server = serve(key, [inter, root[0]])
    assert _check(auth_client, server.port)['chain'][0]['completes_pending_request'] is False
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr='Served Pending Intermediate',
                          csr=_csr_b64('Served Pending Intermediate', key, ca=True), prv=_enc(key),
                          crt=None, subject='CN=Served Pending Intermediate')
        db.session.add(row)
        db.session.commit()
        row_id = row.id
    try:
        assert _check(auth_client, server.port)['chain'][0]['completes_pending_request'] is True
    finally:
        with app.app_context():
            db.session.delete(db.session.get(Certificate, row_id))
            db.session.commit()
