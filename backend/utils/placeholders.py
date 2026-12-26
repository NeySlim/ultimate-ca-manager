"""``{{ name | filter }}`` placeholders, shared by the HTTP deploy targets and the webhook payloads.

One pass over the template: what a value holds is never read as a placeholder.
"""
import base64
import json
import re
from urllib.parse import quote

NAME = r'[A-Za-z_][A-Za-z0-9_]*'
FILTERS = ('raw', 'json', 'jsonstr', 'b64', 'urlencode')
MAX_TEMPLATE_CHARS = 64 * 1024


def pattern(name: str = NAME):
    """The placeholder whose name matches *name*."""
    return re.compile(r'\{\{\s*(' + name + r')\s*(?:\|\s*([A-Za-z0-9]+)\s*)?\}\}')


def parse(template: str, regex, is_known, default_filter: str = 'raw') -> list:
    """(name, filter) pairs named by *template*; ValueError on an unknown or
    malformed one, so a typo cannot leave a literal placeholder in a request."""
    found = []
    # A '{{' left once the valid placeholders are gone opens a malformed one.
    rest = regex.sub(' ', template or '')
    if '{{' in rest:
        raise ValueError(f"Malformed template placeholder: {rest[rest.index('{{'):][:60]} "
                         "(expected {{name}} or {{name|filter}})")
    for match in regex.finditer(template or ''):
        name, flt = match.group(1), (match.group(2) or default_filter).lower()
        if not is_known(name):
            raise ValueError(f"Unknown template variable: {name}")
        if flt not in FILTERS:
            raise ValueError(f"Unknown template filter: {flt} (use json, jsonstr, b64 or urlencode)")
        found.append((name, flt))
    return found


def apply_filter(value, flt: str) -> str:
    """*value* as the filter writes it; only ``json`` takes something else than text."""
    if flt == 'json':
        return json.dumps(value)
    if flt == 'jsonstr':
        return json.dumps(value)[1:-1]
    if flt == 'b64':
        return base64.b64encode(value.encode()).decode()
    if flt == 'urlencode':
        return quote(value, safe='')
    return value


def substitute(template: str, regex, rendered, default_filter: str = 'raw') -> str:
    """Every placeholder replaced by ``rendered(name, filter)``."""
    return regex.sub(lambda m: rendered(m.group(1), (m.group(2) or default_filter).lower()), template or '')
