"""An id of a row as a request writes it: a JSON number, or the same one as a text."""
import re

_DECIMAL = re.compile(r'[0-9]+')
LARGEST = 2 ** 31 - 1  # an Integer column of PostgreSQL holds no more, and SQLite overflows at 64 bits


def row_id(value):
    """The id *value* writes, None when it is not one a column can hold."""
    if isinstance(value, str) and _DECIMAL.fullmatch(value) and len(value) <= 20:
        value = int(value)
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= LARGEST else None


def row_of(model, value):
    """The *model* row *value* names, None without one."""
    from models import db
    found = row_id(value)
    return db.session.get(model, found) if found is not None else None
