#!/usr/bin/env bash
# Point Git at tracked hooks in .githooks/ (blocks committing corpus/, data/, output/, .mcp.json and checks gofmt).
#
#   scripts/install-git-hooks.sh          install
#   scripts/install-git-hooks.sh --check  exit 1 when not installed
#   scripts/install-git-hooks.sh --help   print this help
set -euo pipefail

usage() { awk 'NR > 1 && !/^#/ { exit } NR > 1 { sub(/^# ?/, ""); print }' "${BASH_SOURCE[0]}"; }
case $#:${1:-} in
    0: | 1:--check) ;;
    1:-h | 1:--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
esac

cd "$(dirname "${BASH_SOURCE[0]}")/.."
current=$(git config --get core.hooksPath || true)

if [[ ${1:-} == --check ]]; then
    [[ $current == .githooks ]] && exit 0
    printf 'Git hooks are not installed (core.hooksPath=%s). Run scripts/install-git-hooks.sh.\n' "${current:-unset}" >&2
    exit 1
fi

if [[ -n $current && $current != .githooks ]]; then
    printf 'core.hooksPath is already %s. Merge its hooks with .githooks/ by hand, then set it to .githooks.\n' "$current" >&2
    exit 1
fi

git config core.hooksPath .githooks
printf 'Installed: core.hooksPath=.githooks (pre-commit guards corpus/, data/, output/, .mcp.json and gofmt).\n'
