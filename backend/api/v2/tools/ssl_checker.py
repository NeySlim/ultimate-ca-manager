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

from auth.unified import require_auth
from utils.response import success_response, error_response
from utils.lookup_threads import LookupThreads
from utils.ssrf_protection import validated_addresses
from utils.tls_peer import sent_certificates
from services.tls_starttls import StartTLSError, negotiate, resolve_protocol

from . import tools_bp, logger
from .presented import presentation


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

                cipher = ssock.cipher()
                cert_info = presentation(
                    cert, sent_certificates(ssock), hostname, port, protocol, ssock.version(),
                    {'name': cipher[0] if cipher else None, 'version': cipher[1] if cipher else None,
                     'bits': cipher[2] if cipher else None})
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
