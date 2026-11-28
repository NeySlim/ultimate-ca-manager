#!/bin/sh
# Does the tests.yml of REV run the HA bench and the fault scenarios on the nightly schedule? GitHub plans
# scheduled runs from the default branch (main): until main carries this workflow, nothing may count on the
# night. Usage: nightly-scheduled.sh REV; run from the repository root. Exit 0: both jobs; 1: not (or no file).
set -u
rev=${1:?usage: nightly-scheduled.sh REV}
yml=$(git show "$rev:.github/workflows/tests.yml" 2>/dev/null) || { echo "nightly: no tests.yml at $rev"; exit 1; }
for job in test-ha-bench test-backend-faults; do
  # The job's own `if:`, the first one at four spaces of indentation under its key
  cond=$(printf '%s\n' "$yml" | awk -v j="  $job:" '
    $0 == j { inside = 1; next }
    inside && /^  [^ #]/ { exit }
    inside && /^    if:/ { print; exit }')
  case $cond in
    *"github.event_name == 'schedule'"*) ;;
    *) echo "nightly: $rev does not run $job every night"; exit 1;;
  esac
done
echo "nightly: $rev runs the HA bench and the fault scenarios every night"
