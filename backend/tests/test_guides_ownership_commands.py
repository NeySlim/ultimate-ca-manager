"""The ownership commands the guides give."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_no_guide_gives_the_whole_data_or_configuration_to_the_service_account():
    """A chown -R of the data or the configuration would give an earlier local archive,
    root's alone, to ucm: the guides prune it as the archive's README does."""
    guides = [ROOT / 'UPGRADE.md', ROOT / 'README.md', *sorted((ROOT / 'docs').rglob('*.md'))]
    whole = re.compile(r'chown -R\S* +ucm:ucm +(/opt/ucm/data|/etc/ucm)/?(\s|$)')
    assert [f'{p.relative_to(ROOT)}: {line}' for p in guides
            for line in p.read_text().splitlines() if whole.search(line)] == []
