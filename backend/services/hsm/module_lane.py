"""Calls to a hardware module: off the thread that serves requests, bounded in time and in number.

A PKCS#11 call runs in C: made by a request under gevent, it stops every other one until the module
answers. It runs on a native thread instead (python-pkcs11 releases the GIL around each call) and the
request waits as it waits for a socket. Providers that share a lane share its limits.
"""
import contextvars
import logging
import os
import threading
import time
from collections import deque

from services.hsm.base_provider import BaseHsmProvider, HsmBusy, HsmConnectionError, HsmTimeout

logger = logging.getLogger(__name__)

# A failure that took longer than this counts as an outage, as a call without an answer does
SLOW_AFTER = 2.0
# Callers that wait for a place: how many, and for how long when the provider's own limit is shorter.
# One whose transaction keeps a database connection waits for that limit only, and fewer of them than the
# pool has connections (15 as shipped)
WAITING_MAX, WAITING_SECONDS = 200, 60
HOLDING_MAX = 10
# After a call nobody answered: seconds before the next one is made, doubled each time
BACKOFF_FIRST, BACKOFF_MAX = 30, 300
_CHECK_EVERY = 0.25


def _gevent_patched() -> bool:
    try:
        from gevent import monkey
    except ImportError:
        return False
    return monkey.is_module_patched('threading')


def _native_lock():
    if _gevent_patched():
        from gevent import monkey
        return monkey.get_original('_thread', 'allocate_lock')()
    return threading.Lock()


class _Call:
    """One piece of work and its outcome. Either the caller is there when it ends, or ``late`` is
    called with the outcome on the thread of the work, and what it returns, if anything, is called
    where greenlets and database sessions work."""

    def __init__(self, work, late):
        self._work, self._late = work, late
        self._context = contextvars.copy_context()
        self._mutex = _native_lock()  # taken by the native thread and by the caller's
        self._over = False
        self.abandoned = False
        self.value = self.error = self.after = None

    def run(self):
        try:
            self.value = self._context.run(self._work)
        except BaseException as e:  # noqa: BLE001 - raised again where the caller waits
            self.error = e
        with self._mutex:
            self._over = True
        if self.abandoned:
            try:
                self.after = self._context.run(self._late, self.value, self.error)
            except Exception:
                logger.exception("HSM call: what followed its late end failed")

    def abandon(self) -> bool:
        """False when the work ended first: its outcome is there to read."""
        with self._mutex:
            self.abandoned = not self._over
            return self.abandoned


class _Slot:
    """A place in a lane, held from the login to the logout."""

    def __init__(self, name, holding=False):
        self.name, self.holding = name, holding
        self.granted = threading.Event()


class Lane:
    """What the calls to one module share: *parallel* of them at once, the others in order."""

    def __init__(self, parallel, native):
        self._parallel, self._native = parallel, native
        self._lock = threading.Lock()  # never held across a wait
        self._running = {}  # slot -> when it was granted
        self._waiting = deque()
        self._lost = set()  # slots whose caller gave up on a call the module still holds
        self._failures, self._retry_at, self._failure = 0, 0.0, HsmTimeout
        self._pool = None
        self.accepted = None  # the configuration whose credentials the module took last, in this process
        self.failed_for = None, None  # the provider that met the outage, and its configuration then

    # -- places

    def take(self, name, seconds, manual=False, holding=False):
        """A slot, or HsmBusy, or the outage under way (which a *manual* call may probe at once).
        *holding*: the caller keeps a database connection while it waits."""
        slot = _Slot(name, holding)
        deadline = time.monotonic() + seconds
        with self._lock:
            self._refuse_in_outage(slot, manual)
            if len(self._running) < self._parallel:
                self._running[slot] = time.monotonic()
                return slot
            if len(self._waiting) >= WAITING_MAX or (
                    holding and sum(other.holding for other in self._waiting) >= HOLDING_MAX):
                raise self._busy(slot)
            self._waiting.append(slot)
        try:
            while not slot.granted.wait(max(0.0, min(_CHECK_EVERY, deadline - time.monotonic()))):
                with self._lock:
                    if slot.granted.is_set():
                        break
                    self._refuse_in_outage(slot, manual)
                    if time.monotonic() >= deadline:
                        raise self._busy(slot)
            with self._lock:
                self._refuse_in_outage(slot, manual)
            return slot
        except BaseException:
            self.give(slot)
            raise

    def give(self, slot):
        """Leaves the lane, whether *slot* held a place or was waiting for one."""
        with self._lock:
            self._lost.discard(slot)
            if slot in self._waiting:
                self._waiting.remove(slot)
            if self._running.pop(slot, None) is not None and self._waiting:
                following = self._waiting.popleft()
                self._running[following] = time.monotonic()
                following.granted.set()

    def lost(self, slot) -> bool:
        """Whether a call still runs in *slot* after its caller left: it gives the slot back itself."""
        with self._lock:
            return slot in self._lost

    @staticmethod
    def _busy(slot):
        return HsmBusy(f"HSM '{slot.name}' is busy with another call")

    # -- outages

    def _refuse_in_outage(self, slot, manual):
        now = time.monotonic()
        if len(self._lost) >= self._parallel:
            since = min(self._running[lost] for lost in self._lost)
            raise HsmTimeout(f"HSM '{slot.name}' still holds a call made {now - since:.0f} s ago")
        if manual or not self._failures:
            return
        if now < self._retry_at:
            raise self._failure(f"HSM '{slot.name}' did not answer: next attempt in {self._retry_at - now:.0f} s")
        if any(running is not slot for running in self._running):  # one call tries it, not all of them
            raise self._failure(f"HSM '{slot.name}' did not answer: another call is trying it")

    def failed(self, kind=HsmConnectionError, provider_id=None, digest=None):
        with self._lock:
            self.failed_for = provider_id, digest
            now = time.monotonic()
            if now < self._retry_at:
                return  # calls made side by side fail together: one outage
            self._failures += 1
            self._failure = kind
            self._retry_at = now + min(BACKOFF_FIRST * 2 ** (self._failures - 1), BACKOFF_MAX)

    def worked(self):
        with self._lock:
            self._failures, self._retry_at = 0, 0.0

    # -- calls

    def run(self, slot, work, seconds, late=lambda value, error: None):
        """What *work* returns or raises; HsmTimeout after *seconds*. The call then keeps *slot* until the
        module answers, and *late* receives what it answered."""
        call = _Call(work, late)
        wait = self._start(call, slot)
        try:
            ended = wait(seconds)
        except BaseException as e:  # the request itself is being ended
            e.left_behind = self._leave(call, slot)
            raise
        if not ended and self._leave(call, slot):
            timeout = HsmTimeout(f"HSM '{slot.name}' did not answer within {seconds:g} s")
            timeout.left_behind = True  # the call still runs, and *late* will be called
            raise timeout
        if call.error is not None:
            raise call.error
        return call.value

    def _leave(self, call, slot) -> bool:
        with self._lock:
            if call.abandon():
                self._lost.add(slot)
                return True
            return False

    def _ended_late(self, call, slot):
        self.give(slot)
        if call.after is not None:
            call.after()

    def _start(self, call, slot):
        """Starts *call*; returns ``wait(seconds) -> ended``."""
        if self._native and _gevent_patched():
            import gevent
            from gevent.threadpool import ThreadPool
            if self._pool is None:
                self._pool = ThreadPool(self._parallel)
            result = self._pool.spawn(call.run)
            result.rawlink(lambda _result: call.abandoned and gevent.spawn(self._ended_late, call, slot))

            def wait(seconds):
                result.wait(seconds)
                return result.ready()
            return wait

        done = threading.Event()

        def run():
            call.run()
            done.set()
            if call.abandoned:
                self._ended_late(call, slot)
        threading.Thread(target=run, name='hsm-call', daemon=True).start()
        return done.wait


_lanes = {}
_process = None


def lane_for(hsm, provider_id, digest=None) -> Lane:
    """The lane of *hsm*, in this process: a forked child starts with none. A remote service has one per
    configuration (*digest*): the outage of the address before says nothing of the new one."""
    global _process
    if _process != os.getpid():
        forget()
        _process = os.getpid()
    known = isinstance(hsm, BaseHsmProvider)
    key = (hsm.lane_key if known else None) or ('provider', provider_id, digest)
    if key not in _lanes and key[0] == 'provider':
        drop(provider_id)
    kind = hsm if known else BaseHsmProvider
    return _lanes.get(key) or _lanes.setdefault(key, Lane(kind.PARALLEL_CALLS, kind.NATIVE_CALLS))


def drop(provider_id):
    """The lanes of a remote provider that changed or is gone."""
    for key in [k for k in _lanes if k[:2] == ('provider', provider_id)]:
        _lanes.pop(key, None)


def forget():
    """Every lane, with the outages it remembers."""
    _lanes.clear()
