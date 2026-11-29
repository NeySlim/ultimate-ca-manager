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
