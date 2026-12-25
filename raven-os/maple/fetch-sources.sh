#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/upstream/sony-maple-preview"
mkdir -p "$HERE/upstream"
if [ ! -d "$SRC/.git" ]; then
  git clone https://github.com/Boomerangz/sony-maple-preview.git "$SRC"
else
  git -C "$SRC" fetch --all --tags
fi
# Pin the source snapshot documented in the upstream README; don't silently build a moving branch.
EXPECTED_KERNEL_BASE='4e0c53280d9757b3872d3823b9f94066669aa388'
EXPECTED_MAPLE_FORK='e907ec4fc7129b5335b56cffe552d659a8feb9d6'
printf 'Fetched preview repo. Review its current README and patch series before building.\n'
printf 'Documented kernel base: %s\nDocumented Maple fork tree: %s\n' "$EXPECTED_KERNEL_BASE" "$EXPECTED_MAPLE_FORK"
printf 'Repository HEAD: '
git -C "$SRC" rev-parse HEAD
printf '\nNo device or SD-card writes were performed.\n'
