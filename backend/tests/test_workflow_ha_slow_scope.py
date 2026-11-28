"""Outside a release candidate the validation runs the slow HA bench tests (scripts/ci/ha-slow-tests.txt)
only when a path of ha-slow-paths.txt changed. The nodes run wsgi:app, so the list names the whole
backend but its tests, and of those the bench and what the slow tests import."""
import ast
import os
import pathlib

import pytest

from tests.path_lists import BACKEND, ROOT, closure, conftest_imports, covered, globs, rules

CI = ROOT / 'scripts' / 'ci'
LIST = CI / 'ha-slow-paths.txt'
# What tests/ha/cluster.py starts on each node: gunicorn -c gunicorn_config.py wsgi:app
ENTRY_POINTS = ('backend/wsgi.py', 'backend/app.py', 'backend/gunicorn_config.py', 'backend/scheduler_main.py')


def _ids():
    return [l.strip() for l in (CI / 'ha-slow-tests.txt').read_text().splitlines()
            if l.strip() and not l.lstrip().startswith('#')]


def _covered(relative):
    return covered(relative, rules(LIST))


def _backend_modules():
    for top, dirs, files in os.walk(BACKEND):
        dirs[:] = [d for d in dirs if d not in ('tests', '__pycache__', 'node_modules', 'venv', '.venv')]
        for f in files:
            yield pathlib.Path(top) / f


def test_each_slow_test_is_a_test_of_the_bench():
    ids = _ids()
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


def test_the_list_names_every_backend_file_outside_the_tests():
    files = [str(f.relative_to(ROOT)) for f in _backend_modules()]
    assert len(files) > 500
    assert [f for f in files if not _covered(f)] == []


# The code below the HA building blocks the slow tests run (a CRL number reservation, job and backup rows)
@pytest.mark.parametrize('path', ['backend/services/crl/numbering.py', 'backend/services/crl_service.py',
                                  'backend/models/background_job.py', 'backend/models/backup_archive.py',
                                  'backend/models/system_config.py', 'backend/requirements.txt'])
def test_the_code_the_slow_tests_reach_below_the_blocks_is_named(path):
    assert _covered(path)


@pytest.mark.parametrize('path', ['backend/tests/test_crl_numbering.py', 'backend/tests/test_jobs_api.py',
                                  'backend/tests/fixtures/x.pem'])
def test_a_test_outside_the_bench_is_not_named(path):
    assert not _covered(path)


def test_the_list_names_the_import_closure_of_the_slow_tests():
    ha = BACKEND / 'tests' / 'ha'
    start = {BACKEND / i.split('::')[0] for i in _ids()} | {ha / 'cluster.py'}
    start |= conftest_imports(ha / 'conftest.py') | conftest_imports()
    files = closure(start)
    assert BACKEND / 'services' / 'crl' / 'numbering.py' in files
    assert [str(f.relative_to(ROOT)) for f in sorted(files) if not _covered(str(f.relative_to(ROOT)))] == []


def test_every_pattern_matches_a_file():
    present = []
    for top, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ('.git', 'node_modules', '__pycache__')]
        present += [os.path.relpath(os.path.join(top, f), ROOT) for f in files]
    assert [p for p in globs(LIST) if not any(pathlib.PurePosixPath(t).full_match(p) for t in present)] == []
