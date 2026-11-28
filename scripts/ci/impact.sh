#!/bin/sh
# Did a path that LIST names change? Usage: impact.sh LIST BASE [HEAD]; run from the repository root.
# LIST: one git glob pathspec per line (`*` within a name, `**` across directories), # comments.
# HEAD omitted: the working tree, untracked files included. Exit 0: changed, or BASE is unknown
# (everything runs); 1: nothing LIST names changed; 2: LIST is empty or a pattern matches no file.
set -u -f
list=$1 base=$2 head=${3:-}
patterns=$(grep -v -e '^[[:space:]]*#' -e '^[[:space:]]*$' "$list") || { echo "impact: $list lists nothing" >&2; exit 2; }
set --
for p in $patterns; do
  # A renamed file would leave its pattern matching nothing and the path unwatched
  [ -n "$(git ls-files -c -o --exclude-standard -- ":(glob)$p")" ] || { echo "impact: $list: no file matches $p" >&2; exit 2; }
  set -- "$@" ":(glob)$p"
done
if ! git rev-parse -q --verify "$base^{commit}" >/dev/null; then
  echo "impact: $base is not a known commit, everything runs"; exit 0
fi
if [ -n "$head" ]; then
  changed=$(git diff --name-only "$base" "$head" -- "$@") || { echo "impact: no diff from $base, everything runs"; exit 0; }
else
  changed=$(git diff --name-only "$base" -- "$@" && git ls-files -o --exclude-standard -- "$@") \
    || { echo "impact: no diff from $base, everything runs"; exit 0; }
fi
if [ -n "$changed" ]; then
  echo "impact: changed since $base:"; printf '%s\n' "$changed" | sed 's/^/  /'; exit 0
fi
echo "impact: nothing $list names changed since $base"; exit 1
