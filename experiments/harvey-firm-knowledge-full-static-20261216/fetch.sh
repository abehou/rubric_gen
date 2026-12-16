#!/bin/bash
# Download only the shared document subtree, with one batch for all blobs.
set -euo pipefail
umask 077
export GIT_TERMINAL_PROMPT=0
revision=1f5ec53c71016e34ce1cefac3eea570dbc932293
mkdir -p "$1"
cd "$1"
if [[ ! -d .git ]]; then
  git init -q
  git remote add origin https://github.com/harveyai/harvey-labs.git
  git config remote.origin.promisor true
  git config remote.origin.partialclonefilter blob:none
fi
test "$(git remote get-url origin)" = "https://github.com/harveyai/harvey-labs.git"
git fetch --quiet --no-tags --depth=1 --filter=blob:none origin "$revision"
tree=$(git rev-parse "${revision}:tasks/firm-knowledge/dms")
test "$tree" = "81206ca3caa577727a6d1540eea326060e2471ac"
git ls-tree -r "$tree" | awk '$2=="blob"{print $3}' | sort -u |
  git -c fetch.negotiationAlgorithm=noop fetch --quiet --no-tags --no-write-fetch-head \
  --recurse-submodules=no --filter=blob:none origin --stdin
git checkout -q "$revision" -- tasks/firm-knowledge/dms
