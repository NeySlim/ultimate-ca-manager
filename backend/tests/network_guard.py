"""No test talks to the outside: a name resolved or an address reached beyond the loopback
fails the test in progress, even when the product swallowed the error (conftest registers this)."""
import ipaddress
import os
import socket
import sys
import threading
from urllib.parse import urlsplit

import pytest

# The machine's own name is answered by its hosts file; socket.getfqdn() asks for it
_LOCAL_NAMES = {'', 'localhost', 'ip6-localhost', 'ip6-loopback', socket.gethostname().lower()}
_allowed = set(_LOCAL_NAMES)
_violations = []
_asking = threading.local()


class OutsideRefused(OSError):
    """The connection the guard refused; the product sees a network error."""


class NameRefused(socket.gaierror):
    """The resolution the guard refused; the product sees an unknown name."""


def _address(host):
    """The address `host` spells, in any form the C library takes without a resolver, else None."""
    host = host.split('%')[0]
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        try:
            return ipaddress.ip_address(socket.inet_aton(host))  # 127.1, 2130706433, 0x7f000001
        except (OSError, ValueError):
            return None
    return getattr(ip, 'ipv4_mapped', None) or ip


def _text(host):
    if host is None:
        return ''
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode('ascii', 'replace')
    return str(host).rstrip('.').lower()


def is_local(host):
    """True for what a test may reach: loopback, `localhost` and the hosts of the UCM_TEST_* benches."""
    host = _text(host)
    if host in _allowed:
        return True
    ip = _address(host)
    return ip is not None and (ip.is_loopback or ip.is_unspecified)


def _bench_hosts():
    hosts = set()
    for name, value in os.environ.items():
        if not name.startswith('UCM_TEST_') or not value:
            continue
        if '://' in value:
            parts = urlsplit(value)
            # libpq also takes the host as a query parameter
            found = [parts.hostname] + [pair[5:] for pair in parts.query.split('&') if pair.startswith('host=')]
        elif 'HOST' in name:
            found = [value]
        else:
            continue
        hosts.update(_text(host) for host in found if host and not host.startswith('/'))
    for host in list(hosts):
        try:
            hosts.update(info[4][0] for info in socket.getaddrinfo(host, None))
        except OSError:
            pass
    return hosts


def _refuse(what, error):
    _violations.append(f'{what} (thread {threading.current_thread().name})')
    raise error(f'the network guard of the tests refused: {what}')


def _hook(event, args):
    if not event.startswith('socket.'):
        return
    if event == 'socket.getaddrinfo':
        host, port = args[0], args[1]
        # An address literal resolves without any traffic; reaching it is checked on connect
        if not is_local(host) and _address(_text(host)) is None and not getattr(_asking, 'numeric', False):
            _refuse(f'getaddrinfo {_text(host)}:{port}', NameRefused)
    elif event in ('socket.gethostbyname', 'socket.gethostbyaddr'):
        host = args[0]
        literal = event == 'socket.gethostbyname' and _address(_text(host)) is not None
        if not is_local(host) and not literal:
            _refuse(f'{event[7:]} {_text(host)}', NameRefused)
    elif event == 'socket.getnameinfo':
        if not is_local(args[0][0]):
            _refuse(f'getnameinfo {args[0][0]}', NameRefused)
    elif event in ('socket.connect', 'socket.sendto', 'socket.sendmsg'):
        sock, address = args[0], args[1]
        if sock.family not in (socket.AF_INET, socket.AF_INET6) or not isinstance(address, tuple):
            return
        if not is_local(address[0]):
            _refuse(f'{event[7:]} {_text(address[0])}:{address[1]}', OutsideRefused)


def _note_numeric_lookups():
    """The audit event does not carry the flags: AI_NUMERICHOST asks no resolver."""
    resolve = socket.getaddrinfo

    def getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        before = getattr(_asking, 'numeric', False)
        _asking.numeric = bool(flags & socket.AI_NUMERICHOST)
        try:
            return resolve(host, port, family, type, proto, flags)
        finally:
            _asking.numeric = before

    socket.getaddrinfo = getaddrinfo


def install():
    """Once per process: an audit hook cannot be removed."""
    if getattr(sys, '_ucm_network_guard', False):
        return
    sys._ucm_network_guard = True
    _allowed.update(_bench_hosts())
    _note_numeric_lookups()
    sys.addaudithook(_hook)


def drain():
    """The refusals since the last call."""
    seen = _violations[:]
    del _violations[:len(seen)]
    return seen


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    seen = drain()
    if seen:
        report.outcome = 'failed'
        report.__dict__.pop('wasxfail', None)
        report.longrepr = (f'network guard: {item.nodeid} reached outside the loopback during {report.when}:\n  '
                           + '\n  '.join(dict.fromkeys(seen))
                           + (f'\n\n{report.longrepr}' if report.longrepr else ''))
    return report
