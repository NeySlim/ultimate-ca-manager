# gunicorn configuration of the end-to-end instance: the product's, plus a journal that tells a
# request the server never received from one it did not answer. Written to UCM_E2E_REQUEST_LOG:
#   accept / tls / close      a connection, named by the browser's port
#   req / end                 a request as its headers are read, then its status and duration
#   stall                     the worker's loop did not run for STALL_SECONDS, with the code it was in
import os as _os

# Executed, not imported: a reload (SIGHUP) reads the product's file again
_product = _os.path.join(_os.getcwd(), 'gunicorn_config.py')
with open(_product, encoding='utf-8') as _source:
    exec(compile(_source.read(), _product, 'exec'))  # noqa: S102

_product_post_worker_init = post_worker_init  # noqa: F821 - defined by the file above
_STALL_SECONDS = 0.5


def _install_journal(path):
    import datetime
    import sys
    import time
    import traceback

    import gevent
    from gevent import monkey
    from gevent.server import StreamServer

    from utils.access_log import redact_url
    from workers import MTLSWebSocketHandler

    fd = _os.open(path, _os.O_WRONLY | _os.O_APPEND | _os.O_CREAT, 0o600)

    def note(text):
        now = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]
        _os.write(fd, f'{now} {text}\n'.encode('utf-8', 'replace'))

    def port(address):
        return address[1] if isinstance(address, tuple) and len(address) > 1 else '-'

    wrap, handle = StreamServer.wrap_socket_and_handle, MTLSWebSocketHandler.handle
    respond = MTLSWebSocketHandler.handle_one_response

    def wrap_socket_and_handle(self, client_socket, address):
        note(f'accept {port(address)}')
        try:
            return wrap(self, client_socket, address)
        finally:
            note(f'close {port(address)}')

    def handle_connection(self):
        note(f'tls {port(self.client_address)}')
        return handle(self)

    def handle_one_response(self):
        name = f'{port(self.client_address)} {self.command} {redact_url(self.path)}'
        note(f'req {name}')
        start = time.monotonic()
        try:
            return respond(self)
        finally:
            status = self.status.decode('latin-1') if isinstance(self.status, bytes) else str(self.status)
            note(f'end {name} {status[:3]} {(time.monotonic() - start) * 1000:.0f}ms')

    StreamServer.wrap_socket_and_handle = wrap_socket_and_handle
    MTLSWebSocketHandler.handle = handle_connection
    MTLSWebSocketHandler.handle_one_response = handle_one_response

    beat, worker_thread = [time.monotonic()], monkey.get_original('threading', 'get_ident')()

    def pulse():
        while True:
            beat[0] = time.monotonic()
            gevent.sleep(0.1)

    def watch():
        # A thread of the system, not a greenlet: it runs while the loop does not
        pause, told = monkey.get_original('time', 'sleep'), None
        while True:
            pause(0.1)
            last = beat[0]
            late = time.monotonic() - last
            if told is not None and last != told:
                note(f'stall over after {last - told:.1f}s')
                told = None
            if late > _STALL_SECONDS and told is None:
                told = last
                frame = sys._current_frames().get(worker_thread)
                stack = ''.join(traceback.format_stack(frame)[-12:]) if frame else ''
                note(f'stall {late:.1f}s in\n{stack}')

    gevent.spawn(pulse)
    monkey.get_original('_thread', 'start_new_thread')(watch, ())


def post_worker_init(worker):
    _product_post_worker_init(worker)
    if _os.environ.get('UCM_E2E_REQUEST_LOG'):
        _install_journal(_os.environ['UCM_E2E_REQUEST_LOG'])
