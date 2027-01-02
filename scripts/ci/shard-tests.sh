#!/bin/sh
# Prints shard K of N of the backend test files, one per line; run from backend/.
# Usage: shard-tests.sh K N [LIST]   LIST: a file of globs, one per line (default: every test file).
# SHARD_EXCLUDE names another such file: its files are left out of the set before dealing.
# Files are dealt by measured duration (test-durations.txt beside this script, "seconds path";
# SHARD_DURATIONS names another): the longest first, each to the lightest shard, and printed
# longest first so pytest-xdist starts them first. A file without a measure weighs the median,
# or SHARD_DEFAULT seconds when the durations file only measures a few of the files dealt.
# The shards together are the whole set, once each.
set -eu
# A locale with a decimal comma reads 0.01 as 0 and deals other shards
export LC_ALL=C
k=$1 n=$2 list=${3:-}
durations=${SHARD_DURATIONS:-$(dirname "$0")/test-durations.txt}
if [ "$k" -lt 1 ] || [ "$k" -gt "$n" ]; then echo "shard $k of $n: out of range" >&2; exit 2; fi
expand() { # the files the globs of list $1 match; a pattern that matches nothing fails, never skips
  grep -v -e '^[[:space:]]*#' -e '^[[:space:]]*$' "$1" | while read -r glob; do
    ls $glob 2>/dev/null || { echo "$1: no file matches $glob" >&2; exit 1; }
  done
}
if [ -n "$list" ]; then
  files=$(expand "$list")
else
  files=$(find tests -name 'test_*.py')
fi
if [ -n "${SHARD_EXCLUDE:-}" ]; then
  [ -f "$SHARD_EXCLUDE" ] || { echo "shard: no exclusion list $SHARD_EXCLUDE" >&2; exit 2; }
  excluded=$(expand "$SHARD_EXCLUDE")
  [ -n "$excluded" ] || { echo "shard: exclusion list $SHARD_EXCLUDE lists nothing" >&2; exit 2; }
  files=$(printf '%s\n' "$files" | grep -v -x -F -e "$excluded" || true)
fi
# A missing or malformed weights file would deal by name without a word: refuse it
[ -f "$durations" ] || { echo "shard: no durations file $durations" >&2; exit 2; }
bad=$(grep -v -e '^#' -e '^[[:space:]]*$' "$durations" | awk 'NF != 2 || $1 !~ /^[0-9]+(\.[0-9]+)?$/' | head -1)
[ -z "$bad" ] || { echo "shard: malformed line in $durations: $bad" >&2; exit 2; }
default=$(grep -v -e '^#' -e '^[[:space:]]*$' "$durations" | awk '{ print $1 }' | LC_ALL=C sort -g \
  | awk '{ v[NR] = $1 } END { if (NR == 0) print 1; else if (NR % 2) print v[(NR + 1) / 2]; else print (v[NR / 2] + v[NR / 2 + 1]) / 2 }')
if [ -n "${SHARD_DEFAULT:-}" ]; then
  printf '%s\n' "$SHARD_DEFAULT" | grep -q -E '^[0-9]+(\.[0-9]+)?$' || { echo "shard: SHARD_DEFAULT is not a number: $SHARD_DEFAULT" >&2; exit 2; }
  default=$SHARD_DEFAULT
fi
printf '%s\n' "$files" | LC_ALL=C sort -u \
  | awk -v d="$default" -v f="$durations" '
      BEGIN { while ((getline line < f) > 0) if (line !~ /^#/ && split(line, a, " ") == 2) w[a[2]] = a[1] }
      NF { print ($0 in w ? w[$0] : d) "\t" $0 }' \
  | LC_ALL=C sort -t "$(printf '\t')" -k1,1gr -k2,2 \
  | awk -F '\t' -v k="$k" -v n="$n" 'BEGIN { for (s = 1; s <= n; s++) load[s] = 0 }
    {
      best = 1
      for (s = 2; s <= n; s++) if (load[s] < load[best]) best = s
      load[best] += $1
      if (best == k) print $2
    }'
