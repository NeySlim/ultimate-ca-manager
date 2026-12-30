"""Reverse DNS lookups of discovered hosts, each with a deadline, under a bound on lookups in flight.

socket.gethostbyaddr keeps the system's own resolution (nsswitch, /etc/hosts, the resolver's
search and options) but takes no timeout: each lookup runs in a thread of its own and the caller
waits at most its deadline. A slot is held until the lookup really returns, so lookups given up
on still count against the bound. A "no name" of the system resolver is only believed once a
direct PTR query confirms it: behind another NSS module, a DNS time-out also says "no host".
"""
import ipaddress
import os
import re
import socket
import threading
import time

import dns.resolver

from utils.lookup_threads import LookupThreads

FOUND, ABSENT, UNKNOWN = 'found', 'absent', 'unknown'

DEFAULT_TIMEOUT = 2.0
DEFAULT_CONCURRENCY = 8
MAX_CONCURRENCY = 32
MIN_TIMEOUT, MAX_TIMEOUT = 0.5, 10.0

# h_errno of "no name": HOST_NOT_FOUND and NO_DATA, still to be confirmed by the DNS itself.
# TRY_AGAIN and NO_RECOVERY (time-out, server failure) say nothing about the name.
_NO_NAME = (1, 4)

# What the system resolver would accept as a host name (glibc refuses other PTR targets)
_HOST_LABEL = re.compile(r'(?!-)[A-Za-z0-9_-]{1,63}(?<!-)')

# The lookups of every scan of this process share one bound
SCAN_SLOTS = threading.BoundedSemaphore(DEFAULT_CONCURRENCY)
# The system's calls of the scans and of the resolution job, bounded by their slots
_LOOKUPS = LookupThreads(DEFAULT_CONCURRENCY + MAX_CONCURRENCY)

RESOLV_CONF = '/etc/resolv.conf'
_resolv_lock = threading.Lock()
_resolv_seen = None


def _follow_resolv_conf():
    """dnspython reads resolv.conf once per process: its default resolver is rebuilt when the
    file changed (time, size or inode, a replaced file included), never for an unchanged one."""
    global _resolv_seen
    try:
        st = os.stat(RESOLV_CONF)
        seen = (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        seen = 'missing'
    with _resolv_lock:
        if seen != _resolv_seen or dns.resolver.default_resolver is None:
            dns.resolver.default_resolver = dns.resolver.Resolver(filename=RESOLV_CONF)
            _resolv_seen = seen


def _host_name(name):
    return 0 < len(name) <= 253 and all(_HOST_LABEL.fullmatch(label) for label in name.split('.'))


def _address_of(target):
    """The address a PTR query is about: the target itself, or a host name's first address."""
    try:
        return str(ipaddress.ip_address(target))
    except ValueError:
        return _LOOKUPS.call(socket.getaddrinfo, target, None)[0][4][0]


def _confirmed_absent(address, deadline):
    """The DNS's own word on a name the system resolver did not find: (ABSENT, None) on NXDOMAIN
    or no PTR, (FOUND, name) when it has one, (UNKNOWN, None) on a time-out or any failure."""
    lifetime = deadline - time.monotonic()
    if lifetime <= 0:
        return UNKNOWN, None
    try:
        _follow_resolv_conf()
        answer = dns.resolver.resolve_address(address, lifetime=lifetime)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return ABSENT, None
    except Exception:  # noqa: BLE001 - time-out, no server answering, no resolv.conf: no answer
        return UNKNOWN, None
    names = [str(rr).rstrip('.') for rr in answer]
    # A target the system resolver would refuse is no name to store, nor proof there is none
    return (FOUND, names[0]) if names and _host_name(names[0]) else (UNKNOWN, None)


def reverse_lookup(address, timeout=None, slots=None):
    """(FOUND, name), (ABSENT, None) when the DNS says there is no name, or (UNKNOWN, None)
    when it did not answer in time or failed: an absent name clears a stored one, an unknown
    one keeps it."""
    timeout = DEFAULT_TIMEOUT if timeout is None else timeout
    slots = SCAN_SLOTS if slots is None else slots
    deadline = time.monotonic() + timeout
    if not slots.acquire(timeout=timeout):
        return UNKNOWN, None
    box = {}
    done = threading.Event()

    def lookup():
        try:
            try:
                name = _LOOKUPS.call(socket.gethostbyaddr, address)[0]
                no_name = name == address
            except socket.herror as e:
                name, no_name = None, bool(e.args) and e.args[0] in _NO_NAME
            if name and not no_name:
                box['result'] = FOUND, name
            elif no_name:
                # Under the same slot and deadline: no lookup in flight outside the bound
                box['result'] = _confirmed_absent(_address_of(address), deadline)
        except Exception:  # noqa: BLE001 - gaierror, OSError, anything: no answer about the name
            pass
        finally:
            slots.release()
            done.set()

    try:
        threading.Thread(target=lookup, name='rdns-lookup', daemon=True).start()
    except BaseException:
        # A thread that never ran never gives its slot back
        slots.release()
        raise
    if not done.wait(max(0.0, deadline - time.monotonic())):
        return UNKNOWN, None
    return box.get('result', (UNKNOWN, None))
