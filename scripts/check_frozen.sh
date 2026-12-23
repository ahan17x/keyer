#!/usr/bin/env bash
# The frozen chip (D-101 3): src/ equals src/ of tag rtl-freeze, byte for
# byte, every file. Replaces D-062's per-module check, which stage 1 made
# stale on purpose (D-071); QUESTIONS P3 of the repo move.
#
#   bash scripts/check_frozen.sh
#
# Compares the working tree (tracked files, edits included, and untracked
# files that are not ignored) with the tag. The tag is fetched from origin
# when absent (a shallow clone). Prints every difference; exits 1 on any,
# 2 when the tag cannot be found.
set -u
cd "$(dirname "$0")/.." || exit 2
tag=rtl-freeze
git rev-parse -q --verify "refs/tags/$tag" >/dev/null ||
  git fetch -q --depth=1 origin "refs/tags/$tag:refs/tags/$tag" 2>/dev/null
git rev-parse -q --verify "$tag^{commit}" >/dev/null ||
  { echo "check_frozen: tag $tag not found (git fetch --tags)"; exit 2; }
bad=0
changed=$(git diff --name-status "$tag" -- src/)
if [ -n "$changed" ]; then
  echo "src/ differs from $tag:src/ (A added, M changed, D deleted since the tag):"
  echo "$changed" | sed 's/^/  /'
  bad=1
fi
extra=$(git ls-files --others --exclude-standard -- src/)
if [ -n "$extra" ]; then
  echo "untracked files in src/ that $tag does not have:"
  echo "$extra" | sed 's/^/  /'
  bad=1
fi
n=$(git ls-tree -r --name-only "$tag" -- src/ | wc -l | tr -d ' ')
if [ $bad -eq 0 ]; then
  echo "check_frozen: src/ equals $tag:src/ ($n files, tree $(git rev-parse --short "$tag^{commit}:src"))"
else
  echo "check_frozen: FAILED"
fi
exit $bad
