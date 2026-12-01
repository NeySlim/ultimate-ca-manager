"""Real API answers kept in contracts/api/<name>.json, read by the vitest mocks.

A test calls the route and `assert_contract(name, body)`: every key of the stored answer must be in
the real one with the same JSON type, recursively (the real answer may hold more). A mock built from
the file then cannot invent a field nor give one another shape than the server's.
"""
import json
import os

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONTRACTS = os.path.join(_REPO, 'contracts', 'api')


def _kind(value):
    if value is None:
        return 'null'
    if isinstance(value, bool):
        return 'boolean'
    if isinstance(value, (int, float)):
        return 'number'
    return {str: 'string', list: 'array', dict: 'object'}[type(value)]


def shape_errors(actual, stored, path='$'):
    """Where `stored` claims a key or a type `actual` does not have."""
    if _kind(stored) != _kind(actual):
        return [f'{path}: the stored answer has {_kind(stored)}, the server {_kind(actual)}']
    if isinstance(stored, dict):
        errors = []
        for key, value in stored.items():
            if key not in actual:
                errors.append(f'{path}.{key}: not in the server answer')
            else:
                errors.extend(shape_errors(actual[key], value, f'{path}.{key}'))
        return errors
    if isinstance(stored, list) and stored:
        if not actual:
            return [f'{path}: the stored answer lists items, the server none']
        return [e for i, item in enumerate(stored)
                for e in shape_errors(actual[min(i, len(actual) - 1)], item, f'{path}[{i}]')]
    return []


def load_contract(name):
    with open(os.path.join(CONTRACTS, f'{name}.json'), encoding='utf-8') as f:
        return json.load(f)


def assert_contract(name, actual):
    contract = load_contract(name)
    errors = shape_errors(actual, contract['response'])
    assert not errors, f"contracts/api/{name}.json ({contract['route']}) no longer matches:\n" + '\n'.join(errors)
