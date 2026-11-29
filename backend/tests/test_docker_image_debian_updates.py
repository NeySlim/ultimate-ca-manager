"""Docker image: the final stage applies Debian updates in the layer that installs its packages."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _stages():
    """Stage name or index -> its RUN instructions (continuations joined, comments dropped)."""
    text = re.sub(r'\\\n', ' ', (ROOT / 'Dockerfile').read_text())
    stages, cur = [], None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('FROM '):
            cur = []
            stages.append(cur)
        elif line.startswith('RUN ') and cur is not None:
            cur.append(line)
    return stages


def test_final_stage_upgrades_before_installing_in_one_layer():
    runs = [r for r in _stages()[-1] if 'apt-get install' in r]
    assert len(runs) == 1, runs
    run = runs[0]
    update, upgrade = run.find('apt-get update'), run.find('apt-get upgrade')
    install, clean = run.find('apt-get install'), run.find('rm -rf /var/lib/apt/lists')
    assert 0 <= update < upgrade < install < clean, run
    assert '--no-install-recommends' in run[upgrade:install]


def test_build_stages_do_not_upgrade():
    stages = _stages()
    assert len(stages) > 1
    for stage in stages[:-1]:
        assert not any('apt-get upgrade' in r or 'dist-upgrade' in r for r in stage), stage


def _final_stage_lines():
    text = re.sub(r'\\\n', ' ', (ROOT / 'Dockerfile').read_text())
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith('#')]
    start = max(i for i, line in enumerate(lines) if line.startswith('FROM '))
    return lines[start:]


def test_the_upgrade_layer_follows_a_refresh_argument():
    """A declared ARG whose value changes makes every later RUN miss the build cache."""
    lines = _final_stage_lines()
    arg = lines.index('ARG UCM_APT_REFRESH')
    upgrade = next(i for i, line in enumerate(lines) if 'apt-get upgrade' in line)
    assert arg < upgrade


def test_every_release_image_build_passes_a_new_refresh_value():
    import yaml
    jobs = yaml.safe_load((ROOT / '.github/workflows/build-release.yml').read_text())['jobs']
    builds = [step for job in jobs.values() for step in job.get('steps', [])
              if 'docker/build-push-action' in str(step.get('uses', ''))]
    assert len(builds) >= 5
    for step in builds:
        args = step['with'].get('build-args', '')
        assert 'UCM_APT_REFRESH=${{ github.run_id }}' in args, step.get('name')

