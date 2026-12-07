"""The paths of the served API description (/api/docs), generated from the route table.

Every /api/v2 rule is described by its methods, its typed path parameters and the first line of its
docstring; bodies and answers are in docs/API_REFERENCE.md. Read from the rules, it cannot fall behind.
"""
import re

BASE_PATH = '/api/v2'
_IGNORED = {'HEAD', 'OPTIONS'}
_VARIABLE = re.compile(r'<(?:([^:<>]+):)?([^<>]+)>')
_TYPES = {'int': 'integer', 'float': 'number'}


def _summary(view):
    doc = (getattr(view, '__doc__', None) or '').strip()
    return doc.splitlines()[0].strip() if doc else ''


def route_table_paths(app, base=BASE_PATH):
    """``{path: {method: operation}}`` for every rule under *base*, paths relative to it."""
    paths, seen = {}, set()
    for rule in sorted(app.url_map.iter_rules(), key=lambda r: (r.rule, r.endpoint)):
        if not rule.rule.startswith(base + '/'):
            continue
        path = _VARIABLE.sub(r'{\2}', rule.rule[len(base):])
        parameters = [{'name': name, 'in': 'path', 'required': True, 'type': _TYPES.get(converter, 'string')}
                      for converter, name in _VARIABLE.findall(rule.rule)]
        tag = path.strip('/').split('/')[0]
        view = app.view_functions.get(rule.endpoint)
        for method in sorted(rule.methods - _IGNORED):
            # One endpoint may serve several rules: each operation keeps its own id
            operation_id = f'{rule.endpoint}.{method.lower()}'
            while operation_id in seen:
                operation_id += '_'
            seen.add(operation_id)
            operation = {
                'operationId': operation_id,
                'tags': [tag],
                'summary': _summary(view) or f'{method} {path}',
                'parameters': parameters,
                'responses': {'default': {'description': 'See docs/API_REFERENCE.md'}},
            }
            paths.setdefault(path, {})[method.lower()] = operation
    return paths
