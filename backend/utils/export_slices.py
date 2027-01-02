"""Exports read their rows a slice at a time: the worker serves other requests in between. A row gone
since the listing is absent from the file, as from one asked a moment later."""
import json
from contextlib import contextmanager

from utils.cooperative import give_turn

SLICE = 500


RESTORED_MESSAGE = 'The database was restored while this was read: export again.'


class RestoredWhileRead(RuntimeError):
    """What was read is two databases: nothing of it is to be sent. A route that catches
    everything lets this through, to the application's answer (``restored_refusal``)."""

    def __init__(self):
        super().__init__(RESTORED_MESSAGE)


def restored_refusal():
    """The 503 with Retry-After of a database held by another write, saying to ask again."""
    from flask import jsonify
    from utils.response import PROBLEM_CONTENT_TYPE, build_problem
    from utils.sqlite_wait import BUSY_RETRY_AFTER_SECONDS
    response = jsonify(build_problem(RESTORED_MESSAGE, 503))
    response.mimetype = PROBLEM_CONTENT_TYPE
    response.status_code = 503
    response.headers['Retry-After'] = str(BUSY_RETRY_AFTER_SECONDS)
    return response


@contextmanager
def one_database():
    """Around every read of an export: a restore committed in between fails it. The files
    generation is what a restore writes in the transaction of its rows."""
    from services.file_regen_service import current_generation
    before = current_generation()
    yield
    if current_generation() != before:
        raise RestoredWhileRead()


def in_slices(ids, fetch):
    """The rows of *ids*, in that order, as ``fetch(chunk)`` returns them (each with ``id``);
    *fetch* keeps the conditions of the listing, so a row that left them is not returned."""
    give_turn()
    for start in range(0, len(ids), SLICE):
        chunk = ids[start:start + SLICE]
        found = {row.id: row for row in fetch(chunk)}
        yield [found[i] for i in chunk if i in found]
        give_turn()


def json_array(items, default=None) -> str:
    """``json.dumps(list(items), indent=2, default=default)``, one item at a time."""
    parts = []
    for item in items:
        # A string never holds a raw newline once dumped, so only the layout moves
        parts.append(json.dumps(item, indent=2, default=default).replace('\n', '\n  '))
    return '[\n  ' + ',\n  '.join(parts) + '\n]' if parts else '[]'
