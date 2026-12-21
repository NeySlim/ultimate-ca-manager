#!/usr/bin/env bash
# apt-get install for CI runners, with fallback mirrors when the Ubuntu archive hosts are unreachable.
# Usage: scripts/ci/apt-install.sh <package>...
# Packages stay verified by apt against the archive signing keys, whichever mirror serves them.
set -u

MIRRORS="${UCM_APT_FALLBACK_MIRRORS:-https://mirrors.kernel.org/ubuntu https://mirror.math.princeton.edu/pub/ubuntu https://mirror.csclub.uwaterloo.ca/ubuntu https://ftp.halifax.rwth-aachen.de/ubuntu}"
SUDO=""; [ "$(id -u)" = 0 ] || SUDO="sudo"
APT="$SUDO env DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=2 -o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20"

# Links into $2 the files of $1 (sources.list.d) that point at the Ubuntu archive, the runner
# mirror list or one of $MIRRORS (where use_mirror rewrote them); third-party sources (e.g. a
# preinstalled vendor repo) are left out. Sets SOURCEPARTS to $2, or to $1 when none was kept.
distro_sourceparts() {
  local f m kept=0
  local -a fallback=()
  for m in $MIRRORS; do fallback+=(-e "${m#*://}"); done
  mkdir -p "$2"
  for f in "$1"/*; do
    [ -f "$f" ] || continue
    if grep -qE '(archive|security|ports)\.ubuntu\.com|apt-mirrors\.txt|mirrors?\.[a-z0-9.-]+/ubuntu' "$f" \
        || { [ "${#fallback[@]}" -gt 0 ] && grep -qF "${fallback[@]}" "$f"; }; then
      ln -sf "$f" "$2/$(basename "$f")"
      kept=$((kept + 1))
    fi
  done
  SOURCEPARTS="$2"
  if [ "$kept" -eq 0 ]; then
    echo "::warning::apt: no distribution source recognised in $1, keeping every source"
    SOURCEPARTS="$1"
  fi
  return 0
}

install() {
  # Only the distribution sources count: a dead third-party source must not fail the update.
  local parts; parts="$(mktemp -d)"
  distro_sourceparts "${UCM_APT_SOURCEPARTS:-/etc/apt/sources.list.d}" "$parts"
  # Error-Mode=any: an index that could not be fetched fails the update instead of a warning.
  $APT -o Dir::Etc::sourceparts="$SOURCEPARTS" -o APT::Update::Error-Mode=any update \
    && $APT -o Dir::Etc::sourceparts="$SOURCEPARTS" install -y "$@"
  local rc=$?
  rm -rf "$parts"
  return $rc
}

# Sourced by the tests: the functions above only.
[ "${BASH_SOURCE[0]}" = "$0" ] || return 0

[ "$#" -gt 0 ] || { echo "usage: $0 <package>..." >&2; exit 2; }

install "$@" && exit 0

if [ "$(dpkg --print-architecture)" != "amd64" ]; then
  echo "apt-install: the archive is unreachable and the fallback mirrors only carry amd64" >&2
  exit 1
fi

use_mirror() { # $1 = mirror base URL
  if [ -f /etc/apt/apt-mirrors.txt ]; then
    # GitHub-hosted runners: the sources point at this list.
    printf '%s/\n' "$1" | $SUDO tee /etc/apt/apt-mirrors.txt > /dev/null
  else
    for f in /etc/apt/sources.list /etc/apt/sources.list.d/*.sources /etc/apt/sources.list.d/*.list; do
      [ -f "$f" ] || continue
      $SUDO sed -i -E "s#https?://([a-z0-9.-]+\.)?(archive|security)\.ubuntu\.com/ubuntu/?#$1/#g" "$f"
    done
  fi
}

for mirror in $MIRRORS; do
  echo "::warning::apt: Ubuntu archive unreachable, retrying on $mirror"
  use_mirror "$mirror"
  install "$@" && exit 0
done

echo "apt-install: the archive and every fallback mirror failed" >&2
exit 1
