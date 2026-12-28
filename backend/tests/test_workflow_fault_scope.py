"""The fault scenarios run on a push of dev only when a path they test changed (impact.sh against the
commit before the push), and always elsewhere: fault-scenario-paths.txt must name everything they and
the conftest import and every repository file their harness reads."""
import ast
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

from tests.path_lists import closure, conftest_imports, covered, globs, module_file, rules
from tests.workflow_support import evaluate, github_context, load, render

ROOT = pathlib.Path(__file__).resolve().parents[2]
BACKEND = ROOT / 'backend'
CI = ROOT / 'scripts' / 'ci'
PATHS = CI / 'fault-scenario-paths.txt'
IMPACT = CI / 'impact.sh'
HARNESS = 'tests.test_package_leftover_archive'
FAULTS = 'test-backend-faults'


def _patterns(path=PATHS):
    return [l.strip() for l in path.read_text().splitlines() if l.strip() and not l.lstrip().startswith('#')]


def _covered(relative):
    return covered(relative, rules(PATHS))


def _fault_files():
    globs = _patterns(CI / 'fault-scenario-tests.txt')
    return sorted({f for g in globs for f in BACKEND.glob(g)})


def _root_path(node):
    """'a/b' for ROOT / 'a' / 'b'; None for another expression; '?' when a part is not a literal."""
    parts = []
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        parts.append(node.right)
        node = node.left
    if not (isinstance(node, ast.Name) and node.id == 'ROOT') or not parts:
        return None
    if not all(isinstance(p, ast.Constant) and isinstance(p.value, str) for p in parts):
        return '?'
    return '/'.join(p.value for p in reversed(parts))


def _harness_reads():
    """The ROOT paths of the harness definitions the scenarios reach, from what they import of it."""
    harness = module_file(HARNESS)
    tree = ast.parse(harness.read_text())
    defs = {}
    for node in tree.body:
        targets = [node.name] if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else \
            [t.id for t in getattr(node, 'targets', []) if isinstance(t, ast.Name)]
        for name in targets:
            defs[name] = node
    wanted = set()
    for f in closure(_fault_files()) - {harness}:
        for node in ast.walk(ast.parse(f.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module == HARNESS:
                wanted |= {a.name for a in node.names}
    reached, todo = set(), sorted(wanted)
    while todo:
        name = todo.pop()
        if name in reached or name not in defs:
            continue
        reached.add(name)
        todo += [n.id for n in ast.walk(defs[name]) if isinstance(n, ast.Name)]
    out = set()
    for name in reached:
        nodes = list(ast.walk(defs[name]))
        # Only whole paths: ROOT / 'a' is the left side of ROOT / 'a' / 'b'
        inner = {id(n.left) for n in nodes if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)}
        out |= {p for n in nodes if id(n) not in inner and (p := _root_path(n))}
    return out


def test_the_list_names_every_module_the_scenarios_import():
    # What the conftest imports at its module level and in its autouse fixtures runs for every scenario
    files = closure(set(_fault_files()) | conftest_imports())
    assert len(files) > len(_fault_files())
    assert {BACKEND / 'tests' / 'pg_app_harness.py', BACKEND / 'security' / 'encryption.py',
            BACKEND / 'websocket' / 'events.py', BACKEND / 'services' / 'scep' / 'intune_client.py'} <= files
    missing = [str(f.relative_to(ROOT)) for f in sorted(files) if not _covered(str(f.relative_to(ROOT)))]
    assert missing == []


def test_the_list_names_every_file_the_harness_reads_for_them():
    reads = _harness_reads()
    assert 'packaging/scripts/archive-leftovers.sh' in reads
    assert '?' not in reads, 'a harness path the scenarios reach is not a literal: name it in the list'
    # The backend is linked into each box's home; the scenarios' boxes never run it (next test)
    assert [p for p in sorted(reads - {'backend'}) if not _covered(p)] == []


def test_the_list_names_every_file_the_archive_tests_read():
    """test_package_leftover_archive.py runs in these jobs too: its package files."""
    nodes = list(ast.walk(ast.parse(module_file(HARNESS).read_text())))
    inner = {id(n.left) for n in nodes if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)}
    reads = {p for n in nodes if id(n) not in inner and (p := _root_path(n))} - {'?', 'backend'}
    assert {'packaging/rpm/ucm.spec', 'packaging/debian/postinst'} <= reads
    # Two reads are not literals: the unit and the scripts, all under packaging/
    reads |= {'packaging/systemd/ucm.service', 'packaging/scripts/native-setup.sh'}
    assert [p for p in sorted(reads) if not _covered(p)] == []


def test_a_scenario_box_runs_a_stub_never_the_backend(tmp_path):
    from tests.package_leftover_chaos import LAYOUTS, _chaos_box
    box, _data, _config = _chaos_box(tmp_path, next(iter(LAYOUTS)))
    interpreter = (box.home / 'venv' / 'bin' / 'python').read_text()
    assert sys.executable not in interpreter and 'exit 4' in interpreter, interpreter


def test_every_pattern_matches_a_file():
    tracked = []
    for top, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ('.git', 'node_modules', '__pycache__')]
        tracked += [os.path.relpath(os.path.join(top, f), ROOT) for f in files]
    assert [p for p in globs(PATHS) if not any(pathlib.PurePosixPath(t).full_match(p) for t in tracked)] == []


# --- impact.sh, in a repository of its own

def _git_env():
    # Under a git hook GIT_DIR and friends point at the real repository: never inherit them
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.invalid', GIT_COMMITTER_NAME='t',
               GIT_COMMITTER_EMAIL='t@example.invalid', GIT_CONFIG_NOSYSTEM='1', HOME=os.environ.get('HOME', '/tmp'))
    return env


def _git(repo, *args):
    return subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *args],
                          cwd=repo, env=_git_env(), capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / 'repo'
    (r / 'scripts' / 'ci').mkdir(parents=True)
    (r / 'watched').mkdir()
    shutil.copy(IMPACT, r / 'scripts' / 'ci' / 'impact.sh')
    (r / 'list.txt').write_text('# watched\nwatched/**/*.sh\nother.txt\n')
    (r / 'watched' / 'a.sh').write_text('a\n')
    (r / 'other.txt').write_text('o\n')
    (r / 'unrelated.txt').write_text('u\n')
    _git(r, 'init', '-q', '-b', 'main')
    _git(r, 'add', '-A')
    _git(r, 'commit', '-q', '-m', 'base')
    return r


def _impact(repo, *args, list_='list.txt'):
    return subprocess.run(['sh', 'scripts/ci/impact.sh', list_, *args], cwd=repo, env=_git_env(),
                          capture_output=True, text=True)


def _commit(repo, path, text):
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', path)
    return _git(repo, 'rev-parse', 'HEAD')


def test_impact_is_none_when_only_other_paths_changed(repo):
    base = _git(repo, 'rev-parse', 'HEAD')
    head = _commit(repo, 'unrelated.txt', 'v\n')
    out = _impact(repo, base, head)
    assert out.returncode == 1, out.stdout + out.stderr


@pytest.mark.parametrize('path', ['watched/a.sh', 'watched/deep/er/b.sh', 'other.txt'])
def test_impact_names_a_watched_path_changed_between_two_commits(repo, path):
    base = _git(repo, 'rev-parse', 'HEAD')
    head = _commit(repo, path, 'changed\n')
    out = _impact(repo, base, head)
    assert out.returncode == 0 and path in out.stdout, out.stdout + out.stderr


def test_impact_sees_the_working_tree_and_untracked_files(repo):
    base = _git(repo, 'rev-parse', 'HEAD')
    assert _impact(repo, base).returncode == 1
    (repo / 'watched' / 'new.sh').write_text('n\n')
    out = _impact(repo, base)
    assert out.returncode == 0 and 'watched/new.sh' in out.stdout, out.stdout
    (repo / 'watched' / 'new.sh').unlink()
    (repo / 'other.txt').write_text('edited\n')
    assert _impact(repo, base).returncode == 0


def test_an_unknown_base_runs_everything(repo):
    out = _impact(repo, '0' * 40, 'HEAD')
    assert out.returncode == 0 and 'everything runs' in out.stdout, out.stdout


@pytest.mark.parametrize('content', ['# nothing\n', 'watched/a.sh\ngone/*.py\n'])
def test_an_empty_list_or_a_pattern_without_a_file_is_refused(repo, content):
    (repo / 'bad.txt').write_text(content)
    assert _impact(repo, 'HEAD', 'HEAD', list_='bad.txt').returncode == 2


# A line's `!glob` words exclude paths from that line's glob only
EXCLUDING = 'watched/** !watched/skip/**\nwatched/skip/kept/**\n'


@pytest.mark.parametrize('path, runs', [('watched/a.sh', True), ('watched/x.txt', True), ('watched/skip/b.sh', False),
                                        ('watched/skip/kept/c.sh', True), ('unrelated.txt', False)])
def test_an_exclude_leaves_out_its_paths_from_its_own_line_only(repo, path, runs):
    (repo / 'watched' / 'skip' / 'kept').mkdir(parents=True)
    for rel in ('watched/skip/b.sh', 'watched/skip/kept/c.sh'):
        (repo / rel).write_text('x\n')
    (repo / 'excl.txt').write_text(EXCLUDING)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'excl')
    base = _git(repo, 'rev-parse', 'HEAD')
    head = _commit(repo, path, 'changed\n')
    out = _impact(repo, base, head, list_='excl.txt')
    assert out.returncode == (0 if runs else 1), out.stdout + out.stderr
    (repo / path).write_text('again\n')
    assert _impact(repo, head, list_='excl.txt').returncode == (0 if runs else 1)


@pytest.mark.parametrize('content', ['!watched/**\n', 'watched/** !gone/**\n'])
def test_a_line_that_starts_with_an_exclude_or_excludes_nothing_is_refused(repo, content):
    (repo / 'bad.txt').write_text(content)
    assert _impact(repo, 'HEAD', 'HEAD', list_='bad.txt').returncode == 2


# --- the jobs

def _job():
    return load('tests.yml')['jobs'][FAULTS]


def _scope_step(job):
    return next(s for s in job['steps'] if 'impact.sh' in str(s.get('run', '')))


def _scope(tmp_path, event, ref, before, sha):
    """Runs the job's scope step, as GitHub renders it, in a clone of a small repository."""
    job = _job()
    step = _scope_step(job)
    ctx = {'github': github_context(event, ref, sha=sha, event={'before': before})}
    env = {k: render(v, ctx) for k, v in step.get('env', {}).items()}
    out = tmp_path / 'output'
    out.write_text('')
    full = {**_git_env(), **env, 'GITHUB_OUTPUT': str(out)}
    done = subprocess.run(['bash', '-e', '-c', render(step['run'], ctx)], cwd=tmp_path / 'clone', env=full,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    return dict(l.split('=', 1) for l in out.read_text().splitlines() if '=' in l)['run']


@pytest.fixture
def pushed(tmp_path):
    """A repository with this tree's list and script, and a clone of its tip as checkout leaves it."""
    src = tmp_path / 'src'
    for rel in ('scripts/ci/impact.sh', 'scripts/ci/nightly-scheduled.sh', 'scripts/ci/fault-scenario-paths.txt'):
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, src / rel)
    for rel in globs(PATHS):
        if '*' not in rel and not (src / rel).exists():
            (src / rel).parent.mkdir(parents=True, exist_ok=True)
            (src / rel).write_text('x\n')
    for rel in ('packaging/rpm/ucm.spec', 'backend/tests/test_package_leftover_archive.py', 'backend/requirements.txt', 'README.md'):
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text('x\n')
    _git(src, 'init', '-q', '-b', 'dev')
    _git(src, 'add', '-A')
    _git(src, 'commit', '-q', '-m', 'base')
    _main(src)
    return src


# The two jobs' `if:` as main carried them before the nightly run played them
UNSCHEDULED = {'test-ha-bench': "github.event_name == 'workflow_dispatch' && inputs.ha",
               'test-backend-faults': "github.event_name != 'schedule' && (github.event_name != 'workflow_dispatch' || inputs.full)"}


def _workflow(unscheduled=()):
    """This tree's tests.yml, the jobs named in `unscheduled` given back main's former `if:`."""
    lines, job = (ROOT / '.github' / 'workflows' / 'tests.yml').read_text().splitlines(), None
    for i, line in enumerate(lines):
        if line.startswith('  ') and not line.startswith('   ') and line.rstrip().endswith(':'):
            job = line.strip()[:-1]
        elif job in unscheduled and line.startswith('    if:'):
            lines[i], job = f'    if: {UNSCHEDULED[job]}', None
    return '\n'.join(lines) + '\n'


def _main(src, unscheduled=()):
    """Points main of `src` at a commit whose tests.yml schedules every job but `unscheduled`."""
    _git(src, 'checkout', '-q', '-B', 'main')
    (src / '.github' / 'workflows').mkdir(parents=True, exist_ok=True)
    (src / '.github' / 'workflows' / 'tests.yml').write_text(_workflow(unscheduled))
    _git(src, 'add', '-A')
    _git(src, 'commit', '-q', '-m', 'main')
    _git(src, 'checkout', '-q', 'dev')
    return _git(src, 'rev-parse', 'main')


def _push(tmp_path, src, path):
    before = _git(src, 'rev-parse', 'HEAD')
    sha = _commit(src, path, 'pushed\n')
    _git(tmp_path, 'clone', '-q', '--depth=1', f'file://{src}', 'clone')
    return before, sha


def test_a_push_of_dev_that_changes_nothing_they_test_skips_them(tmp_path, pushed):
    before, sha = _push(tmp_path, pushed, 'README.md')
    assert _scope(tmp_path, 'push', 'refs/heads/dev', before, sha) == 'false'


@pytest.mark.parametrize('path', ['packaging/scripts/archive-leftovers.sh', 'packaging/rpm/ucm.spec',
                                  'backend/tests/test_package_leftover_archive.py', 'backend/requirements.txt'])
def test_a_push_of_dev_that_changes_what_they_test_runs_them(tmp_path, pushed, path):
    before, sha = _push(tmp_path, pushed, path)
    assert _scope(tmp_path, 'push', 'refs/heads/dev', before, sha) == 'true'


@pytest.mark.parametrize('unscheduled', [('test-ha-bench',), ('test-backend-faults',), tuple(UNSCHEDULED)])
def test_a_push_of_dev_plays_them_while_main_does_not_schedule_them(tmp_path, pushed, unscheduled):
    _main(pushed, unscheduled)
    before, sha = _push(tmp_path, pushed, 'README.md')
    assert _scope(tmp_path, 'push', 'refs/heads/dev', before, sha) == 'true'


def test_a_push_of_dev_plays_them_when_main_cannot_be_read(tmp_path, pushed):
    _git(pushed, 'branch', '-q', '-D', 'main')
    before, sha = _push(tmp_path, pushed, 'README.md')
    assert _scope(tmp_path, 'push', 'refs/heads/dev', before, sha) == 'true'


def _nightly(repo, rev):
    return subprocess.run(['sh', str(CI / 'nightly-scheduled.sh'), rev], cwd=repo, env=_git_env(),
                          capture_output=True, text=True)


def test_nightly_scheduled_says_so_only_when_main_schedules_both_jobs(pushed):
    assert _nightly(pushed, 'main').returncode == 0
    for unscheduled in [('test-ha-bench',), ('test-backend-faults',), tuple(UNSCHEDULED)]:
        sha = _main(pushed, unscheduled)
        out = _nightly(pushed, sha)
        assert out.returncode == 1 and unscheduled[0] in out.stdout, out.stdout + out.stderr
    assert _nightly(pushed, 'dev').returncode == 1, 'a tests.yml without the jobs'
    assert _nightly(pushed, 'f' * 40).returncode == 1


@pytest.mark.parametrize('event, ref', [
    ('push', 'refs/heads/main'), ('push', 'refs/heads/feature/x'), ('pull_request', 'refs/pull/1/merge'),
    ('schedule', 'refs/heads/main'), ('workflow_dispatch', 'refs/heads/test'), ('workflow_dispatch', 'refs/heads/dev')])
def test_every_other_run_plays_them(tmp_path, pushed, event, ref):
    before, sha = _push(tmp_path, pushed, 'README.md')
    assert _scope(tmp_path, event, ref, before, sha) == 'true'


def test_a_new_branch_or_a_before_that_is_gone_plays_them(tmp_path, pushed):
    _before, sha = _push(tmp_path, pushed, 'README.md')
    assert _scope(tmp_path, 'push', 'refs/heads/dev', '0' * 40, sha) == 'true'
    assert _scope(tmp_path, 'push', 'refs/heads/dev', 'f' * 40, sha) == 'true'


def test_the_steps_after_the_scope_run_only_when_it_says_so():
    job = _job()
    steps = job['steps']
    after = steps[steps.index(_scope_step(job)) + 1:]
    assert after and any('pytest' in str(s.get('run', '')) for s in after)
    for run in ('true', 'false'):
        ctx = {'github': github_context('push', 'refs/heads/dev'), 'steps': {'scope': {'outputs': {'run': run}}}}
        assert [evaluate(s.get('if', 'success()'), ctx) for s in after] == [run == 'true'] * len(after)


@pytest.mark.parametrize('event, ref', [
    ('push', 'refs/heads/dev'), ('pull_request', 'refs/pull/1/merge'), ('schedule', 'refs/heads/main'),
    ('workflow_dispatch', 'refs/heads/test')])
def test_the_job_starts_on_every_event(event, ref):
    ctx = {'github': github_context(event, ref), 'inputs': {'ha': False, 'full': False}}
    assert evaluate(_job()['if'], ctx)


def test_the_nightly_run_plays_the_tip_of_dev():
    checkout = next(s for s in _job()['steps'] if 'actions/checkout' in s.get('uses', ''))
    ref = checkout.get('with', {}).get('ref', '')
    assert render(ref, {'github': github_context('schedule', 'refs/heads/main', sha='abc')}) == 'dev'
    assert render(ref, {'github': github_context('push', 'refs/heads/dev', sha='abc')}) == 'abc'
