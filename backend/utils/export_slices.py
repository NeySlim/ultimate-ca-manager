"""Exports read their rows a slice at a time: the worker serves other requests in between, and a file
is whole or is not sent."""
import json

from utils.cooperative import give_turn

SLICE = 500


class ExportIncomplete(RuntimeError):
    """A row listed for the export was gone when its turn to be read came."""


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
