"""
TLS probing mixin — connects to host:port and extracts certificate info.
"""
import socket
import ssl
import hashlib
import ipaddress
import logging
import time
from typing import Dict

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

from services.tls_starttls import StartTLSError, negotiate, resolve_protocol
from utils.lookup_threads import LookupThreads
from utils.tls_peer import sent_certificates

from .helpers import _is_blocked_ip
from .reverse_dns import FOUND, reverse_lookup

logger = logging.getLogger(__name__)

# The names of every scan of this process. A lookup gets this long once it runs: more than the 5 s
# the system waits on a DNS server that is down before it asks the next one
SCAN_LOOKUPS = LookupThreads(100)
LOOKUP_TIMEOUT = 15

# Sentinel: resolve the PTR-hostname SNI fallback lazily, only when needed
_PTR_FALLBACK = object()


def _resolve(host):
    """The addresses of *host*, in the resolver's order; OSError when it has none."""
    try:
        found = SCAN_LOOKUPS.call(socket.getaddrinfo, host, None, 0, socket.SOCK_STREAM, timeout=LOOKUP_TIMEOUT)
    except UnicodeError as e:  # idna cannot encode the name
        raise socket.gaierror(socket.EAI_NONAME, 'invalid host name') from e
    return list(dict.fromkeys(entry[4][0] for entry in found))


def _connect(addresses, port, timeout):
    """A connection to the first of the *addresses* that answers: those judged, never the name again."""
    for address in addresses:
        try:
            return socket.create_connection((address, port), timeout=timeout)
        except OSError as e:
            last = e
    raise last


class TLSProbeMixin:

    @staticmethod
    def _resolve_ptr_sni(host: str):
        """PTR hostname usable as SNI, validated to resolve back to host.

        SEC-06: the PTR name must resolve back to the same IP (anti-rebinding).
        """
        outcome, ptr_host = reverse_lookup(host)
        if outcome != FOUND:
            return None
        try:
            resolved = _resolve(ptr_host)[0]
        except OSError:
            return None
        if resolved != host:
            logger.debug(f"PTR rebinding blocked: {ptr_host} resolves to {resolved}, expected {host}")
            return None
        return ptr_host

    def probe_tls(self, host: str, port: int = 443, timeout: int = None,
                  resolve_dns: bool = False, sni_hostname: str = None,
                  protocol: str = 'auto') -> Dict:
        """Connect to host:port via TLS and return certificate info.
        ``protocol`` (auto, tls, smtp, imap, pop3, ldap, ftp) says whether STARTTLS comes first.
        If sni_hostname is set, connect to host but use sni_hostname for TLS SNI.
        For IP targets, avoids sending IP as SNI per RFC 6066.
        On TLSV1_UNRECOGNIZED_NAME, retries without SNI then with PTR hostname."""
        connect_timeout = timeout or self.timeout
        try:
            used = resolve_protocol(protocol, port)
        except ValueError as e:
            # An unknown protocol fails this probe, not the run that holds it
            return {'target': host, 'port': port, 'error': str(e), 'error_type': 'protocol'}
        result = {'target': host, 'port': port, 'protocol': used}
        if sni_hostname:
            result['sni_hostname'] = sni_hostname

        # Determine SNI strategy: don't send IP addresses as SNI (RFC 6066)
        is_ip = False
        try:
            ipaddress.ip_address(host)
            is_ip = True
        except ValueError:
            pass

        # SSRF protection: block scans to loopback/link-local/multicast
        if is_ip and _is_blocked_ip(host):
            result['error'] = 'Target IP is in a restricted range'
            result['error_type'] = 'blocked'
            return result

        addresses = [host]
        if not is_ip:
            # Resolved once and judged before connecting, to the addresses judged
            try:
                addresses = _resolve(host)
            except OSError as e:
                result['error'] = f'DNS resolution failed: {e}'
                result['error_type'] = 'dns'
                return result
            if _is_blocked_ip(addresses[0]):
                result['error'] = 'Target hostname resolves to a restricted IP'
                result['error_type'] = 'blocked'
                return result
            addresses = [a for a in addresses if not _is_blocked_ip(a)]

        if sni_hostname:
            sni_attempts = [sni_hostname]
        elif is_ip:
            # For IPs: try without SNI first, then with PTR hostname. The PTR
            # is resolved lazily, only when the server demands SNI — an
            # up-front reverse lookup per probed IP hammers DNS on large
            # subnet scans where most targets are dead (#293)
            sni_attempts = [None, _PTR_FALLBACK]
        else:
            sni_attempts = [host]

        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

        last_error = None
        for sni in sni_attempts:
            if sni is _PTR_FALLBACK:
                sni = self._resolve_ptr_sni(host)
                if not sni:
                    break  # No usable PTR hostname — nothing left to try
            try:
                with _connect(addresses, port, connect_timeout) as sock:
                    if used != 'tls':
                        # The cleartext exchange gets the probe's timeout in all, the handshake its own
                        negotiate(sock, used, time.monotonic() + connect_timeout)
                        sock.settimeout(connect_timeout)
                    kwargs = {}
                    if sni:
                        kwargs['server_hostname'] = sni
                    with ctx.wrap_socket(sock, **kwargs) as tls:
                        der = tls.getpeercert(binary_form=True)
                        if not der:
                            result['error'] = 'No certificate returned'
                            result['error_type'] = 'no_cert'
                            return result

                        cert = x509.load_der_x509_certificate(der)
                        pem = cert.public_bytes(serialization.Encoding.PEM).decode()
                        fp = hashlib.sha256(der).hexdigest().upper()

                        # Extract SANs
                        san_dns = []
                        san_ips = []
                        san_emails = []
                        san_uris = []
                        try:
                            san_ext = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
                            san_dns = san_ext.value.get_values_for_type(x509.DNSName)
                            san_ips = [str(ip) for ip in san_ext.value.get_values_for_type(x509.IPAddress)]
                            san_emails = san_ext.value.get_values_for_type(x509.RFC822Name)
                            san_uris = san_ext.value.get_values_for_type(x509.UniformResourceIdentifier)
                        except x509.ExtensionNotFound:
                            pass

                        result.update({
                            'subject': cert.subject.rfc4514_string(),
                            'issuer': cert.issuer.rfc4514_string(),
                            'serial_number': format(cert.serial_number, 'X'),
                            'not_before': cert.not_valid_before_utc.isoformat(),
                            'not_after': cert.not_valid_after_utc.isoformat(),
                            'fingerprint_sha256': fp,
                            'pem_certificate': pem,
                            'san_dns_names': san_dns,
                            'san_ip_addresses': san_ips,
                            'san_emails': san_emails,
                            'san_uris': san_uris,
                            'tls_version': tls.version(),
                            'cipher': (tls.cipher() or (None,))[0],
                            'presented_ders': sent_certificates(tls),
                        })

                # Reverse DNS of a host that answered, with the lookup's deadline; the outcome
                # tells the scan whether to keep, replace or clear the stored name
                if resolve_dns and not sni_hostname:
                    outcome, hostname = reverse_lookup(host)
                    result['dns_lookup'] = outcome
                    if hostname:
                        result['dns_hostname'] = hostname

                return result  # Success — stop retrying

            except ssl.SSLError as e:
                if 'TLSV1_UNRECOGNIZED_NAME' in str(e):
                    last_error = e
                    logger.debug(f"TLS probe {host}:{port} SNI={sni}: unrecognized name, trying next")
                    continue  # Try next SNI strategy
                result['error'] = str(e)
                result['error_type'] = 'tls'
                return result
            except StartTLSError as e:
                result['error'] = str(e)
                result['error_type'] = 'starttls'
                return result
            except ConnectionRefusedError:
                result['error'] = 'Connection refused'
                result['error_type'] = 'refused'
                return result
            except socket.timeout:
                result['error'] = 'Connection timed out'
                result['error_type'] = 'timeout'
                return result
            except OSError as e:
                result['error'] = str(e)
                result['error_type'] = 'network'
                return result
            except Exception as e:
                logger.debug(f"TLS probe {host}:{port} (SNI={sni}) failed: {e}")
                result['error'] = str(e)
                result['error_type'] = 'tls'
                return result

        # All SNI attempts failed with UNRECOGNIZED_NAME
        if last_error:
            result['error'] = 'TLS handshake rejected (server requires specific hostname/SNI)'
            result['error_type'] = 'sni_rejected'
        return result
