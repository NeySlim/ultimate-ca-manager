"""What a route accepts in its JSON body, declared once: the fields it knows, the type and
bounds of each, and the read-only ones a client may send back from a GET.

A body is judged whole before anything is written. A field nobody knows, or a value of another
type, is refused with its name: a protection sent with a typo must never be saved without effect.
"""
import json
import re
from difflib import get_close_matches
from functools import wraps

from utils.response import error_response

_SHOWN = 60


def whole_number(value):
    """``value`` as an int when it is exactly a whole number (3, 3.0, "3"), else None."""
    if isinstance(value, bool):  # True is an int in Python
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str) and re.fullmatch(r'\s*[+-]?[0-9]{1,40}\s*', value):
        return int(value)
    return None


def row_id(value):
    """``value`` as the id of a row, None when no row can have it (a 32-bit column)."""
    parsed = whole_number(value)
    return parsed if parsed is not None and 0 < parsed <= 2147483647 else None


class Field:
    """``expected`` completes "<field> must be ..."; ``fits(value)`` says whether a value does."""

    def __init__(self, expected, fits, secret=False):
        self.expected = expected
        self.fits = fits
        self.secret = secret


def number(minimum=None, maximum=None, zero=False, text=True):
    """A whole number in bounds. ``zero``: 0 is also accepted, below the minimum. ``text``:
    decimal digits in a string too, which the settings have always taken."""
    def fits(value):
        parsed = None if isinstance(value, str) and not text else whole_number(value)
        if parsed is None:
            return False
        return (zero and parsed == 0) or (
            (minimum is None or parsed >= minimum) and (maximum is None or parsed <= maximum))
    bounds = (f' between {minimum} and {maximum}' if minimum is not None and maximum is not None
              else f' of at least {minimum}' if minimum is not None else '')
    return Field(f'a whole number{bounds}' + (', or 0' if zero else ''), fits)


def text(maximum=None, secret=False):
    return Field('a text' + (f' of at most {maximum} characters' if maximum else ''),
                 lambda v: isinstance(v, str) and (maximum is None or len(v) <= maximum), secret)


def choice(*values):
    return Field('one of: ' + ', '.join(values), lambda v: isinstance(v, str) and v in values)


def nullable(field):
    return Field(f'{field.expected}, or null', lambda v: v is None or field.fits(v), field.secret)


def one_of(*fields):
    return Field(' or '.join(f.expected for f in fields), lambda v: any(f.fits(v) for f in fields),
                 any(f.secret for f in fields))


# A JSON boolean: "false" is a text, and no text is ever a yes
BOOL = Field('true or false', lambda v: isinstance(v, bool))
TEXTS = Field('a list of texts', lambda v: isinstance(v, list) and all(isinstance(i, str) for i in v))
LIST = Field('a list', lambda v: isinstance(v, list))
OBJECT = Field('an object', lambda v: isinstance(v, dict))
# An id, as a number or as its digits
ID = Field('an id', lambda v: row_id(v) is not None)
# An id, or nothing chosen (null, or the empty value of a list box)
OPTIONAL_ID = Field('an id, or null', lambda v: v is None or v == '' or row_id(v) is not None)
# Known here, judged by the route itself with its own message
CHECKED = Field('a value the route accepts', lambda v: True)
CHECKED_SECRET = Field('a value the route accepts', lambda v: True, secret=True)

_KINDS = ((bool, 'a boolean'), ((int, float), 'a number'), (str, 'a text'), (list, 'a list'), (dict, 'an object'))


def _shown(value, secret):
    if value is None:
        return 'null'
    if secret:
        return next((name for kind, name in _KINDS if isinstance(value, kind)), 'a value')
    written = json.dumps(value, ensure_ascii=False)
    return written if len(written) <= _SHOWN else written[:_SHOWN] + '...'


def _snake(name):
    return re.sub(r'(?<=[a-z0-9])(?=[A-Z])', '_', name).replace('-', '_').lower()


class Body:
    """The fields of one route. ``read_only``: what its GET adds, taken without effect."""

    def __init__(self, fields, read_only=()):
        self.fields = dict(fields)
        self.read_only = frozenset(read_only) - self.fields.keys()

    def refusal(self, data, prefix=''):
        """``(message, details)`` of the first field refused, None when every one is accepted."""
        for name, value in data.items():
            field = self.fields.get(name)
            shown_name = f'{prefix}{name}'[:120]
            if field is None:
                if name in self.read_only:
                    continue
                close = get_close_matches(_snake(name), self.fields, n=1, cutoff=0.55)
                details = {'reason': 'unknown_field', 'field': shown_name}
                if close:
                    details['suggestion'] = f'{prefix}{close[0]}'
                    return f'Unknown field: {shown_name}. Did you mean {prefix}{close[0]}?', details
                return (f'Unknown field: {shown_name}. Accepted fields: '
                        + ', '.join(self.fields), details)
            if not field.fits(value):
                received = _shown(value, field.secret)
                return (f'{shown_name} must be {field.expected} (received {received})',
                        {'reason': 'invalid_value', 'field': shown_name,
                         'expected': field.expected, 'received': received})
        return None

    def refuse(self, data, prefix=''):
        """The 400 answer of ``refusal``, None when the body is accepted."""
        refused = self.refusal(data, prefix)
        return error_response(refused[0], 400, details=refused[1]) if refused else None


def accepts(body):
    """Judge the JSON body against ``body`` before the view runs; placed under ``require_auth``.
    A missing or malformed body is left to the view, which has its own answer."""
    def decorate(view):
        @wraps(view)
        def checked(*args, **kwargs):
            from flask import request
            data = request.get_json(silent=True)
            if data is not None:
                if not isinstance(data, dict):
                    return error_response('Request body must be a JSON object', 400)
                refused = body.refuse(data)
                if refused:
                    return refused
            return view(*args, **kwargs)
        return checked
    return decorate
