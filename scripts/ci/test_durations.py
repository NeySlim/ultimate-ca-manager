#!/usr/bin/env python3
"""Write scripts/ci/test-durations.txt, the weights shard-tests.sh deals the test files by.

Usage: test_durations.py [-o OUT] LOG...
  LOG: a CI job's log, each line stamped by GitHub, of `pytest -v -n 4` (a worker's time between
       two results goes to the later test's file), of `pytest` alone (a line ends with its
       file) or of the end-to-end job (the time Playwright gives each test); or the output of
       a run with `--durations=0 --durations-min=0` (setup, call and teardown summed per file);
  OUT: the weights file (default: test-durations.txt beside this script).
"""
import argparse
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

DURATION = re.compile(r'^\s*(\d+(?:\.\d+)?)s\s+(?:setup|call|teardown)\s+(tests/\S+?\.py)(?:::|\s*$)')
STAMP = r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?Z '
WORKERS_UP = re.compile('^' + STAMP + r'\d+ workers \[\d+ items?\]')
RESULT = re.compile('^' + STAMP + r'\[(gw\d+)\] \[\s*\d+%\] [A-Z]+ (tests/\S+?\.py)::')
STAMPED = re.compile('^' + STAMP + '(.*)$')
COLLECTED = re.compile(r'^collected \d+ items?')
PROGRESS_FILE = re.compile(r'^(tests/\S+?\.py) [.sFExX]*')
PROGRESS_MORE = re.compile(r'^[.sFExX]+\s*(\[\s*\d+%\])?\s*$')
SESSION_END = re.compile(r'^=+ .* in \d+(\.\d+)?s')
PLAYWRIGHT = re.compile(r'\s\d+ \[[\w-]+\] \u203a (e2e/[^:]+):\d+:\d+ .*\((\d+(?:\.\d+)?)(ms|s|m)\)\s*$')
HA_MARK = re.compile(r'^pytestmark\s*=.*\bpytest\.mark\.ha\b', re.M)
HEADER = ('# Seconds per test file, read to balance the parts of a CI job.\n'
          '# Regenerate with scripts/ci/test_durations.py from the logs of that job.\n')


def _seconds(whole, fraction):
    return datetime.fromisoformat(whole).timestamp() + float(f'0.{fraction or 0}')


def from_durations(lines):
    """{path: seconds} of the duration lines of a pytest report."""
    totals = defaultdict(float)
    for line in lines:
        match = DURATION.match(line)
        if match:
            totals[match.group(2)] += float(match.group(1))
    return dict(totals)


def from_ci_log(lines):
    """{path: seconds} of one shard job's log: each worker's time, test after test."""
    totals, last, start = defaultdict(float), {}, None
    for line in lines:
        up = WORKERS_UP.match(line)
        if up:
            start = _seconds(*up.groups())
            continue
        match = RESULT.match(line)
        if match and start is not None:
            now = _seconds(match.group(1), match.group(2))
            worker, path = match.group(3), match.group(4)
            totals[path] += max(0.0, now - last.get(worker, start))
            last[worker] = now
    return dict(totals)


def from_quiet_log(lines):
    """{path: seconds} of a job running pytest without xdist nor -v: a line ends with its file."""
    totals, current, last = defaultdict(float), None, None
    for line in lines:
        match = STAMPED.match(line)
        if not match:
            continue
        now, text = _seconds(match.group(1), match.group(2)), match.group(3)
        if COLLECTED.match(text):
            current, last = None, now
        elif last is None:
            continue
        elif SESSION_END.match(text):
            last = None
        else:
            file = PROGRESS_FILE.match(text)
            if file:
                current = file.group(1)
            elif not (current and PROGRESS_MORE.match(text)):
                continue
            totals[current] += max(0.0, now - last)
            last = now
    return dict(totals)


def from_playwright_log(lines):
    """{spec: seconds} of the list reporter's result lines."""
    totals = defaultdict(float)
    for line in lines:
        match = PLAYWRIGHT.search(line)
        if match:
            totals[match.group(1)] += float(match.group(2)) * {'ms': 0.001, 's': 1, 'm': 60}[match.group(3)]
    return dict(totals)


def deselected_files(backend):
    """{path: 0.0} of the HA bench files `-m 'not ha'` only collects: no result line ever weighs them."""
    ha = backend / 'tests' / 'ha'
    return {f'tests/ha/{p.name}': 0.0 for p in sorted(ha.glob('test_*.py'))
            if HA_MARK.search(p.read_text(encoding='utf-8'))}


def render(totals):
    return HEADER + ''.join(f'{max(seconds, 0.01):.2f} {path}\n' for path, seconds in sorted(totals.items()))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('logs', nargs='+', type=Path)
    parser.add_argument('-o', '--out', type=Path, default=Path(__file__).with_name('test-durations.txt'))
    args = parser.parse_args(argv)
    totals = defaultdict(float)
    for log in args.logs:
        lines = log.read_text(encoding='utf-8', errors='replace').splitlines()
        found = from_ci_log(lines) or from_playwright_log(lines) or from_quiet_log(lines) or from_durations(lines)
        for path, seconds in found.items():
            totals[path] += seconds
    if not totals:
        parser.error('no result or duration line in the logs')
    if any(path.startswith('tests/') for path in totals):  # not a Playwright log
        for path, seconds in deselected_files(Path(__file__).resolve().parents[2] / 'backend').items():
            totals.setdefault(path, seconds)
    args.out.write_text(render(totals), encoding='utf-8')
    print(f'{args.out}: {len(totals)} files, {sum(totals.values()):.0f} s')


if __name__ == '__main__':
    main()
