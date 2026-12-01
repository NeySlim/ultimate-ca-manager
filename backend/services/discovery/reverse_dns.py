"""Reverse DNS lookups of discovered hosts, each with a deadline, under a bound on lookups in flight.

socket.gethostbyaddr keeps the system's own resolution (nsswitch, /etc/hosts, the resolver's
search and options) but takes no timeout: each lookup runs in a thread of its own and the caller
waits at most its deadline. A slot is held until the lookup really returns, so lookups given up
on still count against the bound.
"""
import socket
import threading
import time

FOUND, ABSENT, UNKNOWN = 'found', 'absent', 'unknown'

DEFAULT_TIMEOUT = 2.0
DEFAULT_CONCURRENCY = 8
MAX_CONCURRENCY = 32
MIN_TIMEOUT, MAX_TIMEOUT = 0.5, 10.0

# h_errno of a definitive answer without a name: HOST_NOT_FOUND (NXDOMAIN) and NO_DATA (no PTR).
# TRY_AGAIN and NO_RECOVERY (time-out, server failure) say nothing about the name.
_NO_NAME = (1, 4)

# The lookups of every scan of this process share one bound
SCAN_SLOTS = threading.BoundedSemaphore(DEFAULT_CONCURRENCY)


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
            box['name'] = socket.gethostbyaddr(address)[0]
        except socket.herror as e:
            box['absent'] = bool(e.args) and e.args[0] in _NO_NAME
        except Exception:  # noqa: BLE001 - gaierror, OSError, anything: no answer about the name
            box['absent'] = False
        finally:
            slots.release()
            done.set()

    threading.Thread(target=lookup, name='rdns-lookup', daemon=True).start()
    if not done.wait(max(0.0, deadline - time.monotonic())):
        return UNKNOWN, None
    name = box.get('name')
    if name and name != address:
        return FOUND, name
    if name or box.get('absent'):
        return ABSENT, None
    return UNKNOWN, None
