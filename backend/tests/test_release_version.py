"""Release version chain: grammar, conversions, notes, branch guard, version files.

The workflow steps are the real `run:` blocks of the YAML, executed in bash; nothing compares text.
"""
import functools
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time

import pytest
import yaml

from services import updates

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'scripts' / 'ci' / 'release_version.py'
WORKFLOWS = ROOT / '.github' / 'workflows'
BASH = shutil.which('bash')


@pytest.fixture(autouse=True)
def _no_inherited_git_environment(monkeypatch):
    """A commit hook exports GIT_DIR and friends: scratch repositories must not inherit them."""
    for key in [k for k in os.environ if k.startswith('GIT_')]:
        monkeypatch.delenv(key)

# Major.Build for this line, X.Y.Z for the maintenance releases of the previous one
ACCEPTED = ['3.0', '3.1', '3.0-rc1', '2.254.2', '2.254.2-rc1']
REFUSED = ['3.0.0', '2.254-1', 'v3', 'v3.0', '', '3', '3.0-dev', '3.0.', '3.0-rc', '3.0-beta1', '03.0',
           '3.0.1.1', '3.0\n']

pytestmark = pytest.mark.skipif(BASH is None, reason='bash is required')


def _load():
    spec = importlib.util.spec_from_file_location('release_version', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cli(*args, stdin=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, capture_output=True, text=True)


@functools.lru_cache(maxsize=None)
def _workflow(name):
    return yaml.safe_load((WORKFLOWS / name).read_text())


def _step(workflow, job, name, index=0):
    data = _workflow(workflow)
    steps = [s for s in data['jobs'][job]['steps'] if s.get('name') == name]
    return steps[index]


def _run_step(step, cwd, env=None, subst=None):
    script = step['run']
    for old, new in (subst or {}).items():
        script = script.replace(old, new)
    full = {**os.environ, **{k: str(v) for k, v in (step.get('env') or {}).items() if '${{' not in str(v)},
            **(env or {})}
    return subprocess.run([BASH, '-e', '-c', script], cwd=cwd, env=full, capture_output=True, text=True)


# ---- 1. grammar, by every validation of the repository -------------------------------------------

@pytest.mark.parametrize('v', ACCEPTED)
def test_the_script_accepts_the_release_forms(v):
    assert _cli('validate', v).returncode == 0


@pytest.mark.parametrize('v', REFUSED)
def test_the_script_refuses_the_rest(v):
    assert _cli('validate', v).returncode == 1


def _validations(tmp_path, version):
    """Runs each real validation step of the repository with `version`; returns {label: returncode}."""
    out = {}
    out_file = tmp_path / 'gh_output'
    env = {'GITHUB_OUTPUT': str(out_file), 'INPUT_VERSION': version}
    out['build-deb'] = _run_step(_step('build-release.yml', 'build-deb', 'Extract version'), ROOT, env).returncode
    out['validate-tag'] = _run_step(_step('build-release.yml', 'validate-tag', 'Validate the tag grammar'), ROOT,
                                    {'GITHUB_REF': f'refs/tags/v{version}'}).returncode
    smoke = _workflow('release-smoke.yml')
    for job, body in smoke['jobs'].items():
        step = next(s for s in body['steps'] if s.get('name') == 'Resolve version')
        out[job] = _run_step(step, ROOT, {'GITHUB_OUTPUT': str(out_file), 'EVENT_NAME': 'workflow_dispatch',
                                          'INPUT_VERSION': version, 'INPUT_IMAGE': 'x/ucm'}).returncode
    assert len(out) == 6
    return out


@pytest.mark.parametrize('v', ACCEPTED)
def test_every_validation_accepts(tmp_path, v):
    assert set(_validations(tmp_path, v).values()) == {0}


@pytest.mark.parametrize('v', [r for r in REFUSED if r not in ('', '3.0\n')])
def test_every_validation_refuses(tmp_path, v):
    assert 0 not in _validations(tmp_path, v).values()


# ---- 2. conversions ----------------------------------------------------------------------------

@pytest.mark.parametrize('v,deb,tar,fv,npm', [
    ('3.0', '3.0', '3.0', '3.0', '3.0.0'),
    ('3.1', '3.1', '3.1', '3.1', '3.1.0'),
    ('3.0-rc1', '3.0~rc1', '3.0_rc1', '3.0.rc1', '3.0.0-rc1'),
    ('2.254.2', '2.254.2', '2.254.2', '2.254.2', '2.254.2'),
    ('2.254.2-rc1', '2.254.2~rc1', '2.254.2_rc1', '2.254.2.rc1', '2.254.2-rc1'),
])
def test_conversions(v, deb, tar, fv, npm):
    assert _cli('deb', v).stdout.strip() == deb
    assert _cli('rpm', v).stdout.strip() == deb
    assert _cli('tar', v).stdout.strip() == tar
    assert _cli('file', v).stdout.strip() == fv
    assert _cli('npm', v).stdout.strip() == npm
    assert re.fullmatch(r'\d+\.\d+\.\d+(-rc\d+)?', npm)


def _stamp(tmp_path, job, version):
    """The real `Stamp release version` step of *job*, run on copies of the two npm files."""
    work = tmp_path / job
    (work / 'frontend').mkdir(parents=True)
    (work / 'scripts').mkdir()
    (work / 'scripts' / 'ci').symlink_to(ROOT / 'scripts' / 'ci')
    for f in ('package.json', 'package-lock.json'):
        shutil.copy(ROOT / 'frontend' / f, work / 'frontend' / f)
    step = _step('build-release.yml', job, 'Stamp release version')
    r = _run_step(step, work, subst={'${{ steps.version.outputs.version }}': version,
                                     '${{ needs.build-deb.outputs.version }}': version})
    assert r.returncode == 0, r.stderr
    pkg = json.loads((work / 'frontend' / 'package.json').read_text())
    lock = json.loads((work / 'frontend' / 'package-lock.json').read_text())
    return (work / 'VERSION').read_text(), pkg['version'], lock['version'], lock['packages']['']['version']


@pytest.mark.skipif(shutil.which('node') is None, reason='node is required')
@pytest.mark.parametrize('job', ['build-deb', 'build-rpm', 'build-docker', 'build-docker-fips'])
@pytest.mark.parametrize('v,npm', [('3.0', '3.0.0'), ('3.0-rc1', '3.0.0-rc1'), ('2.254.2', '2.254.2')])
def test_every_stamp_step_writes_the_npm_form(tmp_path, job, v, npm):
    assert _stamp(tmp_path, job, v) == (v, npm, npm, npm)


@pytest.mark.skipif(shutil.which('dpkg') is None, reason='dpkg is required')
def test_dpkg_ranks_the_converted_versions():
    order = [_load().deb_version(v) for v in ('2.254.2-rc1', '2.254.2', '3.0-rc1', '3.0', '3.1')]
    for lo, hi in zip(order, order[1:]):
        assert subprocess.run(['dpkg', '--compare-versions', lo, 'lt', hi]).returncode == 0, (lo, hi)


# ---- 3. release notes --------------------------------------------------------------------------

CHANGELOG = """# Changelog

## [Unreleased]

### Added
- Next thing.

## [3.0] - 2026-12-20

### Added
- Phare thing.

## [2.254.1] - 2026-11-14
- Maintenance fix.

## [2.254] - 2026-11-13
- Last 2.x.
"""


def _notes(tmp_path, version, text=CHANGELOG):
    (tmp_path / 'CHANGELOG.md').write_text(text)
    return _cli('notes', version, str(tmp_path / 'CHANGELOG.md'))


def test_a_rc_takes_the_unreleased_section(tmp_path):
    r = _notes(tmp_path, '3.1-rc1')
    assert r.returncode == 0, r.stderr
    assert 'Next thing.' in r.stdout and 'Phare thing' not in r.stdout and 'Maintenance' not in r.stdout


def test_a_stable_takes_its_own_section(tmp_path):
    r = _notes(tmp_path, '3.0')
    assert r.returncode == 0, r.stderr
    assert 'Phare thing.' in r.stdout and 'Next thing' not in r.stdout and 'Maintenance' not in r.stdout


def test_a_three_segment_section_is_extracted_alone(tmp_path):
    r = _notes(tmp_path, '2.254.1')
    assert 'Maintenance fix.' in r.stdout and 'Last 2.x' not in r.stdout
    r = _notes(tmp_path, '2.254')
    assert 'Last 2.x.' in r.stdout and 'Maintenance' not in r.stdout


@pytest.mark.parametrize('version,text', [
    ('3.1', CHANGELOG),
    ('3.1-rc1', CHANGELOG.replace('## [Unreleased]', '## [Later]')),
    ('3.1-rc1', CHANGELOG.replace('### Added\n- Next thing.\n', '', 1)),
    ('3.0', CHANGELOG.replace('### Added\n- Phare thing.\n', '', 1)),
    ('3.0-rc1', '## [Unreleased]\n\n## [3.0-rc1] - 2026-12-01\n\n## [3.0] - 2026-12-20\n- X.\n'),
    ('3.0', '## [3.0] - 2026-12-20\n\n   \n## [2.254] - 2026-11-13\n- Old.\n'),
])
def test_a_missing_or_empty_section_fails_explicitly(tmp_path, version, text):
    r = _notes(tmp_path, version, text)
    assert r.returncode == 1 and r.stdout == ''
    assert 'CHANGELOG' in r.stderr
    assert f'[{version}]' in r.stderr
    if '-rc' in version:
        assert '[Unreleased]' in r.stderr


def test_a_rc_with_an_empty_own_section_falls_back_to_unreleased(tmp_path):
    text = CHANGELOG.replace('## [3.0] - 2026-12-20', '## [3.0-rc1] - 2026-12-01\n\n## [3.0] - 2026-12-20')
    r = _notes(tmp_path, '3.0-rc1', text)
    assert r.returncode == 0, r.stderr
    assert 'Next thing.' in r.stdout


def test_a_section_of_subheadings_only_has_no_entries(tmp_path):
    empty = '### Added\n\n### Fixed\n'
    rc = f'## [Unreleased]\n{empty}\n## [3.0-rc1] - 2026-12-01\n{empty}\n## [3.0] - 2026-12-20\n{empty}'
    assert _notes(tmp_path, '3.0', rc).returncode == 1
    assert _notes(tmp_path, '3.0-rc1', rc).returncode == 1
    own = rc.replace('## [Unreleased]\n' + empty, '## [Unreleased]\n### Added\n- Next.\n')
    r = _notes(tmp_path, '3.0-rc1', own)
    assert r.returncode == 0 and 'Next.' in r.stdout


def test_the_fallback_heading_does_not_bite_on_a_longer_version():
    rv = _load()
    text = '## 2.254.1\n- three\n\n## 2.254\n- two\n'
    assert 'two' in rv.changelog_section('2.254', text) and 'three' not in rv.changelog_section('2.254', text)
    assert 'three' in rv.changelog_section('2.254.1', text) and 'two' not in rv.changelog_section('2.254.1', text)


def test_a_rc_with_a_section_of_its_own_name_takes_that_section(tmp_path):
    text = CHANGELOG.replace('## [3.0] - 2026-12-20', '## [3.0-rc1] - 2026-12-01\n- Named.\n\n## [3.0] - 2026-12-20')
    r = _notes(tmp_path, '3.0-rc1', text)
    assert r.returncode == 0 and 'Named.' in r.stdout and 'Next thing.' not in r.stdout


def test_a_rc_section_is_used_when_unreleased_is_empty(tmp_path):
    text = '## [Unreleased]\n\n## [3.0-rc1] - 2026-12-01\n- Named.\n\n## [2.254] - 2026-11-13\n- Old.\n'
    r = _notes(tmp_path, '3.0-rc1', text)
    assert r.returncode == 0, r.stderr
    assert 'Named.' in r.stdout and 'Old.' not in r.stdout


def test_a_corrective_release_candidate_takes_unreleased(tmp_path):
    r = _notes(tmp_path, '2.254.2-rc1')
    assert 'Next thing.' in r.stdout and 'Maintenance' not in r.stdout


def test_the_history_command_is_gone(tmp_path):
    assert _notes(tmp_path, '3.0').returncode == 0
    assert _cli('history', '3.0', str(tmp_path / 'CHANGELOG.md')).returncode == 2


def _notes_step(tmp_path, v, changelog, env=None):
    work = tmp_path / 'w'
    (work / 'scripts').mkdir(parents=True)
    (work / 'scripts' / 'ci').symlink_to(ROOT / 'scripts' / 'ci')
    (work / 'CHANGELOG.md').write_text(changelog)
    step = _step('build-release.yml', 'release', 'Generate release notes')
    result = _run_step(step, work, subst={'${{ needs.build-deb.outputs.version }}': v,
                                          '${{ github.repository }}': 'o/r'}, env=env)
    return result, work / 'notes.md'


@pytest.mark.parametrize('v', ACCEPTED)
def test_the_release_notes_step_names_the_published_files(tmp_path, v):
    """The real notes step, run on a scratch tree: install links name the files the build publishes."""
    changelog = (f'## [Unreleased]\n- Marker.\n\n' if '-rc' in v else f'## [{v}] - 2026-11-30\n- Marker.\n\n')
    result, notes = _notes_step(tmp_path, v, changelog + '## [2.200] - 2026-01-01\n- Old.\n')
    assert result.returncode == 0, result.stderr
    text = notes.read_text()
    for name in _load().asset_names(v).values():
        assert name in text, name
    assert f'releases/download/v{v}/' in text and 'Marker.' in text
    # earlier sections are not copied: a link to the CHANGELOG at the tag stands in
    assert 'Old.' not in text and 'Recent release history' not in text
    assert f'https://github.com/o/r/blob/v{v}/CHANGELOG.md' in text


@pytest.mark.parametrize('v', ['3.0', '3.0-rc1'])
def test_every_link_of_the_release_notes_is_absolute(tmp_path, v):
    """A release page resolves no relative link: each one names the repository, the docs at the tag."""
    result, notes = _notes_step(tmp_path, v, '## [Unreleased]\n- x\n' if '-rc' in v else f'## [{v}] - d\n- x\n')
    assert result.returncode == 0, result.stderr
    links = re.findall(r'\]\(([^)]+)\)', notes.read_text())
    assert links and all(link.startswith('https://') for link in links), links
    for doc in ('docs/installation/README.md', 'UPGRADE.md'):
        assert f'https://github.com/o/r/blob/v{v}/{doc}' in links, doc
        assert (ROOT / doc).is_file(), doc


@pytest.mark.parametrize('v,changelog', [('3.0', '## [Unreleased]\n- x\n'), ('3.0-rc1', '## [2.254] - d\n- x\n')])
def test_the_release_notes_step_fails_without_its_section(tmp_path, v, changelog):
    result, notes = _notes_step(tmp_path, v, changelog)
    assert result.returncode != 0
    assert 'CHANGELOG' in result.stdout + result.stderr



@pytest.mark.parametrize('v', ['3.0', '2.254.1'])
def test_a_rehearsed_stable_without_its_section_takes_unreleased_with_a_warning(tmp_path, v):
    """A stable is rehearsed before its bump commit: the dry run borrows [Unreleased], the tag run stays strict."""
    changelog = '## [Unreleased]\n- Marker.\n\n## [2.200] - 2026-01-01\n- Old.\n'
    result, notes = _notes_step(tmp_path, v, changelog, env={'REHEARSAL': 'true'})
    assert result.returncode == 0, result.stderr
    assert 'Marker.' in notes.read_text() and 'Old.' not in notes.read_text()
    assert f'::warning::CHANGELOG.md has no [{v}] section' in result.stdout + result.stderr
    for strict in ({'REHEARSAL': 'false'}, {'REHEARSAL': ''}):
        assert _notes_step(tmp_path / ('s' + strict['REHEARSAL']), v, changelog, env=strict)[0].returncode != 0


def _notes_with_text(tmp_path, v, text):
    work = tmp_path / 'w'
    (work / 'docs' / 'releases').mkdir(parents=True)
    (work / 'docs' / 'releases' / f'{v}.md').write_text(text)
    return _notes_step(tmp_path, v, f'## [{v}] - 2026-11-30\n- Marker.\n')


def test_a_written_release_text_replaces_the_changelog_list(tmp_path):
    result, notes = _notes_with_text(tmp_path, '3.0', '# UCM 3.0 Phare\n\nHand written.\n')
    assert result.returncode == 0, result.stderr
    text = notes.read_text()
    assert text.startswith('# UCM 3.0 Phare\n\nHand written.\n')
    assert "What's Changed" not in text and 'Marker.' not in text
    assert '**Full list of changes:** [CHANGELOG.md](https://github.com/o/r/blob/v3.0/CHANGELOG.md)' in text
    assert '**Upgrading:** [UPGRADE.md](https://github.com/o/r/blob/v3.0/UPGRADE.md)' in text
    assert '## Installation' in text and text.index('Hand written.') < text.index('---') < text.index('## Installation')


def test_an_empty_release_text_keeps_the_changelog_list(tmp_path):
    result, notes = _notes_with_text(tmp_path, '3.0', '')
    assert result.returncode == 0, result.stderr
    assert "What's Changed" in notes.read_text() and 'Marker.' in notes.read_text()


def test_a_written_text_does_not_lift_the_changelog_section_check(tmp_path):
    work = tmp_path / 'w'
    (work / 'docs' / 'releases').mkdir(parents=True)
    (work / 'docs' / 'releases' / '3.0.md').write_text('Text.\n')
    result, _ = _notes_step(tmp_path, '3.0', '## [Unreleased]\n- x\n')
    assert result.returncode != 0


def _text_for(tmp_path, v, name, changelog, env=None):
    work = tmp_path / 'w'
    (work / 'docs' / 'releases').mkdir(parents=True)
    if name:
        (work / 'docs' / 'releases' / name).write_text('Summary for users.\n')
    return _notes_step(tmp_path, v, changelog, env=env)


def test_a_release_candidate_shows_the_text_of_its_version(tmp_path):
    result, notes = _text_for(tmp_path, '3.2-rc1', '3.2.md', '## [Unreleased]\n- Marker.\n')
    assert result.returncode == 0, result.stderr
    assert notes.read_text().startswith('Summary for users.\n') and 'Marker.' not in notes.read_text()


def test_a_stable_from_3_2_refuses_to_publish_without_its_text(tmp_path):
    result, _ = _text_for(tmp_path, '3.2', None, '## [3.2] - 2026-12-01\n- Marker.\n')
    assert result.returncode != 0
    assert 'docs/releases/3.2.md is missing' in result.stdout + result.stderr
    ok, notes = _text_for(tmp_path / 'with', '3.2', '3.2.md', '## [3.2] - 2026-12-01\n- Marker.\n')
    assert ok.returncode == 0, ok.stderr
    assert notes.read_text().startswith('Summary for users.\n')


def test_a_rehearsed_stable_without_its_text_only_warns(tmp_path):
    result, notes = _text_for(tmp_path, '3.2', None, '## [Unreleased]\n- Marker.\n', env={'REHEARSAL': 'true'})
    assert result.returncode == 0, result.stderr
    assert '::warning::docs/releases/3.2.md is missing' in result.stdout + result.stderr
    assert 'Marker.' in notes.read_text()


@pytest.mark.parametrize('v', ['3.1', '2.254.3', '3.2-rc1'])
def test_the_text_is_not_required_before_3_2_nor_for_a_rc_or_the_2x(tmp_path, v):
    changelog = '## [Unreleased]\n- Marker.\n' if '-rc' in v else f'## [{v}] - 2026-12-01\n- Marker.\n'
    result, notes = _text_for(tmp_path, v, None, changelog)
    assert result.returncode == 0, result.stderr
    assert "What's Changed" in notes.read_text() and 'Marker.' in notes.read_text()


@pytest.mark.parametrize('v,needed', [('3.2', True), ('3.10', True), ('4.0', True), ('3.2.1', True),
                                       ('3.2-rc1', False), ('3.1', False), ('3.1.1', False), ('3.0.2', False),
                                       ('2.254.3', False)])
def test_the_tag_is_refused_before_any_build_without_its_text(tmp_path, v, needed):
    step = _step('build-release.yml', 'validate-tag', 'Check the written release text')
    bare = _run_step(step, tmp_path, env={'GITHUB_REF': f'refs/tags/v{v}'})
    assert (bare.returncode != 0) == needed, bare.stdout + bare.stderr
    if needed:
        assert f'docs/releases/{v}.md is missing' in bare.stdout
        (tmp_path / 'docs' / 'releases').mkdir(parents=True)
        (tmp_path / 'docs' / 'releases' / f'{v}.md').write_text('Summary.\n')
        assert _run_step(step, tmp_path, env={'GITHUB_REF': f'refs/tags/v{v}'}).returncode == 0


@pytest.mark.parametrize('v,changelog,refused', [
    ('3.2', '## [Unreleased]\n- x\n', True),
    ('3.2', '## [3.2] - 2026-12-01\n- x\n', False),
    ('3.2-rc1', '## [3.1] - 2026-11-30\n- x\n', True),
    ('3.2-rc1', '## [Unreleased]\n- x\n', False),
])
def test_the_tag_is_refused_before_any_build_without_its_changelog_section(tmp_path, v, changelog, refused):
    step = _step('build-release.yml', 'validate-tag', 'Check the CHANGELOG section')
    (tmp_path / 'scripts').mkdir()
    (tmp_path / 'scripts' / 'ci').symlink_to(ROOT / 'scripts' / 'ci')
    (tmp_path / 'CHANGELOG.md').write_text(changelog)
    result = _run_step(step, tmp_path, env={'GITHUB_REF': f'refs/tags/v{v}'})
    assert (result.returncode != 0) == refused, result.stdout + result.stderr
    if refused:
        assert 'CHANGELOG.md has no [' in result.stderr


def test_the_changelog_check_runs_where_the_text_check_runs():
    text = _step('build-release.yml', 'validate-tag', 'Check the written release text')
    changelog = _step('build-release.yml', 'validate-tag', 'Check the CHANGELOG section')
    assert changelog['if'] == text['if']


def test_the_text_check_runs_before_the_images_on_a_tag_only():
    jobs = _workflow('build-release.yml')['jobs']
    step = _step('build-release.yml', 'validate-tag', 'Check the written release text')
    assert step['if'] == "startsWith(github.ref, 'refs/tags/') && inputs.dry_run != true"
    for job in ('docker-manifest', 'docker-fips-manifest', 'release'):
        needs = jobs[job].get('needs', [])
        assert 'validate-tag' in (needs if isinstance(needs, list) else [needs]) or _depends_on(jobs, job, 'validate-tag'), job


def _depends_on(jobs, job, target, seen=None):
    seen = seen or set()
    needs = jobs[job].get('needs', [])
    for n in (needs if isinstance(needs, list) else [needs]):
        if n == target or (n not in seen and not seen.add(n) and _depends_on(jobs, n, target, seen)):
            return True
    return False


def test_the_notes_step_reads_the_rehearsal_flag_from_the_dispatch():
    step = _step('build-release.yml', 'release', 'Generate release notes')
    assert step['env']['REHEARSAL'] == '${{ inputs.dry_run }}'


def test_a_rehearsal_does_not_relax_the_notes_of_a_rc_or_a_present_section(tmp_path):
    r = _notes(tmp_path, '3.0', CHANGELOG)
    rr = _cli('notes', '3.0', str(tmp_path / 'CHANGELOG.md'), '--rehearsal')
    assert rr.returncode == 0 and rr.stdout == r.stdout and '::warning::' not in rr.stderr
    assert _notes(tmp_path, '3.0-rc1', '## [2.254] - d\n- x\n').returncode == 1
    assert _cli('notes', '3.0-rc1', str(tmp_path / 'CHANGELOG.md'), '--rehearsal').returncode == 1


GITHUB_BODY_LIMIT = 125_000  # a longer release body is refused with HTTP 422
KEPT_WHOLE = ('Security', 'Upgrade notes')
SECURITY_PAST_THE_BUDGET = 248  # entries in each of them: together over the budget, under the limit
_NOTE = re.compile(r'(?P<names>.+) lists? (?P<n>[0-9]+) of (?P<m>[0-9]+) entries to fit the release page: '
                   r'the rest is in \[CHANGELOG\.md\]\((?P<url>[^)]+)\)\.')


def _huge_changelog(entries=900, last=0, last_words=40):
    """An [Unreleased] section far over the release page's limit: entries of a line, entries
    carried over indented lines and a fenced block, several sub-headings; then `last` entries
    in each of Security and Upgrade notes."""
    lines = ['## [Unreleased]', '']
    for i in range(entries):
        if i % 150 == 0:
            lines += ['', f'### Part {i // 150}']
        lines.append(f'- **Entry {i}.** ' + 'word ' * 40)
        if i % 7 == 0:
            lines.append('  carried on an indented line ' + 'more ' * 10)
        if i % 11 == 0:
            lines += ['  ```bash', '- a line of the block, not an entry', '# nor a heading', '  ```']
    for name in KEPT_WHOLE if last else ():
        lines += ['', f'### {name}']
        for j in range(last):
            lines.append(f'- **{name} {j}.** ' + 'word ' * last_words)
            if j % 5 == 0:
                lines += ['  ```bash', '- inside the block', '  ```']
    return '\n'.join(lines + ['', '## [3.0] - 2026-12-20', '- Phare thing.', ''])


def _entry_lines(text):
    return [line for line in text.splitlines() if line.strip()]


def _parts(lines):
    """[(heading, lines)] by `### ` sub-section, in order; None heads the lines before the first."""
    parts = []
    for line in lines:
        if line.startswith('### ') or not parts:
            parts.append((line if line.startswith('### ') else None, []))
            if line.startswith('### '):
                continue
        parts[-1][1].append(line)
    return parts


def _assert_each_part_cut_on_a_whole_entry(kept, section):
    """Each kept sub-section is its own first lines, in the CHANGELOG's order, and the first line it
    leaves out starts an entry or a heading. Returns the abridged headings, in that order."""
    order, full, cut = [h for h, _ in _parts(section)], dict(_parts(section)), dict(_parts(kept))
    assert [h for h in order if h in cut] == list(cut)
    for heading, lines in cut.items():
        whole = full[heading]
        assert lines and whole[:len(lines)] == lines, heading
        assert sum(1 for line in lines if line.lstrip().startswith('```')) % 2 == 0
        assert not lines[-1].startswith('#')
        if len(lines) < len(whole):
            assert re.match(r'(- |#)', whole[len(lines)]), whole[len(lines)]
    abridged = [h for h in order if len(cut.get(h, ())) < len(full[h])]
    assert abridged
    return abridged


def _named(note):
    m = _NOTE.fullmatch(note)
    assert m, note
    return re.split(r', | and ', m['names']), int(m['n']), int(m['m']), m['url']


def _whole_size(full):
    return sum(len(line) + 1 for h in KEPT_WHOLE for line in [f'### {h}', *full[f'### {h}']])


def test_notes_over_the_budget_stop_on_a_whole_entry_and_point_to_the_changelog(tmp_path):
    rv, url = _load(), 'https://github.com/o/r/blob/v3.1-rc1/CHANGELOG.md'
    text = _huge_changelog()
    (tmp_path / 'CHANGELOG.md').write_text(text)
    r = _cli('notes', '3.1-rc1', str(tmp_path / 'CHANGELOG.md'), '--changelog-url', url)
    assert r.returncode == 0, r.stderr
    assert len(r.stdout) <= rv.NOTES_CHANGES_BUDGET
    *kept, note = _entry_lines(r.stdout)
    assert f'[CHANGELOG.md]({url})' in note
    section = _entry_lines(text.split('## [3.0]')[0])[1:]  # [Unreleased], its heading left out
    _assert_each_part_cut_on_a_whole_entry(kept, section)
    entries = [line for line in kept if line.startswith('- **Entry')]
    assert f'{len(entries)} of 900 entries' in note


def test_notes_over_the_budget_keep_security_and_upgrade_notes_whole(tmp_path):
    """They come last in the CHANGELOG and outgrow a fair share of the room, yet stay whole; the
    note names each abridged sub-section."""
    rv, url = _load(), 'https://github.com/o/r/blob/v3.1-rc1/CHANGELOG.md'
    text = _huge_changelog(last=150)
    (tmp_path / 'CHANGELOG.md').write_text(text)
    r = _cli('notes', '3.1-rc1', str(tmp_path / 'CHANGELOG.md'), '--changelog-url', url)
    assert r.returncode == 0, r.stderr
    assert len(r.stdout) <= rv.NOTES_CHANGES_BUDGET
    *kept, note = _entry_lines(r.stdout)
    section = _entry_lines(text.split('## [3.0]')[0])[1:]
    full, cut = dict(_parts(section)), dict(_parts(kept))
    for name in KEPT_WHOLE:
        assert cut[f'### {name}'] == full[f'### {name}'], name
    abridged = _assert_each_part_cut_on_a_whole_entry(kept, section)
    names, n, m, link = _named(note)
    assert names == [h[4:] for h in abridged] == [f'Part {i}' for i in range(6)]
    assert (n, m, link) == (sum(line.startswith('- **Entry') for line in kept), 900, url)
    assert '\u2014' not in note


def test_security_and_upgrade_notes_over_the_budget_stay_whole_under_the_limit():
    rv = _load()
    body = rv.release_notes('3.1-rc1', _huge_changelog(entries=40, last=20))  # under the budget: whole
    section = _entry_lines(body)
    full, whole = dict(_parts(section)), _whole_size(dict(_parts(section)))
    cut = rv.cut_changes(body, whole // 2, 'CHANGELOG.md', limit=whole + 500)
    assert len(cut) <= whole + 500
    *kept, note = _entry_lines(cut)
    assert dict(_parts(kept)) == {f'### {h}': full[f'### {h}'] for h in KEPT_WHOLE}
    assert _named(note)[:3] == (['Part 0'], 0, 40)


def test_security_and_upgrade_notes_over_the_limit_stop_on_a_whole_entry():
    rv = _load()
    body = rv.release_notes('3.1-rc1', _huge_changelog(entries=40, last=20))
    section = _entry_lines(body)
    whole = _whole_size(dict(_parts(section)))
    cut = rv.cut_changes(body, whole // 4, 'CHANGELOG.md', limit=whole // 2)
    assert len(cut) <= whole // 2
    *kept, note = _entry_lines(cut)
    assert _assert_each_part_cut_on_a_whole_entry(kept, section) == ['### Part 0', '### Security',
                                                                     '### Upgrade notes']
    assert list(dict(_parts(kept))) == ['### Security', '### Upgrade notes']
    names, n, m, _ = _named(note)
    assert names == ['Part 0', *KEPT_WHOLE] and m == 80
    assert n == sum(line.startswith(('- **Security', '- **Upgrade')) for line in kept) > 0


@pytest.mark.parametrize('last', [0, 6])
def test_the_cut_never_splits_an_entry_or_a_block_whatever_the_budget(last):
    rv = _load()
    body = rv.release_notes('3.1-rc1', _huge_changelog(entries=40, last=last))  # under the budget: whole
    section = _entry_lines(body)
    for budget in range(200, len(body), 97):
        cut = rv.cut_changes(body, budget, 'CHANGELOG.md', limit=budget)
        assert len(cut) <= budget
        *kept, note = _entry_lines(cut)
        assert 'CHANGELOG.md' in note
        if kept:
            _assert_each_part_cut_on_a_whole_entry(kept, section)


def test_notes_under_the_budget_are_the_section_unchanged(tmp_path):
    rv = _load()
    (tmp_path / 'CHANGELOG.md').write_text(CHANGELOG)
    r = _cli('notes', '3.0', str(tmp_path / 'CHANGELOG.md'), '--changelog-url', 'https://x/CHANGELOG.md')
    assert r.returncode == 0, r.stderr
    assert r.stdout == rv.changelog_section('3.0', CHANGELOG)
    assert 'CHANGELOG.md' not in r.stdout


def test_the_release_page_of_a_huge_changelog_stays_under_githubs_limit(tmp_path):
    """The real notes step: the changes stop on an entry, the Installation part stays whole."""
    result, notes = _notes_step(tmp_path, '3.1-rc1', _huge_changelog(), env={'TMPDIR': str(tmp_path)})
    assert result.returncode == 0, result.stderr
    text = notes.read_text()
    assert len(text) < GITHUB_BODY_LIMIT
    assert '## Installation' in text and '## Documentation' in text
    assert '[CHANGELOG.md](https://github.com/o/r/blob/v3.1-rc1/CHANGELOG.md)' in text.split('---')[0]
    assert 'Entry 0.' in text and 'Entry 899.' not in text


def test_the_release_page_keeps_security_and_upgrade_notes_past_the_budget_under_githubs_limit(tmp_path):
    """The real notes step, Security and Upgrade notes alone over the budget: whole, page accepted."""
    rv = _load()
    text = _huge_changelog(entries=300, last=SECURITY_PAST_THE_BUDGET)
    section = _entry_lines(text.split('## [3.0]')[0])[1:]
    full = dict(_parts(section))
    assert rv.NOTES_CHANGES_BUDGET < _whole_size(full) < rv.NOTES_CHANGES_LIMIT - 1000
    result, notes = _notes_step(tmp_path, '3.1-rc1', text, env={'TMPDIR': str(tmp_path)})
    assert result.returncode == 0, result.stderr
    page = notes.read_text()
    assert len(page) < GITHUB_BODY_LIMIT and '## Installation' in page
    *changes, note = _entry_lines(page.split('\n---\n')[0])
    for name in KEPT_WHOLE:
        assert dict(_parts(changes))[f'### {name}'] == full[f'### {name}'], name
    assert _named(note)[0] == ['Part 0', 'Part 1']


def test_the_placeholders_of_the_installation_part_leave_the_changes_alone(tmp_path):
    """The real notes step: VERSION, REPO and the like are filled in the Installation part only."""
    entry = ('- The el10 package was ucm-el10-VERSION-1.el10.noarch.rpm; REPO, IMAGE, DEB_VERSION and '
             'RPM_VERSION are words here.')
    carried = '          carried on a line indented by ten spaces'
    result, notes = _notes_step(tmp_path, '3.0-rc1', f'## [Unreleased]\n{entry}\n{carried}\n')
    assert result.returncode == 0, result.stderr
    text = notes.read_text()
    assert f'\n{entry}\n{carried}\n' in text
    assert 'releases/download/v3.0-rc1/ucm-el10-3.0.rc1-1.el10.noarch.rpm' in text
    assert 'https://github.com/o/r/blob/v3.0-rc1/CHANGELOG.md' in text

def _docker_runs(text):
    """Each `docker run` command of *text*, its continuation lines joined."""
    joined = re.sub(r'\\\n\s*', ' ', text)
    return [line.strip() for line in joined.splitlines() if line.strip().startswith('docker run')]


def test_the_docker_runs_of_the_notes_keep_their_data_and_read_their_variables(tmp_path):
    """The real notes step: every image is run with its data and configuration volumes (master.key
    lives in /etc/ucm), and every variable it sets is one the image's entrypoint reads."""
    result, notes = _notes_step(tmp_path, '3.0', '## [3.0] - 2026-11-30\n- Marker.\n')
    assert result.returncode == 0, result.stderr
    runs = _docker_runs(notes.read_text())
    assert len(runs) >= 2, runs
    entrypoint = (ROOT / 'docker' / 'entrypoint.sh').read_text()
    for run in runs:
        assert ':/opt/ucm/data' in run and ':/etc/ucm' in run, run
        for name in re.findall(r'-e ([A-Z_][A-Z0-9_]*)=', run):
            assert re.search(r'\$\{?' + name + r'\b', entrypoint), (name, run)


# ---- 3b. the branch a tag must sit on -------------------------------------------------------------

def _tagged_checkout(tmp_path, branches, tag_on):
    """A checkout at a tagged commit, as the validate-tag job has it: one commit per branch of
    *branches* on the origin, HEAD on the tip of *tag_on* (or on a commit no branch holds)."""
    bare, work = tmp_path / 'origin.git', tmp_path / 'work'
    git = ['git', '-c', 'user.name=t', '-c', 'user.email=t@t']
    subprocess.run(['git', 'init', '-q', '--bare', str(bare)], check=True)
    subprocess.run(['git', 'init', '-q', str(work)], check=True)
    subprocess.run(['git', 'remote', 'add', 'origin', str(bare)], cwd=work, check=True)
    for branch in branches:
        subprocess.run(['git', 'checkout', '-q', '--orphan', branch], cwd=work, check=True)
        subprocess.run([*git, 'commit', '-q', '--allow-empty', '-m', branch], cwd=work, check=True)
        subprocess.run(['git', 'push', '-q', 'origin', branch], cwd=work, check=True)
    if tag_on in branches:
        subprocess.run(['git', 'checkout', '-q', '--detach', tag_on], cwd=work, check=True)
    else:
        subprocess.run(['git', 'checkout', '-q', '--orphan', 'elsewhere'], cwd=work, check=True)
        subprocess.run([*git, 'commit', '-q', '--allow-empty', '-m', 'elsewhere'], cwd=work, check=True)
    return work


def _guard(work, version):
    step = _step('build-release.yml', 'validate-tag', 'Ensure tag points to the correct release branch')
    return _run_step(step, work, {'GITHUB_REF': f'refs/tags/v{version}'})


@pytest.mark.parametrize('branches,tag_on,version,accepted', [
    (['main', 'test'], 'main', '3.0', True),
    (['main', 'test'], 'test', '3.0-rc1', True),
    (['main', 'test'], 'test', '3.0', False),
    (['main', 'test'], 'main', '3.0-rc1', False),
    (['main', 'test'], 'nowhere', '3.0', False),
    # A v2.x tag is built by the workflow of the v2.x branch, which carries its own guard
    (['main', 'test', 'v2.x'], 'v2.x', '2.254.2', False),
    (['main', 'test', 'v2.x'], 'v2.x', '2.254.2-rc1', False),
])
def test_a_tag_sits_on_its_release_branch(tmp_path, branches, tag_on, version, accepted):
    result = _guard(_tagged_checkout(tmp_path, branches, tag_on), version)
    assert (result.returncode == 0) is accepted, result.stdout + result.stderr


@pytest.mark.parametrize('name,version', [('main', '3.0'), ('test', '3.0-rc1')])
def test_a_tag_named_like_a_release_branch_opens_nothing(tmp_path, name, version):
    """A tag `main` or `test` pushed on any commit is not the branch of that name."""
    work = _tagged_checkout(tmp_path, ['main', 'test'], 'nowhere')
    subprocess.run(['git', 'tag', name], cwd=work, check=True)
    subprocess.run(['git', 'push', '-q', 'origin', f'refs/tags/{name}'], cwd=work, check=True)
    result = _guard(work, version)
    assert result.returncode != 0, result.stdout + result.stderr
    assert 'Refusing to build release from an unexpected commit' in result.stdout


@pytest.mark.parametrize('ref', ['refs/heads/foo/refs/heads/main', 'refs/tags/refs/heads/main'])
def test_a_ref_that_only_ends_like_the_branch_opens_nothing(tmp_path, ref):
    work = _tagged_checkout(tmp_path, ['test'], 'nowhere')
    subprocess.run(['git', 'push', '-q', 'origin', f'HEAD:{ref}'], cwd=work, check=True)
    result = _guard(work, '3.0')
    assert result.returncode != 0, result.stdout + result.stderr


def test_an_unreachable_remote_never_validates_a_tag(tmp_path):
    work = _tagged_checkout(tmp_path, ['main', 'test'], 'main')
    subprocess.run(['git', 'remote', 'set-url', 'origin', str(tmp_path / 'missing.git')], cwd=work, check=True)
    assert _guard(work, '3.0').returncode != 0


# ---- 4. an installed instance ------------------------------------------------------------------

def _release(tag):
    fv = _load().file_version(tag)
    return {'tag_name': f'v{tag}', 'draft': False, 'prerelease': '-rc' in tag, 'body': '',
            'assets': [{'name': f'ucm_{fv}_all.deb', 'browser_download_url': f'http://x/ucm_{fv}_all.deb'}]}


@pytest.fixture
def instance(monkeypatch):
    def setup(current, releases):
        monkeypatch.setattr(updates, 'get_current_version', lambda: current)
        monkeypatch.setitem(updates._releases_cache, 'data', releases)
        monkeypatch.setitem(updates._releases_cache, 'ts', time.time())
        monkeypatch.setattr(updates.os.path, 'exists', lambda p: p == '/usr/bin/dpkg')
        monkeypatch.delenv('UCM_DOCKER', raising=False)
    return setup


def test_a_later_maintenance_release_of_the_previous_line_is_not_offered(instance):
    instance('3.0', [_release('3.0'), _release('2.254.2'), _release('2.254.3-rc1')])
    assert updates.check_for_updates(channel='rc')['update_available'] is False


def test_the_new_line_is_a_major_upgrade_not_an_update_of_the_previous_line(instance):
    instance('2.254.2', [_release('2.254.2'), _release('3.0')])
    result = updates.check_for_updates(channel='stable')
    assert (result['update_available'], result['latest_version']) == (False, '2.254.2')
    assert result['major_upgrade']['version'] == '3.0'


# ---- 5. version files and the bump script ------------------------------------------------------

@pytest.mark.parametrize('version,npm', [
    ('3.0-dev', '3.0.0-dev'), ('3.1-dev', '3.1.0-dev'), ('2.254.2-dev', '2.254.2-dev'),
    ('3.0-rc1', '3.0.0-rc1'), ('3.0', '3.0.0'), ('2.254.2', '2.254.2'),
])
def test_npm_form_of_each_branch_version(version, npm):
    assert _cli('npm', version).stdout.strip() == npm


@pytest.mark.parametrize('version', ['3.0.0-dev', '3.0-dev-dev', '3.0-rc1-dev', '3.0-1', 'v3.0-dev', ''])
def test_npm_form_refuses_another_grammar(version):
    assert _cli('npm', version).returncode == 1


@pytest.mark.parametrize('version,chart,prerelease', [
    ('3.0', '3.0.0', 'false'), ('3.0-rc1', '3.0.0-rc1', 'true'), ('3.1', '3.1.0', 'false'),
    ('2.254.2', '2.254.2', 'false'), ('2.254.2-rc1', '2.254.2-rc1', 'true'),
])
def test_chart_version_and_prerelease_of_a_tag(version, chart, prerelease):
    assert _cli('chart', version).stdout.strip() == chart
    assert _cli('prerelease', version).stdout.strip() == prerelease


@pytest.mark.parametrize('cmd', ['chart', 'prerelease'])
@pytest.mark.parametrize('version', ['3.0-dev', '3.0.0', 'v3.0', ''])
def test_chart_and_prerelease_refuse_what_is_not_a_tag(cmd, version):
    r = _cli(cmd, version)
    assert r.returncode == 1 and not r.stdout


def test_a_dev_version_is_never_a_tag():
    assert _cli('validate', '3.0-dev').returncode == 1
    assert _cli('deb', '3.0-dev').returncode == 1


def test_version_files_agree():
    npm = _cli('npm', (ROOT / 'VERSION').read_text().strip()).stdout.strip()
    pkg = json.loads((ROOT / 'frontend' / 'package.json').read_text())
    lock = json.loads((ROOT / 'frontend' / 'package-lock.json').read_text())
    assert npm and pkg['version'] == lock['version'] == lock['packages']['']['version'] == npm
    # The chart is versioned with the application it deploys
    assert yaml.safe_load((ROOT / 'charts' / 'ucm' / 'Chart.yaml').read_text())['version'] == npm


def _scratch_tree(tmp_path):
    root = tmp_path / 'tree'
    for rel in ('scripts', 'frontend', 'charts/ucm'):
        (root / rel).mkdir(parents=True)
    shutil.copy(ROOT / 'scripts' / 'bump-version.sh', root / 'scripts')
    (root / 'scripts' / 'ci').symlink_to(ROOT / 'scripts' / 'ci')
    shutil.copy(ROOT / 'frontend' / 'package.json', root / 'frontend')
    shutil.copy(ROOT / 'frontend' / 'package-lock.json', root / 'frontend')
    shutil.copy(ROOT / 'charts' / 'ucm' / 'Chart.yaml', root / 'charts' / 'ucm')
    return root


def _chart(root):
    return yaml.safe_load((root / 'charts/ucm/Chart.yaml').read_text())


@pytest.mark.skipif(shutil.which('node') is None, reason='node is required')
@pytest.mark.parametrize('v,npm,chart_app', [
    ('3.0', '3.0.0', '3.0'), ('3.1', '3.1.0', '3.1'), ('3.0-rc1', '3.0.0-rc1', '3.0-rc1'),
    ('2.254.2', '2.254.2', '2.254.2'), ('2.254.2-rc1', '2.254.2-rc1', '2.254.2-rc1'),
    # No image is published for a -dev version: appVersion is left as it is
    ('3.1-dev', '3.1.0-dev', None), ('2.254.3-dev', '2.254.3-dev', None),
])
def test_bump_version_updates_every_file(tmp_path, v, npm, chart_app):
    root = _scratch_tree(tmp_path)
    before = _chart(root)
    r = subprocess.run([BASH, str(root / 'scripts' / 'bump-version.sh'), v], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    lock = json.loads((root / 'frontend' / 'package-lock.json').read_text())
    assert (root / 'VERSION').read_text().strip() == v
    assert json.loads((root / 'frontend' / 'package.json').read_text())['version'] == npm
    assert lock['version'] == lock['packages']['']['version'] == npm
    after = _chart(root)
    assert after['appVersion'] == (chart_app or before['appVersion'])
    # The chart is versioned with the application, in the semver form helm requires
    assert after['version'] == npm
    assert {k: v for k, v in after.items() if k not in ('version', 'appVersion')} == \
        {k: v for k, v in before.items() if k not in ('version', 'appVersion')}


@pytest.mark.skipif(shutil.which('node') is None, reason='node is required')
@pytest.mark.parametrize('v,before,after', [
    ('3.13-dev', '## [3.12] - x\n\n## [3.11] - x\n', '## [Unreleased]\n\n## [3.12] - x\n\n## [3.11] - x\n'),
    ('3.13-dev', '## [Unreleased]\n\n- a\n\n## [3.12] - x\n', None),
    ('3.13-rc1', '## [3.12] - x\n', None),
    ('3.13', '## [3.12] - x\n', None),
    ('3.13-dev', 'no release yet\n', None),
])
def test_bump_version_opens_the_unreleased_section_of_a_dev_version(tmp_path, v, before, after):
    root = _scratch_tree(tmp_path)
    log = root / 'CHANGELOG.md'
    log.write_text('# Changelog\n\n---\n\n' + before)
    r = subprocess.run([BASH, str(root / 'scripts' / 'bump-version.sh'), v], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert log.read_text() == '# Changelog\n\n---\n\n' + (after or before)
    assert ('CHANGELOG.md' in r.stdout) is bool(after)


@pytest.mark.parametrize('v', ['2.254-1', '3.0.0', 'v3', ''])
def test_bump_version_refuses_a_version_the_release_grammar_refuses(tmp_path, v):
    root = _scratch_tree(tmp_path)
    pkg = (root / 'frontend' / 'package.json').read_text()
    chart = (root / 'charts' / 'ucm' / 'Chart.yaml').read_text()
    r = subprocess.run([BASH, str(root / 'scripts' / 'bump-version.sh'), v], capture_output=True, text=True)
    assert r.returncode != 0
    assert not (root / 'VERSION').exists()
    assert (root / 'frontend' / 'package.json').read_text() == pkg
    assert (root / 'charts' / 'ucm' / 'Chart.yaml').read_text() == chart


# ---- 6. smoke_release compares the reported version exactly -------------------------------------

def _smoke_module():
    spec = importlib.util.spec_from_file_location('smoke_release', ROOT / 'scripts' / 'smoke_release.py')
    mod = importlib.util.module_from_spec(spec)
    sys.modules['smoke_release'] = mod
    spec.loader.exec_module(mod)
    return mod


def _health_run(monkeypatch, reported, expected):
    mod = _smoke_module()
    body = json.dumps({'status': 'ok', 'version': reported}).encode()
    monkeypatch.setattr(mod, '_request', lambda *a, **k: (200, {}, body))
    # The run stops at the login step once the version check has passed.
    with pytest.raises(AssertionError) as exc:
        mod.smoke_one(mod.Target('t', 'https://x'), expected, 'u', 'p', allow_rc=True)
    return str(exc.value)


@pytest.mark.parametrize('reported,expected', [('3.10', '3.1'), ('3.1', '3.10'), ('3.0-rc1', '3.0')])
def test_smoke_release_refuses_a_version_that_only_starts_the_same(monkeypatch, reported, expected):
    assert 'version mismatch' in _health_run(monkeypatch, reported, expected)


def test_smoke_release_accepts_the_exact_version(monkeypatch):
    assert 'version mismatch' not in _health_run(monkeypatch, '3.1', '3.1')


# ---- 7. the manual publisher takes the same section ---------------------------------------------

def _publish(tmp_path, version, changelog, *flags, repo='o/r'):
    """Notes the script hands to `gh release edit` (it only edits a release the workflow created);
    `gh repo view` names `repo`, or fails when it is None."""
    bare, work = tmp_path / 'origin.git', tmp_path / 'work'
    # Under the pre-commit hook GIT_DIR points at the real repository: never hand it down
    clean = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    git = ['git', '-c', 'user.name=t', '-c', 'user.email=t@t']
    subprocess.run(['git', 'init', '-q', '--bare', str(bare)], check=True, env=clean)
    subprocess.run(['git', 'init', '-q', str(work)], check=True, env=clean)
    subprocess.run([*git, 'commit', '-q', '--allow-empty', '-m', 'x'], cwd=work, check=True, env=clean)
    subprocess.run(['git', 'remote', 'add', 'origin', str(bare)], cwd=work, check=True, env=clean)
    subprocess.run(['git', 'tag', f'v{version}'], cwd=work, check=True, env=clean)
    subprocess.run(['git', 'push', '-q', 'origin', '--tags'], cwd=work, check=True, env=clean)
    (work / 'scripts').mkdir()
    (work / 'scripts' / 'ci').symlink_to(ROOT / 'scripts' / 'ci')
    shutil.copy(ROOT / 'scripts' / 'release_publish.sh', work / 'scripts')
    (work / 'CHANGELOG.md').write_text(changelog)
    fake = tmp_path / 'bin'
    fake.mkdir()
    log = tmp_path / 'gh.args'
    (fake / 'gh').write_text(
        '#!/bin/sh\n'
        + (f'if [ "$1 $2" = "repo view" ]; then echo {repo}; exit 0; fi\n' if repo else
           'if [ "$1 $2" = "repo view" ]; then echo "no repository" >&2; exit 1; fi\n') +
        'if [ "$1 $2" = "release edit" ]; then\n'
        f'  for a in "$@"; do echo "$a"; done > "{log}"\n'
        f'  while [ $# -gt 0 ]; do [ "$1" = "--notes-file" ] && cp "$2" "{log}.notes"; shift; done\n'
        'fi\n')
    (fake / 'gh').chmod(0o755)
    env = {**clean, 'PATH': f'{fake}:{os.environ["PATH"]}'}
    result = subprocess.run([BASH, 'scripts/release_publish.sh', version, '--edit', *flags], cwd=work, env=env,
                            capture_output=True, text=True)
    notes = pathlib.Path(str(log) + '.notes')
    return result, (notes.read_text() if notes.exists() else None)


PUBLISH_CHANGELOG = ('## [Unreleased]\n- Coming next.\n\n## [3x0]\n- Dots are literal.\n\n'
                     '## [3.0] - 2026-12-01\n- Fixed a.b thing.\n\n## [2.254] - 2026-11-13\n- Older entry.\n')


@pytest.mark.parametrize('version,marker', [('3.0', 'Fixed a.b thing.'), ('3.1-rc1', 'Coming next.')])
def test_release_publish_takes_the_section_of_the_workflow(tmp_path, version, marker):
    result, notes = _publish(tmp_path, version, PUBLISH_CHANGELOG)
    assert result.returncode == 0, result.stderr
    assert marker in notes
    for other in ('Fixed a.b thing.', 'Coming next.', 'Older entry', 'Dots are literal'):
        assert other == marker or other not in notes


def test_release_publish_links_the_changelog_of_the_tag(tmp_path):
    """Past the budget the notes link the rest: a release page resolves only an absolute link."""
    result, notes = _publish(tmp_path, '3.1-rc1', _huge_changelog())
    assert result.returncode == 0, result.stderr
    links = re.findall(r'\]\(([^)]+)\)', notes)
    assert links == ['https://github.com/o/r/blob/v3.1-rc1/CHANGELOG.md']


def test_release_publish_stops_when_the_repository_is_unknown(tmp_path):
    result, notes = _publish(tmp_path, '3.1-rc1', _huge_changelog(), repo=None)
    assert result.returncode != 0 and notes is None
    assert 'repository' in result.stderr


def test_release_publish_refuses_a_missing_section(tmp_path):
    result, notes = _publish(tmp_path, '3.2', PUBLISH_CHANGELOG)
    assert result.returncode != 0 and notes is None
    assert "'## [3.2]'" in result.stderr and 'Unreleased' not in result.stderr.replace('[3.2]', '')


def test_release_publish_takes_the_text_of_the_version_for_a_rc(tmp_path):
    work = tmp_path / 'work'
    (work / 'docs' / 'releases').mkdir(parents=True)
    (work / 'docs' / 'releases' / '3.1.md').write_text('Summary for users.\n')
    result, notes = _publish(tmp_path, '3.1-rc1', PUBLISH_CHANGELOG)
    assert result.returncode == 0, result.stderr
    assert notes.startswith('Summary for users.\n') and 'Coming next.' not in notes


def test_release_publish_names_both_sections_for_a_rc_without_notes(tmp_path):
    result, notes = _publish(tmp_path, '3.2-rc1', '## [3.0] - 2026-12-01\n- Entry.\n')
    assert result.returncode != 0 and notes is None
    assert "'## [3.2-rc1]' or '## [Unreleased]'" in result.stderr


# ---- 8. the release notes prescribe the FIPS stream of the installation guide ----------------------

def _pro_streams(text):
    return set(re.findall(r'sudo pro enable ([a-z-]+)', text))


def test_the_release_notes_enable_the_ubuntu_stream_of_the_guide(tmp_path):
    result, notes = _notes_step(tmp_path, '3.0', '## [3.0] - 2026-12-01\n- Marker.\n')
    assert result.returncode == 0, result.stderr
    guide = (ROOT / 'docs' / 'installation' / 'README.md').read_text()
    # The `fips` stream ships the binaries certified under CMVP #5115; `fips-updates` does not
    assert _pro_streams(notes.read_text()) == _pro_streams(guide) == {'fips'}


@pytest.mark.parametrize('version, content, code', [
    ('3.0-rc3', '3.0-rc3\n', 0), ('3.0-rc3', '  3.0-rc3 \r\n', 0), ('3.0', '3.0', 0),
    ('2.254.5-rc1', '2.254.5-rc1\n', 0),
    ('3.0-rc3', '3.0-dev\n', 1), ('3.0-rc3', '3.0-rc2\n', 1), ('3.0-rc3', '3.0\n', 1),
    ('3.0-rc3', '', 1), ('3.0-rc3', '\n', 1),
])
def test_matches_compares_a_tag_to_the_version_file(tmp_path, version, content, code):
    f = tmp_path / 'VERSION'
    f.write_text(content)
    r = _cli('matches', version, str(f))
    assert r.returncode == code and not r.stdout
    if code:
        assert r.stderr.startswith('::error::') and version in r.stderr
        assert repr(content.strip()) in r.stderr


def test_matches_refuses_a_missing_file(tmp_path):
    r = _cli('matches', '3.0-rc3', str(tmp_path / 'absent'))
    assert r.returncode == 1 and r.stderr.startswith('::error::') and 'absent' in r.stderr


def test_matches_refuses_a_file_that_is_not_utf8_with_an_annotation(tmp_path):
    f = tmp_path / 'VERSION'
    f.write_bytes(b'3.0-rc3\xff\xfe\n')
    r = _cli('matches', '3.0-rc3', str(f))
    assert r.returncode == 1 and r.stderr.startswith('::error::') and str(f) in r.stderr


def test_notes_refuses_a_missing_changelog_with_an_annotation(tmp_path):
    r = _cli('notes', '3.0-rc3', str(tmp_path / 'absent'))
    assert r.returncode == 1 and r.stderr.startswith('::error::') and 'absent' in r.stderr


def test_notes_refuses_a_changelog_that_is_not_utf8_with_an_annotation(tmp_path):
    f = tmp_path / 'CHANGELOG.md'
    f.write_bytes(b'# Changelog\n\n## 3.0-rc3\n\xff\xfe\n')
    r = _cli('notes', '3.0-rc3', str(f))
    assert r.returncode == 1 and r.stderr.startswith('::error::') and str(f) in r.stderr
