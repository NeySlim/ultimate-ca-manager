"""Exports read their rows a slice at a time: the worker serves other requests in between, and a file
is whole or is not sent."""
import json
from contextlib import contextmanager

from utils.cooperative import give_turn

SLICE = 500


class ExportIncomplete(RuntimeError):
    """What was read is not one state of the database: nothing of it is to be sent."""


@contextmanager
def one_database():
    """Around every read of an export: a restore committed in between fails it. The files
    generation is what a restore writes in the transaction of its rows."""
    from services.file_regen_service import current_generation
    before = current_generation()
    yield
    if current_generation() != before:
        raise ExportIncomplete('the database was restored while the export was read')


def in_slices(ids, fetch):
    """The rows of *ids*, in that order, as ``fetch(chunk)`` returns them (each with ``id``)."""
    give_turn()
    for start in range(0, len(ids), SLICE):
        chunk = ids[start:start + SLICE]
        found = {row.id: row for row in fetch(chunk)}
        if len(found) != len(chunk):
            raise ExportIncomplete(f'{len(chunk) - len(found)} row(s) removed while the export was read')
        yield [found[i] for i in chunk]
        give_turn()


def json_array(items, default=None) -> str:
    """``json.dumps(list(items), indent=2, default=default)``, one item at a time."""
    parts = []
    for item in items:
        # A string never holds a raw newline once dumped, so only the layout moves
        parts.append(json.dumps(item, indent=2, default=default).replace('\n', '\n  '))
    return '[\n  ' + ',\n  '.join(parts) + '\n]' if parts else '[]'
