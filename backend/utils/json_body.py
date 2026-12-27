"""The JSON body of an action that works without one: absent it is empty, unreadable it is refused."""
from flask import request

from utils.response import error_response


def optional_json_object():
    """(object, None), {} without a body; (None, 400) for a body that is not a JSON object, so that no
    decision is taken with its reason lost."""
    data = request.get_json(silent=True)
    if data is None:
        if request.get_data(cache=True).strip() not in (b'', b'null'):
            return None, error_response('Invalid JSON body', 400)
        return {}, None
    if not isinstance(data, dict):
        return None, error_response('JSON body must be an object', 400)
    return data, None


def sent_json_object():
    """As optional_json_object, for a route that signs or enrols: a request without a body is refused
    by get_json itself, so that a bare POST does nothing."""
    data = request.get_json()
    if data is None:
        return {}, None
    if not isinstance(data, dict):
        return None, error_response('JSON body must be an object', 400)
    return data, None


def optional_json_text(field, absent=''):
    """(text of *field*, None), *absent* without one; (None, 400) for an unreadable body or a value that is no text."""
    data, refused = optional_json_object()
    if refused:
        return None, refused
    text = data.get(field)
    if text is not None and not isinstance(text, str):
        return None, error_response(f'{field} must be a string', 400)
    return (absent if text is None else text.strip()), None
