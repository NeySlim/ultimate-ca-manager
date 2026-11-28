"""Outside a release candidate the validation runs the slow HA bench tests (scripts/ci/ha-slow-tests.txt)
only when a path of ha-slow-paths.txt changed: that list must name the bench, its nodes' entry points,
the HA building blocks and every backend module that imports one of them."""
import ast
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
BACKEND = ROOT / 'backend'
CI = ROOT / 'scripts' / 'ci'
# The elected scheduler, leases and locks in the database, the node registry and its commands,
# maintenance, background jobs, backup locks and restores, sessions
BLOCKS = ('services.scheduler_leader', 'services.scheduler_service', 'services.cluster_commands',
          'services.cluster_maintenance', 'models.cluster', 'services.jobs', 'utils.ha', 'utils.process_lock',
          'utils.session_store', 'services.backup.locking', 'services.backup.restore_core',
          'services.crl_scheduler_task')
# What tests/ha/cluster.py starts on each node: gunicorn -c gunicorn_config.py wsgi:app
ENTRY_POINTS = ('backend/wsgi.py', 'backend/app.py', 'backend/gunicorn_config.py', 'backend/scheduler_main.py')


def _lines(name):
    return [l.strip() for l in (CI / name).read_text().splitlines() if l.strip() and not l.lstrip().startswith('#')]


def _covered(relative):
    return any(pathlib.PurePosixPath(relative).full_match(p) for p in _lines('ha-slow-paths.txt'))


def _module_file(name):
    base = BACKEND.joinpath(*name.split('.'))
    for candidate in (base.with_suffix('.py'), base / '__init__.py'):
        if candidate.is_file():
            return candidate
    return None


def _imported(tree):
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out |= {node.module} | {f'{node.module}.{a.name}' for a in node.names}
    return out


def _backend_modules():
    for top, dirs, files in os.walk(BACKEND):
        dirs[:] = [d for d in dirs if d not in ('tests', '__pycache__', 'node_modules', 'venv', '.venv')]
        for f in files:
            if f.endswith('.py'):
                yield pathlib.Path(top) / f


def test_each_slow_test_is_a_test_of_the_bench():
    ids = _lines('ha-slow-tests.txt')
    assert len(ids) == len(set(ids)) >= 8
    for node_id in ids:
        path, name = node_id.split('::')
        assert path.startswith('tests/ha/test_'), node_id
        tree = ast.parse((BACKEND / path).read_text())
        assert name in {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}, node_id
        assert _covered(f'backend/{path}'), node_id


def test_the_list_names_the_bench_and_the_entry_points_of_its_nodes():
    bench = [str(p.relative_to(ROOT)) for p in (BACKEND / 'tests' / 'ha').rglob('*.py')]
    assert bench and [p for p in bench + list(ENTRY_POINTS) if not _covered(p)] == []


def test_the_list_names_every_building_block_and_every_module_that_imports_one():
    blocks = [_module_file(b) for b in BLOCKS]
    assert None not in blocks
    users = []
    for f in _backend_modules():
        names = _imported(ast.parse(f.read_text()))
        if any(n == b or n.startswith(b + '.') for n in names for b in BLOCKS):
            users.append(f)
    assert len(users) > len(BLOCKS)
    missing = sorted({str(f.relative_to(ROOT)) for f in blocks + users})
    assert [p for p in missing if not _covered(p)] == []


def test_the_list_names_what_the_slow_tests_import():
    files = {(BACKEND / i.split('::')[0]) for i in _lines('ha-slow-tests.txt')}
    files |= {BACKEND / 'tests' / 'ha' / 'cluster.py', BACKEND / 'tests' / 'ha' / 'conftest.py'}
    imported = {m for f in files for name in _imported(ast.parse(f.read_text())) if (m := _module_file(name))}
    assert imported
    assert [str(f.relative_to(ROOT)) for f in sorted(imported) if not _covered(str(f.relative_to(ROOT)))] == []


def test_every_pattern_matches_a_file():
    present = []
    for top, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ('.git', 'node_modules', '__pycache__')]
        present += [os.path.relpath(os.path.join(top, f), ROOT) for f in files]
    patterns = _lines('ha-slow-paths.txt')
    assert [p for p in patterns if not any(pathlib.PurePosixPath(t).full_match(p) for t in present)] == []
