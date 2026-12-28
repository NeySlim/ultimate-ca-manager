"""Long loops of the single web worker: under gevent, a loop that never yields stops every request."""
import time

# How long the worker may be held between two turns, and how long a turn lasts: a request
# needs the event loop several times over, so a bare sleep(0) would serve it one step per object
HELD_SECONDS = 0.005
TURN_SECONDS = 0.002
_last_turn = [0.0]


def give_turn() -> None:
    """Let the other greenlets run when the worker was held long enough (gunicorn patches time.sleep)."""
    if time.monotonic() - _last_turn[0] >= HELD_SECONDS:
        time.sleep(TURN_SECONDS)
        _last_turn[0] = time.monotonic()
