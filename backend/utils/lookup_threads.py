"""Name resolutions made in number (scans, reverse DNS, SSL Checker), on threads of their own.

gevent resolves every name of a worker in one pool of 10 threads: lookups made by the hundred there
would hold up those of ACME, webhooks, SMTP or LDAP. The system's resolver takes no timeout either:
a lookup its caller gave up on keeps its place until it really returns.
"""
import os
import threading
import time


class LookupTimeout(OSError):
    """The name did not resolve in the time given."""


class LookupsStalled(LookupTimeout):
    """Every place is held by a lookup and none came back for a while."""


def _native(function):
    """The system's own function where gevent replaced it: its version would go to the shared pool."""
    try:
        import gevent.socket
        from gevent import monkey
    except ImportError:
        return function
    name = getattr(function, '__name__', '')
    if name and getattr(gevent.socket, name, None) is function:
        return monkey.get_original('socket', name)
    return function


def _gevent_threads():
    try:
        from gevent import monkey
    except ImportError:
        return False
    return monkey.is_module_patched('threading')


class LookupThreads:
    """*places* lookups at once, those given up on included; the others wait for a place, and give
    up only when no lookup came back for *stalled_after* seconds."""

    def __init__(self, places, stalled_after=60):
        self._places, self._stalled_after = places, stalled_after
        self._freed = threading.Condition()
        self._held, self._last_change = 0, 0.0
        self._pool = self._pool_process = None

    def call(self, function, *args, timeout=None):
        """What *function* returns or raises; LookupTimeout after *timeout* seconds of its own run:
        the wait for a place, due to other names, does not count against this one."""
        self._take()
        outcome = {}
        function = _native(function)

        def run():
            try:
                outcome['value'] = function(*args)
            except BaseException as e:  # noqa: BLE001 - raised again where the caller waits
                outcome['error'] = e
        try:
            wait = self._start(run)
        except BaseException as e:
            self._give()
            if isinstance(e, RuntimeError):  # no thread left to start
                raise LookupsStalled('name resolution is unavailable on this server') from e
            raise
        if not wait(timeout):
            raise LookupTimeout('name resolution timed out')
        if 'error' in outcome:
            raise outcome['error']
        return outcome['value']

    def _take(self):
        with self._freed:
            while self._held >= self._places:
                left = self._last_change + self._stalled_after - time.monotonic()
                if left <= 0:
                    raise LookupsStalled('name resolution is not answering on this server')
                self._freed.wait(left)
            self._held += 1
            self._last_change = time.monotonic()

    def _give(self):
        with self._freed:
            self._held -= 1
            self._last_change = time.monotonic()
            self._freed.notify()

    def _start(self, run):
        """Starts *run* on a native thread, which gives the place back; returns ``wait(seconds) -> ended``."""
        if _gevent_threads():
            import gevent
            from gevent.threadpool import ThreadPool
            if self._pool_process != os.getpid():
                self._pool, self._pool_process = ThreadPool(self._places, idle_task_timeout=60), os.getpid()
            result = self._pool.spawn(run)
            # The place is given back by a greenlet: the hub, which hears of the end, may not wait on a lock
            result.rawlink(lambda _result: gevent.spawn(self._give))

            def wait(seconds):
                result.wait(seconds)
                return result.ready()
            return wait

        done = threading.Event()

        def run_then_give():
            run()
            done.set()
            self._give()
        threading.Thread(target=run_then_give, name='name-lookup', daemon=True).start()
        return done.wait
