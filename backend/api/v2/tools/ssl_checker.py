"""SSL certificate checker routes"""
import ipaddress
import os
import ssl
import socket
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from time import monotonic

from flask import request
from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import ExtensionOID

from auth.unified import require_auth
from utils.response import success_response, error_response
from utils.lookup_threads import LookupThreads
from utils.ssrf_protection import validated_addresses
from services.tls_starttls import StartTLSError, negotiate, resolve_protocol

from . import tools_bp, cert_to_dict, get_extension_value, logger
from .chain import chain_entry, issuance_order


def _is_ip(value):
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def _vetted_addresses(hostname, port):
    """The addresses ``hostname`` resolves to, vetted once as the other outbound routes
    vet theirs (no cloud metadata, loopback, link-local or multicast); the connection
    goes to these, never to a second resolution of the name."""
    literal = f'[{hostname}]' if ':' in hostname else hostname
    # A host named in SSRF_ALLOWED_DOMAINS may be loopback or link-local, never cloud metadata
    allowed = hostname in os.getenv('SSRF_ALLOWED_DOMAINS', '').split(',')
    addresses = validated_addresses(f'https://{literal}:{port}/', allow_loopback=allowed, threads=_LOOKUPS)[1]
    for address in addresses if not allowed else ():
        ip = ipaddress.ip_address(address)
        if ip.is_link_local or ip.is_multicast:
            raise ValueError(f'{address} is a link-local or multicast address')
    return addresses


# One wait for the whole check, however many addresses the name has: name resolution,
# connections and handshake share it, so unreachable addresses never stack their timeouts
CHECK_DEADLINE = 15
CONNECT_TIMEOUT = 10


# Lookups left running past their deadline hold a slot until they end: at most this many per worker,
# on threads of their own, so the rest of UCM keeps those gevent resolves its names in
MAX_PENDING_LOOKUPS = 6
_LOOKUPS = LookupThreads(MAX_PENDING_LOOKUPS)
_PENDING_LOOKUPS = threading.BoundedSemaphore(MAX_PENDING_LOOKUPS)


class LookupsBusy(Exception):
    """Every lookup slot is held by a name resolution still running."""


def _vetted_addresses_by(hostname, port, deadline):
    """_vetted_addresses within what is left of the deadline; socket.timeout past it. The lookup
    runs in a worker (a greenlet under gevent) left to finish on its own if it overruns, holding
    one of MAX_PENDING_LOOKUPS slots until then; LookupsBusy when none is free."""
    if _is_ip(hostname):
        return _vetted_addresses(hostname, port)  # nothing to resolve, so no place to wait for
    slots = _PENDING_LOOKUPS
    if not slots.acquire(blocking=False):
        raise LookupsBusy()
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='ssl-check-dns')
    try:
        try:
            future = pool.submit(_vetted_addresses, hostname, port)
        except BaseException:
            slots.release()
            raise
        future.add_done_callback(lambda _done: slots.release())
        try:
            return future.result(timeout=max(deadline - monotonic(), 0))
        except FutureTimeout:
            raise socket.timeout('name resolution timed out') from None
    finally:
        pool.shutdown(wait=False)


def _connect(addresses, port, deadline):
    last = socket.timeout('timed out')
    for address in addresses:
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        try:
            sock = socket.create_connection((address, port), timeout=min(CONNECT_TIMEOUT, remaining))
        except OSError as exc:
            last = exc
            continue
        sock.settimeout(max(deadline - monotonic(), 0.1))  # the TLS handshake gets what is left
        return sock
    raise last


def _presented_chain(leaf, presented_ders):
    """The certificates the server sent, the leaf first, then each one that names the previous
    one's issuer as subject (RFC 8446 §4.4.2 order, the server's own order not trusted), then
    the rest in the order sent, on_path telling them apart (whole Names compared, never the lossy
    dict of format_name). Read from the handshake already made: no other connection."""
    leaf_der = leaf.public_bytes(Encoding.DER)
    others, seen = [], {leaf_der}
    for index, der in enumerate(presented_ders or ()):
        if der in seen:
            continue
        seen.add(der)
        try:
            others.append((index, x509.load_der_x509_certificate(der)))
        except ValueError:
            continue
    path, rest = issuance_order((0, leaf), others)
    return ([chain_entry(cert, index, True) for index, cert in path]
            + [chain_entry(cert, index, False) for index, cert in rest])


def _unverified_chain_ders(ssock):
    """DER certificates the peer sent. SSLSocket.get_unverified_chain is Python 3.13+; on 3.10-3.12
    the private SSL object has it (Certificate objects); without either, the leaf stands alone."""
    public = getattr(ssock, 'get_unverified_chain', None)
    if public is not None:
        return public() or []
    private = getattr(getattr(ssock, '_sslobj', None), 'get_unverified_chain', None)
    if private is None:
        return []
    return [c.public_bytes(ssl._ssl.ENCODING_DER) for c in (private() or [])]


@tools_bp.route('/check-ssl', methods=['POST'])
@require_auth(['admin:system'])
def check_ssl():
    """Check SSL certificate of a remote server: an outbound probe of any host and
    port, so admin:system as the discovery scans."""
    data = request.get_json() or {}
    hostname = str(data.get('hostname') or '').strip().rstrip('.')
    port = data.get('port', 443)

    if not hostname:
        return error_response('Hostname is required', 400)

    try:
        port = int(port)
    except (TypeError, ValueError):
        port = 443
    if not 1 <= port <= 65535:
        return error_response('Port must be between 1 and 65535', 400)
    try:
        protocol = resolve_protocol(data.get('protocol'), port)
    except ValueError as exc:
        return error_response(str(exc), 400)

    deadline = monotonic() + CHECK_DEADLINE
    try:
        addresses = _vetted_addresses_by(hostname, port, deadline)
    except socket.timeout:
        return error_response(f'Connection timeout to {hostname}:{port}', 400)
    except LookupsBusy:
        return error_response(f'Too many name resolutions still running on the server: {hostname} was '
                              'not checked, try it again in a moment', 503)
    except ValueError as exc:
        if 'Cannot resolve' in str(exc):
            return error_response(f'Could not resolve hostname: {hostname}', 400)
        return error_response('Access to this address is blocked', 403)

    try:
        # Create SSL context
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE  # We want to see invalid certs too

        # Connect to the vetted addresses; the name still goes in SNI
        sni = None if _is_ip(hostname) else hostname
        with _connect(addresses, port, deadline) as sock:
            # STARTTLS spends the same deadline: the handshake gets what it leaves
            negotiate(sock, protocol, deadline, clock=monotonic)
            with context.wrap_socket(sock, server_hostname=sni) as ssock:
                # Get certificate chain
                der_cert = ssock.getpeercert(binary_form=True)
                cert = x509.load_der_x509_certificate(der_cert, default_backend())

                # Get cipher info
                cipher = ssock.cipher()
                tls_version = ssock.version()

                # Parse certificate
                cert_info = cert_to_dict(cert)
                cert_info['hostname'] = hostname
                cert_info['port'] = port
                cert_info['protocol'] = protocol
                cert_info['cipher'] = {
                    'name': cipher[0] if cipher else None,
                    'version': cipher[1] if cipher else None,
                    'bits': cipher[2] if cipher else None
                }
                cert_info['tls_version'] = tls_version
                cert_info['pem'] = cert.public_bytes(Encoding.PEM).decode('ascii')
                cert_info['chain'] = _presented_chain(cert, _unverified_chain_ders(ssock))
                # The leaf the page offers to import is announced as the decoder announces it
                from .decoder import _completes_pending_request
                cert_info['chain'][0]['completes_pending_request'] = _completes_pending_request(cert)

                # Check hostname match
                san = get_extension_value(cert, ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
                hostname_match = False
                if san:
                    for name in san:
                        if isinstance(name, x509.DNSName):
                            if name.value == hostname:
                                hostname_match = True
                                break
                            # Wildcard matching
                            if name.value.startswith('*.'):
                                domain = name.value[2:]
                                if hostname.endswith(domain) and hostname.count('.') == domain.count('.') + 1:
                                    hostname_match = True
                                    break

                cert_info['hostname_match'] = hostname_match

                # Check if self-signed
                cert_info['self_signed'] = cert.subject == cert.issuer

                # Issues list
                issues = []
                if cert_info['status'] == 'expired':
                    issues.append('Certificate has expired')
                elif cert_info['status'] == 'not_yet_valid':
                    issues.append('Certificate is not yet valid')
                if not hostname_match:
                    issues.append(f'Hostname mismatch: {hostname} not in SANs')
                if cert_info['self_signed']:
                    issues.append('Self-signed certificate')
                left = cert_info['days_until_expiry']  # None: without expiry (#497)
                if left is not None and left < 30 and cert_info['status'] == 'valid':
                    issues.append(f'Expires in {cert_info["days_until_expiry"]} days')

                cert_info['issues'] = issues
                cert_info['has_issues'] = len(issues) > 0

                return success_response(data=cert_info)

    except socket.timeout:
        return error_response(f'Connection timeout to {hostname}:{port}', 400)
    except socket.gaierror:
        return error_response(f'Could not resolve hostname: {hostname}', 400)
    except StartTLSError as exc:
        return error_response(str(exc), 400)
    except ConnectionRefusedError:
        return error_response(f'Connection refused by {hostname}:{port}', 400)
    except Exception as e:
        logger.error(f'SSL check failed: {e}')
        return error_response('SSL check failed', 400)
