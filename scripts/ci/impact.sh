#!/bin/sh
# Did a path that LIST names change? Usage: impact.sh LIST BASE [HEAD]; run from the repository root.
# LIST: one git glob pathspec per line (`*` within a name, `**` across directories), # comments; words
# `!glob` after it leave out of that line the paths they match (another line may still name them).
# HEAD omitted: the working tree, untracked files included. Exit 0: changed, or BASE is unknown
# (everything runs); 1: nothing LIST names changed; 2: LIST is empty or a pattern matches no file.
set -u -f
list=$1 base=$2 head=${3:-}
lines=$(grep -v -e '^[[:space:]]*#' -e '^[[:space:]]*$' "$list") || { echo "impact: $list lists nothing" >&2; exit 2; }
nl='
'
sp=$IFS
IFS=$nl
for line in $lines; do
  IFS=$sp
  set -- $line
  case $1 in '!'*) echo "impact: $list: a line starts with an exclude: $1" >&2; exit 2;; esac
  for p in "$@"; do
    # A renamed file would leave its pattern matching nothing and the path unwatched
    [ -n "$(git ls-files -c -o --exclude-standard -- ":(glob)${p#!}")" ] || { echo "impact: $list: no file matches ${p#!}" >&2; exit 2; }
  done
  IFS=$nl
done
IFS=$sp
if ! git rev-parse -q --verify "$base^{commit}" >/dev/null; then
  echo "impact: $base is not a known commit, everything runs"; exit 0
fi
# One diff per line: an exclude applies to its own line's glob only
changed=""
IFS=$nl
for line in $lines; do
  IFS=$sp
  set --
  for p in $line; do
    case $p in '!'*) set -- "$@" ":(exclude,glob)${p#!}";; *) set -- "$@" ":(glob)$p";; esac
  done
  if [ -n "$head" ]; then
    out=$(git diff --name-only "$base" "$head" -- "$@") || { echo "impact: no diff from $base, everything runs"; exit 0; }
  else
    out=$(git diff --name-only "$base" -- "$@" && git ls-files -o --exclude-standard -- "$@") \
      || { echo "impact: no diff from $base, everything runs"; exit 0; }
  fi
  [ -n "$out" ] && changed="$changed$out$nl"
  IFS=$nl
done
IFS=$sp
if [ -n "$changed" ]; then
  echo "impact: changed since $base:"; printf '%s' "$changed" | sort -u | sed 's/^/  /'; exit 0
fi
echo "impact: nothing $list names changed since $base"; exit 1
