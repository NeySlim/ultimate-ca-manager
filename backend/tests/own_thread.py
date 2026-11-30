"""Engine listeners that see only the thread which made them."""
import threading


def on_this_thread(listener):
    """listener, called only on the thread that wraps it: a thread left by another test (request in
    flight, scheduler, websocket) is not the measured call's cost. Pass the same wrapper to remove.
    Not for a retval=True listener: on another thread the wrapper returns None."""
    mine = threading.get_ident()

    def wrapper(*args, **kwargs):
        if threading.get_ident() == mine:
            return listener(*args, **kwargs)
    return wrapper
