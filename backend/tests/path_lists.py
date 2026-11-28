"""The path lists impact.sh reads, and the import closure their guard tests check them against.

A list line is a glob (`*` within a name, `**` across directories) optionally followed by `!glob` words:
it names the paths its glob matches and none of its excludes match."""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
BACKEND = ROOT / 'backend'


def rules(path):
    out = []
    for line in pathlib.Path(path).read_text().splitlines():
        words = line.split()
        if words and not words[0].startswith('#'):
            out.append((words[0], [w[1:] for w in words[1:] if w.startswith('!')]))
    return out


def globs(path):
    """Every glob of the list, the excludes included."""
    return [g for pattern, excludes in rules(path) for g in [pattern, *excludes]]


def covered(relative, lines):
    p = pathlib.PurePosixPath(relative)
    return any(p.full_match(g) and not any(p.full_match(x) for x in ex) for g, ex in lines)


def module_file(name):
    base = BACKEND.joinpath(*name.split('.'))
    for candidate in (base.with_suffix('.py'), base / '__init__.py'):
        if candidate.is_file():
            return candidate
    return None


def _package(origin, level):
    """The dotted package a relative import of `level` in the file `origin` starts from."""
    parts = list(origin.relative_to(BACKEND).parent.parts)
    return '.'.join(parts[:len(parts) - level + 1]) if level - 1 <= len(parts) else None


def imports(tree, origin=None):
    """Every repository module an import anywhere in `tree` names, function bodies and relative imports
    (when `origin`, the file of `tree`, is given) included."""
    out = set()
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module
            if node.level:
                package = _package(origin, node.level) if origin else None
                if package is None:
                    continue
                module = '.'.join(p for p in (package, node.module) if p)
            if module:
                names = [module] + [f'{module}.{a.name}' for a in node.names]
        for name in names:
            parts = name.split('.')
            for i in range(1, len(parts) + 1):
                found = module_file('.'.join(parts[:i]))
                if found:
                    out.add(found)
    return out


def closure(start):
    seen, todo = set(), list(start)
    while todo:
        f = todo.pop()
        if f not in seen:
            seen.add(f)
            todo += imports(ast.parse(f.read_text()), f)
    return seen


def _autouse(fn):
    return any(isinstance(d, ast.Call) and any(k.arg == 'autouse' and getattr(k.value, 'value', False) is True
                                               for k in d.keywords) for d in fn.decorator_list)


def conftest_imports(conftest=BACKEND / 'tests' / 'conftest.py'):
    """What a conftest imports for every test: its module level and the bodies of its autouse fixtures."""
    body = [n for n in ast.parse(conftest.read_text()).body
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            or (not isinstance(n, ast.ClassDef) and _autouse(n))]
    return {conftest} | imports(ast.Module(body=body, type_ignores=[]), conftest)
